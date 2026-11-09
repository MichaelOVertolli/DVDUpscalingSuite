"""Stage 4 orchestration: prior -> pass 1 -> pass 2 (as needed) -> decide -> recipe.json.

`analysis/` holds the classifier inputs in the fixture format (flags.json, idet.csv.gz,
idet_summary.txt, match.csv.gz) plus pass2.json (which pass 2 ran), frames.json (BestSource frame
counts and frame 0's pts) and stream.json (source facts). `--verify-only` re-decides from them.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Literal

from dvdup import __version__, stamps
from dvdup.context import Context, timestamp
from dvdup.errors import DvdupError, NeedsHumanError
from dvdup.models import (
    AudioTrack,
    Cadence,
    Evidence,
    Plan,
    Recipe,
    Source,
    SubtitleTrack,
    TitleInfo,
    Tracks,
    dump_recipe,
    keep_overridden,
    load_recipe,
    parse_ratio,
)
from dvdup.paths import TitleDir
from dvdup.stages.classify.decide import Decision, decide, pass2_mode
from dvdup.stages.classify.idet import (
    interlaced_segments,
    parse_metadata_print,
    pass1_stats,
    read_idet_csv,
    summary_lines,
    write_idet_csv,
)
from dvdup.stages.classify.match import pass2_stats, read_match_csv
from dvdup.stages.classify.signals import flags_summary, parse_compact
from dvdup.stages.probe import load_titles
from dvdup.templating import render, vs_env
from dvdup.thresholds import THRESHOLDS
from dvdup.tools import CallLog


def _write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def measure_prior_and_pass1(ctx: Context, title: TitleDir, log: CallLog) -> None:
    a = title.analysis
    a.mkdir(parents=True, exist_ok=True)
    raw = a / "ffprobe_frames.txt"
    ctx.runner.run("ffprobe", ["-v", "error", "-select_streams", "v:0", "-show_entries",
                               "frame=interlaced_frame,top_field_first,repeat_pict",
                               "-of", "compact=p=0", str(title.source)], stdout=raw, log=log)
    with raw.open(encoding="utf-8") as fh:
        _write_json(a / "flags.json", flags_summary(parse_compact(fh)))
    raw.unlink()
    printed = a / "idet_print.txt"
    run = ctx.runner.run("ffmpeg", ["-hide_banner", "-nostdin", "-nostats", "-i",
                                    str(title.source), "-map", "0:v:0", "-vf",
                                    "idet,metadata=mode=print:file=/dev/stdout", "-an", "-f",
                                    "null", "-"], stdout=printed, log=log)
    with printed.open(encoding="utf-8") as fh:
        n = write_idet_csv(a / "idet.csv.gz", parse_metadata_print(fh))
    printed.unlink()
    lines = summary_lines(run.stderr_text)
    (a / "idet_summary.txt").write_text("".join(s + "\n" for s in lines), encoding="utf-8",
                                        newline="\n")
    if not n:
        raise DvdupError(f"pass 1 (idet) produced no frames for {title.source}")


def stream_facts(ctx: Context, title: TitleDir, log: CallLog) -> dict[str, Any]:
    run = ctx.runner.run("ffprobe", ["-v", "error", "-select_streams", "v:0", "-show_entries",
                                     ("stream=width,height,sample_aspect_ratio,"
                                     "display_aspect_ratio,r_frame_rate:format=duration"),
                                     "-of", "json", str(title.source)], log=log)
    data = json.loads(run.text)
    s = data["streams"][0]
    width, height = int(s["width"]), int(s["height"])
    dar = str(s.get("display_aspect_ratio") or "4:3")
    sar = str(s.get("sample_aspect_ratio") or "0:1")
    if sar in ("0:1", "N/A", "1:1") and dar not in ("0:1", "N/A"):
        par = parse_ratio(dar) * height / width
        sar = f"{par.numerator}:{par.denominator}"
    return {"width": width, "height": height, "sar": sar, "dar": dar,
            "r_frame_rate": str(s["r_frame_rate"]),
            "duration_s": round(float(data["format"]["duration"]), 3)}


def run_analysis_script(ctx: Context, title: TitleDir, mode: str | None, order: str,
                        log: CallLog) -> None:
    a = title.analysis
    a.mkdir(parents=True, exist_ok=True)
    tff = order == "tff"
    script = render("analyze.py.j2", version=__version__, source=repr(str(title.source)),
                    timecodes=repr(str(a / "timecodes.txt")),
                    frames_json=repr(str(a / "frames.json")), match=repr(str(a / "match.csv.gz")),
                    pass2=mode, field_based=2 if tff else 1, vfm_order=1 if tff else 0)
    path = a / "analyze.py"
    path.write_text(script, encoding="utf-8")
    ctx.runner.run("vs-python", [str(path)], log=log, env=vs_env())
    (a / "timecodes.txt").unlink(missing_ok=True)
    if mode is None:
        (a / "match.csv.gz").unlink(missing_ok=True)
    _write_json(a / "pass2.json", {"mode": mode, "order": order if mode == "vfm" else None})


def evidence_from_tables(a: Path) -> tuple[Evidence, str]:
    """Aggregate the analysis tables into cadence.evidence; returns (evidence, dominant order)."""
    flags = _read_json(a / "flags.json")
    idet = read_idet_csv(a / "idet.csv.gz")
    p1 = pass1_stats(idet)
    ev: dict[str, Any] = {
        "flag_interlaced_percent": flags["flag_interlaced_percent"],
        "flag_rff_percent": flags["flag_rff_percent"],
        "flag_tff_percent": flags["flag_tff_percent"],
        "interlaced_percent": p1.interlaced_percent,
        "repeated_percent": p1.repeated_percent,
        "field_order_consistency": p1.field_order_consistency,
        "interlaced_segments": interlaced_segments(idet),
    }
    match = a / "match.csv.gz"
    if match.exists():
        meta = _read_json(a / "pass2.json") if (a / "pass2.json").exists() else {"mode": "vfm"}
        p2 = pass2_stats(read_match_csv(match), field_matching=meta.get("mode") == "vfm",
                         near_dup_ratio=THRESHOLDS.near_dup_ratio)
        ev.update(residual_percent=p2.residual_percent, residual_segments=p2.residual_segments,
                  combed_run_length_histogram=p2.combed_run_length_histogram,
                  duplicate_period_score=p2.duplicate_period_score,
                  near_duplicate_percent=p2.near_duplicate_percent,
                  video_sourced_percent=p2.video_sourced_percent,
                  duplicate_phase_share=p2.duplicate_phase_share)
    ev["thresholds_version"] = THRESHOLDS.version
    return Evidence.model_validate(ev), p1.dominant_order


def tracks_from(info: TitleInfo) -> Tracks:
    audio = [AudioTrack(id=t.id, codec=t.codec, lang=t.lang, name=t.name, default=False)
             for t in info.tracks if t.type == "audio"]
    if audio:
        audio[0].default = True
    subs = [SubtitleTrack(id=t.id, lang=t.lang, name=t.name, forced=t.forced)
            for t in info.tracks if t.type == "subtitles" and t.codec_id in ("S_VOBSUB", "")]
    return Tracks(audio=audio, subtitles=subs, chapters=True)


def build_recipe(disc_id: str, n: int, d: Decision, ev: Evidence, stream: dict[str, Any],
                 frames: dict[str, Any], info: TitleInfo) -> Recipe:
    ev = ev.model_copy(update={"detected_pattern": d.detected_pattern})
    standard: Literal["ntsc", "pal"] = "ntsc" if stream["height"] == 480 else "pal"
    source = Source(resolution=(stream["width"], stream["height"]), par=stream["sar"],
                    dar=stream["dar"], stream_fps=stream["r_frame_rate"], standard=standard,
                    duration_s=stream["duration_s"], frames_rff=frames.get("frames_rff"),
                    frames_coded=frames.get("frames_coded"),
                    first_pts_ms=frames.get("first_pts_ms"))
    return Recipe(disc_id=disc_id, title=n, source=source,
                  cadence=Cadence(kind=d.kind, field_order=d.field_order,  # type: ignore[arg-type]
                                  confidence=d.confidence, reason=d.reason, evidence=ev),
                  plan=Plan(action=d.action, output_fps=d.output_fps,  # type: ignore[arg-type]
                            rff=d.rff),
                  tracks=tracks_from(info), output_name=info.output_name)


def write_recipe(path: Path, recipe: Recipe) -> None:
    """Write recipe.json, backing up a different existing one to recipe.json.bak-<ts>."""
    text = dump_recipe(recipe)
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if old == text:
            return
        shutil.copy2(path, path.with_name(f"recipe.json.bak-{timestamp()}"))
    path.write_text(text, encoding="utf-8")


def classify_title(ctx: Context, disc_id: str, n: int, *, verify_only: bool = False,
                   force_vfm: bool = False) -> Recipe:
    """Classify one title and write its recipe. Raises NeedsHumanError for a `manual` result.

    `force_vfm` runs the field-matched pass 2 whatever pass 1 says (fixture capture)."""
    disc = ctx.disc(disc_id)
    title = disc.title(n)
    info = load_titles(ctx, disc_id).get(n)
    existing = load_recipe(title.recipe) if title.recipe.exists() else None
    if existing is not None and existing.cadence.override:
        ctx.say(f"title {n}: recipe has cadence.override true; the classifier leaves it alone")
        return existing
    stamp = title.stamps / "classify.json"
    if (not verify_only and existing is not None and not ctx.force
            and stamps.should_skip(stamp, [title.source], [title.recipe], force=False)):
        return _finish(existing)
    a = title.analysis
    if not verify_only:
        if not title.source.exists():
            raise DvdupError(f"{title.source} does not exist; run `dvdup demux` first")
        log = ctx.stage_log(disc, "classify", title)
        measure_prior_and_pass1(ctx, title, log)
        partial, order = evidence_from_tables(a)
        mode = "vfm" if force_vfm else pass2_mode(partial)
        (a / "match.csv.gz").unlink(missing_ok=True)
        run_analysis_script(ctx, title, mode, order, log)
        _write_json(a / "stream.json", stream_facts(ctx, title, log))
    missing = [f for f in ("flags.json", "idet.csv.gz", "frames.json", "stream.json")
               if not (a / f).exists()]
    if missing:
        raise DvdupError(f"{a} lacks {', '.join(missing)}; run classify without --verify-only")
    ev, order = evidence_from_tables(a)
    stream = _read_json(a / "stream.json")
    standard = "ntsc" if stream["height"] == 480 else "pal"
    d = decide(ev, dominant_order=order, standard=standard, stream_fps=stream["r_frame_rate"])
    recipe = keep_overridden(existing, build_recipe(disc_id, n, d, ev, stream,
                                                    _read_json(a / "frames.json"), info))
    write_recipe(title.recipe, recipe)
    if title.source.exists():
        stamps.record(stamp, [title.source])
    return _finish(recipe)


def _finish(recipe: Recipe) -> Recipe:
    if recipe.plan.action == "manual":
        raise NeedsHumanError(f"title {recipe.title}: {recipe.cadence.reason}")
    return recipe
