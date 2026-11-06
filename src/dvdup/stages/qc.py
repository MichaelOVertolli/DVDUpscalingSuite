"""Stage 8: checks on out/<name>.mkv -> titles/{n}/qc/report.json and contact sheets.

Each check has status pass | fail | warn, measured, expected and tolerance. Exit 2 on any fail;
a warn never changes the exit code. The frame count comes from counted packets, never from
`nb_frames` or `r_frame_rate`.
"""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from typing import Literal

import numpy as np

from dvdup.context import Context
from dvdup.errors import DvdupError, NeedsHumanError
from dvdup.models import QcCheck, QcReport, Recipe, dump_model, load_recipe, parse_ratio
from dvdup.names import safe_name
from dvdup.stages.classify.idet import parse_metadata_print, pass1_stats
from dvdup.stages.demux import probe_duration
from dvdup.stages.mux import first_video_pts_ms
from dvdup.thresholds import THRESHOLDS
from dvdup.tools import CallLog, ToolRunner

TILE_W, TILE_H = 480, 270
TILES = 12
AUDIO_RATE = 8000
AUDIO_WINDOW_S = 10.0
CLEAN_ACTIONS = ("none", "ignore_rff", "decimate")


def check_duration(out_s: float, src_s: float) -> QcCheck:
    delta = abs(out_s - src_s) * 1000
    tol = THRESHOLDS.qc_duration_tolerance_ms
    return QcCheck(name="duration", status="pass" if delta <= tol + 1e-6 else "fail",
                   measured=round(out_s, 3), expected=round(src_s, 3), tolerance=f"{tol:g} ms",
                   message=f"delta {delta:.1f} ms")


def vdecimate_frames(n: int) -> int:
    """VDecimate (cycle 5) drops one frame per full cycle; a partial last cycle is kept."""
    return (n // 5) * 4 + n % 5


def expected_frames(recipe: Recipe) -> int:
    src = recipe.source
    rff, coded = src.frames_rff, src.frames_coded
    if rff is None or coded is None:
        raise DvdupError("recipe.source has no BestSource frame counts; re-run classify")
    action = recipe.plan.action
    if action == "ignore_rff":
        return coded
    if action == "bob":
        return 2 * rff
    if action == "decimate" or (action in ("ivtc", "hybrid")
                                and parse_ratio(recipe.plan.output_fps)
                                < parse_ratio(src.stream_fps)):
        return vdecimate_frames(rff)
    return rff


def check_frames(measured: int, expected: int) -> QcCheck:
    return QcCheck(name="frame_count", status="pass" if measured == expected else "fail",
                   measured=measured, expected=expected, tolerance=0)


def count_frames(runner: ToolRunner, path: Path, log: CallLog | None = None) -> int:
    run = runner.run("ffprobe", ["-v", "error", "-select_streams", "v:0", "-count_packets",
                                 "-show_entries", "stream=nb_read_packets", "-of", "json",
                                 str(path)], log=log)
    return int(json.loads(run.text)["streams"][0]["nb_read_packets"])


def check_combing(action: str, combed_percent: float, residual_percent: float | None) -> QcCheck:
    status: Literal["pass", "fail", "warn"]
    if action in CLEAN_ACTIONS:
        tol = THRESHOLDS.output_comb_tolerance
        status = "pass" if combed_percent <= tol + 1e-9 else "fail"
    elif action in ("ivtc", "hybrid"):
        tol = (residual_percent or 0.0) + THRESHOLDS.output_comb_margin_points
        status = "pass" if combed_percent <= tol + 1e-9 else "fail"
    else:
        tol = THRESHOLDS.output_comb_tolerance
        status = "pass" if combed_percent <= tol + 1e-9 else "warn"
    return QcCheck(name="output_combing", status=status, measured=round(combed_percent, 3),
                   expected=f"<= {tol:g}%", tolerance=f"{tol:g}%")


def audio_lag_ms(reference: np.ndarray, signal: np.ndarray, rate: int) -> float:
    """Lag of `signal` behind `reference` (ms; negative = early), by FFT cross-correlation."""
    a = reference - reference.mean()
    b = signal - signal.mean()
    n = 1 << math.ceil(math.log2(len(a) + len(b)))
    corr = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    k = int(np.argmax(corr))
    if k > n // 2:
        k -= n
    return 1000.0 * k / rate


def check_audio(head_lag: float, tail_lag: float) -> QcCheck:
    lag_tol, drift_tol = THRESHOLDS.audio_lag_max_ms, THRESHOLDS.audio_drift_max_ms
    drift = abs(head_lag - tail_lag)
    ok = abs(head_lag) <= lag_tol and abs(tail_lag) <= lag_tol and drift <= drift_tol
    return QcCheck(name="audio_alignment", status="pass" if ok else "fail",
                   measured={"head_ms": round(head_lag, 2), "tail_ms": round(tail_lag, 2),
                             "drift_ms": round(drift, 2)},
                   expected=0, tolerance=f"|lag| <= {lag_tol:g} ms, drift <= {drift_tol:g} ms")


def check_video_start(out_ms: float, src_ms: float) -> QcCheck:
    diff = abs(out_ms - src_ms)
    tol = THRESHOLDS.video_start_offset_max_ms
    return QcCheck(name="video_start_offset", status="pass" if diff <= tol + 1e-6 else "fail",
                   measured=round(out_ms, 3), expected=round(src_ms, 3), tolerance=f"{tol:g} ms")


def check_sixty_i(recipe: Recipe) -> QcCheck:
    """D16 = A: a warn for hybrid titles with residual segments (60i decimated to 23.976)."""
    segs = recipe.cadence.evidence.residual_segments
    if recipe.plan.action != "hybrid" or not segs:
        return QcCheck(name="sixty_i_decimated", status="pass", measured=0)
    secs = round(sum(s.end_s - s.start_s for s in segs), 3)
    return QcCheck(name="sixty_i_decimated", status="warn", measured=secs,
                   message=f"{secs:g} s of 60i content output at 23.976 (judder expected)")


def exit_code(checks: list[QcCheck]) -> int:
    return 2 if any(c.status == "fail" for c in checks) else 0


def _pcm(runner: ToolRunner, path: Path, stream: int, start: list[str],
         log: CallLog | None) -> np.ndarray:
    run = runner.run("ffmpeg", ["-nostdin", "-v", "error", *start, "-i", str(path), "-t",
                                f"{AUDIO_WINDOW_S:g}", "-map", f"0:a:{stream}", "-ac", "1", "-ar",
                                str(AUDIO_RATE), "-f", "s16le", "-"], log=log)
    return np.frombuffer(run.stdout, dtype="<i2").astype(np.float64)


def measure_combing(runner: ToolRunner, path: Path, workdir: Path, log: CallLog | None) -> float:
    printed = workdir / "idet_output.txt"
    runner.run("ffmpeg", ["-hide_banner", "-nostdin", "-nostats", "-i", str(path), "-map",
                          "0:v:0", "-vf", "idet,metadata=mode=print:file=/dev/stdout", "-an",
                          "-f", "null", "-"], stdout=printed, log=log)
    with printed.open(encoding="utf-8") as fh:
        stats = pass1_stats(list(parse_metadata_print(fh)))
    printed.unlink()
    return stats.interlaced_percent or 0.0


def _tile(runner: ToolRunner, path: Path, t: float, png: Path, sar_fix: bool,
          log: CallLog | None) -> None:
    vf = ("scale=iw*sar:ih," if sar_fix else "") + (
        f"scale={TILE_W}:{TILE_H}:force_original_aspect_ratio=decrease,"
        f"pad={TILE_W}:{TILE_H}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    runner.run("ffmpeg", ["-nostdin", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(path),
                          "-frames:v", "1", "-vf", vf, str(png)], log=log)


def contact_sheets(runner: ToolRunner, output: Path, source: Path, duration_s: float,
                   qc_dir: Path, log: CallLog | None) -> list[Path]:
    """12 frames at evenly spaced times from the output, the same times from a naive scale of
    the source, and the two side by side."""
    frames = qc_dir / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    times = [duration_s * (i + 0.5) / TILES for i in range(TILES)]
    sheets = []
    for name, path, sar in (("output", output, False), ("source", source, True)):
        for i, t in enumerate(times):
            _tile(runner, path, t, frames / f"{name}_{i:02d}.png", sar, log)
        sheet = qc_dir / f"sheet_{name}.png"
        runner.run("ffmpeg", ["-nostdin", "-v", "error", "-y", "-i",
                              str(frames / f"{name}_%02d.png"), "-vf", "tile=4x3",
                              "-frames:v", "1", str(sheet)], log=log)
        sheets.append(sheet)
    both = qc_dir / "sheet_side_by_side.png"
    runner.run("ffmpeg", ["-nostdin", "-v", "error", "-y", "-i", str(sheets[1]), "-i",
                          str(sheets[0]), "-filter_complex", "hstack=inputs=2", "-frames:v", "1",
                          str(both)], log=log)
    shutil.rmtree(frames)
    return [*sheets, both]


def _audio_index(recipe: Recipe) -> tuple[int, int] | None:
    """(source a:<j>, output a:<k>) of the default audio track."""
    copied = [a for a in recipe.tracks.audio if a.copy_]
    default = next((a for a in copied if a.default), None)
    if default is None:
        return None
    every = sorted(a.id for a in recipe.tracks.audio)
    return every.index(default.id), sorted(a.id for a in copied).index(default.id)


def qc_title(ctx: Context, disc_id: str, n: int) -> QcReport:
    disc = ctx.disc(disc_id)
    title = disc.title(n)
    recipe = load_recipe(title.recipe)
    if not recipe.output_name:
        raise NeedsHumanError(f"title {n} has no output name; run `dvdup label {disc_id}`")
    output = ctx.out / f"{safe_name(recipe.output_name)}.mkv"
    if not output.exists():
        raise DvdupError(f"{output} does not exist; run `dvdup mux` first")
    log = ctx.stage_log(disc, "qc", title)
    title.qc.mkdir(parents=True, exist_ok=True)
    r = ctx.runner
    out_s = probe_duration(r, output, log)
    checks = [check_duration(out_s, recipe.source.duration_s),
              check_frames(count_frames(r, output, log), expected_frames(recipe)),
              check_combing(recipe.plan.action, measure_combing(r, output, title.qc, log),
                            recipe.cadence.evidence.residual_percent)]
    idx = _audio_index(recipe)
    if idx is not None:
        j, k = idx
        head = audio_lag_ms(_pcm(r, title.source, j, [], log), _pcm(r, output, k, [], log),
                            AUDIO_RATE)
        tail_args = ["-sseof", f"-{AUDIO_WINDOW_S:g}"]
        tail = audio_lag_ms(_pcm(r, title.source, j, tail_args, log),
                            _pcm(r, output, k, tail_args, log), AUDIO_RATE)
        checks.append(check_audio(head, tail))
    checks.append(check_video_start(first_video_pts_ms(r, output, log),
                                    first_video_pts_ms(r, title.source, log)))
    checks.append(check_sixty_i(recipe))
    contact_sheets(r, output, title.source, out_s, title.qc, log)
    report = QcReport(disc_id=disc_id, title=n, output=str(output), checks=checks)
    (title.qc / "report.json").write_text(dump_model(report), encoding="utf-8")
    if exit_code(checks):
        failed = ", ".join(c.name for c in checks if c.status == "fail")
        raise NeedsHumanError(f"title {n}: QC failed: {failed} (see {title.qc / 'report.json'})")
    return report
