"""Stage 7: one mkvmerge call -> out/<output_name>.mkv, with the M0 fixes:

- `--sync 0:<ms>` on the encoded video, where <ms> is the pts of the first decoded frame
  (BestSource frame 0, the first line of its timecodes; recipe.source.first_pts_ms), never
  ffprobe's start_time;
- each VobSub track extracted to .idx/.sub, `size: WxH` inserted after the header line, and fed
  back with its language, name, default and forced flags (source.mkv gets --no-subtitles, or
  --subtitle-tracks for tracks with no events, which pass through unchanged);
- exactly one default audio track, set explicitly; no audio codec option anywhere.

Before anything runs, the manifest's video hash must equal the one the recipe gives now (D23,
R5): a recipe edit that changes the video (crop, action, x265 settings) refuses the mux until the
title is re-encoded. Then two guards on the partial file: the D20 start-offset check (output's first video pts vs the
source's first decoded pts, by ffprobe, within 1 ms) and the duration guard (100 ms). A failure
deletes the partial; success renames it and copies the manifest next to it.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from dvdup import stamps
from dvdup.context import Context
from dvdup.errors import DvdupError, NeedsHumanError
from dvdup.models import Manifest, Recipe, load_recipe
from dvdup.names import safe_name
from dvdup.paths import ensure_inside
from dvdup.stages.demux import probe_duration
from dvdup.stages.encode import current_video_sha256
from dvdup.thresholds import THRESHOLDS
from dvdup.tools import CallLog, ToolRunner

VOBSUB_HEADER = "# VobSub index file"


def add_size_line(idx: str, width: int, height: int) -> str:
    """Insert `size: WxH` after the `# VobSub index file, v7` header line (line 1); mkvmerge
    refuses an .idx whose first line is anything else. An existing size: line is replaced."""
    lines = [ln for ln in idx.splitlines() if not ln.startswith("size:")]
    if not lines or not lines[0].startswith(VOBSUB_HEADER):
        raise DvdupError("not a VobSub .idx (no '# VobSub index file' header)")
    return "\n".join([lines[0], f"size: {width}x{height}", *lines[1:]]) + "\n"


def mux_argv(recipe: Recipe, *, out: Path, video: Path, source: Path, manifest: Path,
             idx: dict[int, Path]) -> list[str]:
    t = recipe.tracks
    sync = round(recipe.source.first_pts_ms or 0.0)
    argv = ["-o", str(out), "--no-global-tags", "--sync", f"0:{sync}", str(video), "--no-video"]
    audio = [a for a in t.audio if a.copy_]
    argv += ["--audio-tracks", ",".join(str(a.id) for a in audio)] if audio else ["--no-audio"]
    subs = [s for s in t.subtitles if s.copy_]
    passthrough = [s for s in subs if s.id not in idx]
    argv += (["--subtitle-tracks", ",".join(str(s.id) for s in passthrough)] if passthrough
             else ["--no-subtitles"])
    for a in audio:
        argv += ["--language", f"{a.id}:{a.lang}", "--track-name", f"{a.id}:{a.name}",
                 "--default-track-flag", f"{a.id}:{int(a.default)}"]
    for s in passthrough:
        argv += ["--language", f"{s.id}:{s.lang}", "--track-name", f"{s.id}:{s.name}",
                 "--default-track-flag", f"{s.id}:{int(s.default)}",
                 "--forced-display-flag", f"{s.id}:{int(s.forced)}"]
    if not t.chapters:
        argv.append("--no-chapters")
    argv.append(str(source))
    for s in subs:
        if s.id in idx:
            argv += ["--language", f"0:{s.lang}", "--track-name", f"0:{s.name}",
                     "--default-track-flag", f"0:{int(s.default)}",
                     "--forced-display-flag", f"0:{int(s.forced)}", str(idx[s.id])]
    argv += ["--attachment-mime-type", "application/json", "--attachment-name",
             "dvdup-manifest.json", "--attach-file", str(manifest)]
    return argv


def first_video_pts_ms(runner: ToolRunner, path: Path, log: CallLog | None = None) -> float:
    """The pts of the first decoded video frame (ffprobe -read_intervals %+#1)."""
    run = runner.run("ffprobe", ["-v", "error", "-select_streams", "v:0", "-show_entries",
                                 "frame=pts_time", "-read_intervals", "%+#1", "-of", "csv=p=0",
                                 str(path)], log=log)
    text = run.text.strip().splitlines()
    if not text:
        raise DvdupError(f"ffprobe found no video frame in {path}")
    return float(text[0].strip().strip(",")) * 1000


def verify_start(runner: ToolRunner, output: Path, source: Path,
                 log: CallLog | None = None) -> float:
    """D20: the output's first video pts must equal source.mkv's first decoded-frame pts within
    1 ms. Both are read by ffprobe, independently of the --sync value. Returns |difference|."""
    out_ms = first_video_pts_ms(runner, output, log)
    src_ms = first_video_pts_ms(runner, source, log)
    diff = abs(out_ms - src_ms)
    if diff > THRESHOLDS.video_start_offset_max_ms + 1e-6:
        raise DvdupError(f"video start offset: the output's first video frame is at "
                         f"{out_ms:.3f} ms, the source's at {src_ms:.3f} ms ({diff:.3f} ms > "
                         f"{THRESHOLDS.video_start_offset_max_ms:g} ms)")
    return diff


def extract_vobsubs(ctx: Context, recipe: Recipe, source: Path, workdir: Path,
                    log: CallLog) -> dict[int, Path]:
    """mkvextract each copied VobSub track; fix its size:; return {track id: .idx} for the
    tracks that have events."""
    subs = [s for s in recipe.tracks.subtitles if s.copy_]
    if not subs:
        return {}
    workdir.mkdir(parents=True, exist_ok=True)
    ctx.runner.run("mkvextract", [str(source), "tracks",
                                  *(f"{s.id}:{workdir / f'{s.id}.idx'}" for s in subs)], log=log)
    width, height = recipe.source.resolution
    out = {}
    for s in subs:
        path = workdir / f"{s.id}.idx"
        text = path.read_text(encoding="utf-8", errors="replace")
        if "timestamp:" not in text:
            continue
        path.write_text(add_size_line(text, width, height), encoding="utf-8")
        out[s.id] = path
    return out


def mux_title(ctx: Context, disc_id: str, n: int) -> Path:
    disc = ctx.disc(disc_id)
    title = disc.title(n)
    recipe = load_recipe(title.recipe)
    if not recipe.output_name:
        raise NeedsHumanError(f"title {n} has no output name; run `dvdup label {disc_id}`")
    for f in (title.video, title.manifest, title.source):
        if not f.exists():
            raise DvdupError(f"{f} does not exist; run the earlier stages first")
    manifest = Manifest.model_validate_json(title.manifest.read_text(encoding="utf-8"))
    if manifest.video_sha256 != current_video_sha256(recipe, title, manifest):
        raise DvdupError(f"title {n}: video.mkv was encoded from another script or other x265 "
                         "settings than recipe.json gives now; run `dvdup filter` and `dvdup "
                         "encode` again")
    ctx.out.mkdir(parents=True, exist_ok=True)
    name = safe_name(recipe.output_name)
    final = ensure_inside(ctx.out / f"{name}.mkv", ctx.out)
    partial = ensure_inside(ctx.out / f"{name}.partial.mkv", ctx.out)
    manifest_copy = ensure_inside(ctx.out / f"{name}.manifest.json", ctx.out)
    stamp = title.stamps / "mux.json"
    inputs = [title.recipe, title.video, title.manifest, title.source]
    if stamps.should_skip(stamp, inputs, [final], force=ctx.force):
        return final
    log = ctx.stage_log(disc, "mux", title)
    idx = extract_vobsubs(ctx, recipe, title.source, title.path / "vobsub", log)
    argv = mux_argv(recipe, out=partial, video=title.video, source=title.source,
                    manifest=title.manifest, idx=idx)
    run = ctx.runner.run("mkvmerge", argv, log=log, check=False)
    if run.returncode not in (0, 1):  # 1 = warnings
        partial.unlink(missing_ok=True)
        raise DvdupError(f"mkvmerge exited {run.returncode}:\n{run.text[-2000:]}")
    try:
        verify_start(ctx.runner, partial, title.source, log)
        got = probe_duration(ctx.runner, partial, log)
        delta_ms = abs(got - recipe.source.duration_s) * 1000
        if delta_ms > THRESHOLDS.qc_duration_tolerance_ms:
            raise DvdupError(f"duration guard: output {got:.3f} s vs source "
                             f"{recipe.source.duration_s:.3f} s ({delta_ms:.0f} ms > "
                             f"{THRESHOLDS.qc_duration_tolerance_ms:g} ms)")
    except DvdupError:
        partial.unlink(missing_ok=True)
        raise
    partial.replace(final)
    shutil.copyfile(title.manifest, manifest_copy)
    stamps.record(stamp, inputs)
    return final
