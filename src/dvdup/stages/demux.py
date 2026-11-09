"""Stage 2: `ffmpeg -f dvdvideo` -> titles/{n}/source.mkv (stream copy), with the duration guard
and the md5-guarded lossless `pcm_dvd` repack (D18 = A). `import` reuses `remux`.

Audio samples are never altered: every stream is `-c copy`, except `pcm_dvd`, which Matroska
cannot carry and which is repacked to pcm_s16le (16-bit) or pcm_s24le (20/24-bit). Each repacked
track is hashed as decoded `pcm_s32le` on both sides; a mismatch deletes source.mkv.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dvdup import stamps
from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.models import AudioRepack, TitleInfo, TrackInfo
from dvdup.paths import TitleDir
from dvdup.stages.probe import load_titles, save_titles
from dvdup.thresholds import THRESHOLDS
from dvdup.tools import CallLog, ToolRunner

REPACK_CODEC = {16: "pcm_s16le", 20: "pcm_s24le", 24: "pcm_s24le"}
FFMPEG_HEAD = ["-nostdin", "-hide_banner", "-y"]


def repack_plan(audio_streams: Sequence[dict[str, Any]]) -> list[tuple[int, str, int]]:
    """(audio index, target codec, bits) for every pcm_dvd stream; any other depth fails."""
    plan = []
    for i, s in enumerate(audio_streams):
        if s.get("codec_name") != "pcm_dvd":
            continue
        raw = s.get("bits_per_raw_sample")
        bits = int(str(raw)) if str(raw).isdigit() else 0
        if bits not in REPACK_CODEC:
            raise DvdupError(f"audio stream {i} is pcm_dvd at {bits or 'an unknown'}-bit depth; "
                             "only 16, 20 and 24 bits can be repacked losslessly")
        plan.append((i, REPACK_CODEC[bits], bits))
    return plan


def probe_streams(runner: ToolRunner, input_args: Sequence[str], log: CallLog) -> list[dict[str, Any]]:
    run = runner.run("ffprobe", ["-v", "error", *input_args, "-show_streams", "-of", "json"],
                     log=log)
    streams: list[dict[str, Any]] = json.loads(run.text).get("streams", [])
    return streams


def probe_duration(runner: ToolRunner, path: Path, log: CallLog | None = None) -> float:
    run = runner.run("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "json",
                                 str(path)], log=log)
    return float(json.loads(run.text)["format"]["duration"])


def read_md5(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("MD5="):
            return line[4:].strip()
    raise DvdupError(f"no MD5= line in {text!r}")


def track_list(runner: ToolRunner, mkv: Path, log: CallLog | None = None) -> list[TrackInfo]:
    """The track list of a Matroska file per `mkvmerge -J` (never lsdvd's stream counts)."""
    data = json.loads(runner.run("mkvmerge", ["-J", str(mkv)], log=log).text)
    out = []
    for t in data.get("tracks", []):
        p = t.get("properties", {})
        if "id" not in t or "type" not in t:
            missing = "'id'" if "id" not in t else "'type'"
            raise DvdupError(f"mkvmerge -J {mkv}: a track has no {missing} key")
        out.append(TrackInfo(id=int(t["id"]), type=t["type"], codec=str(t.get("codec", "")),
                             codec_id=str(p.get("codec_id", "")),
                             lang=str(p.get("language", "und")),
                             name=str(p.get("track_name", "")),
                             default=bool(p.get("default_track", False)),
                             forced=bool(p.get("forced_track", False))))
    return out


@dataclass
class Attempt:
    path: Path
    duration_s: float
    md5_in: dict[int, Path]


def _attempt(ctx: Context, input_args: list[str], maps: list[str],
             repacks: list[tuple[int, str, int]], out: Path, md5_dir: Path, tag: str,
             log: CallLog) -> Attempt:
    argv = [*FFMPEG_HEAD, *input_args, *maps, "-c", "copy"]
    for i, codec, _ in repacks:
        argv += [f"-c:a:{i}", codec]
    argv += ["-map_chapters", "0", str(out)]
    md5_in: dict[int, Path] = {}
    for i, _, _ in repacks:
        md5_dir.mkdir(parents=True, exist_ok=True)
        md5_in[i] = md5_dir / f"lpcm-{i}{tag}.in.md5"
        argv += ["-map", f"0:a:{i}", "-c:a", "pcm_s32le", "-f", "md5", str(md5_in[i])]
    try:
        ctx.runner.run("ffmpeg", argv, log=log)
        return Attempt(out, probe_duration(ctx.runner, out, log), md5_in)
    except BaseException:
        out.unlink(missing_ok=True)  # never leave a partial source behind
        raise


def remux(ctx: Context, input_args: list[str], title: TitleDir, log: CallLog, *,
          expected_s: float | None, retry_args: list[str] | None,
          maps: list[str] | None = None) -> tuple[Attempt, bool, list[AudioRepack]]:
    """Stream-copy into title.source with the guards. Returns (kept attempt, trim mismatch,
    repacks). `maps` defaults to `-map 0` (the dvdvideo demuxer exposes only A/V/subtitles)."""
    maps = maps or ["-map", "0"]
    title.path.mkdir(parents=True, exist_ok=True)
    streams = probe_streams(ctx.runner, input_args, log)
    repacks = repack_plan([s for s in streams if s.get("codec_type") == "audio"])
    tol = THRESHOLDS.demux_duration_tolerance_s
    first = _attempt(ctx, input_args, maps, repacks, title.path / "source.partial.mkv", title.logs, "",
                     log)
    kept, mismatch = first, False
    if expected_s is not None and abs(first.duration_s - expected_s) > tol and retry_args:
        second = _attempt(ctx, retry_args, maps, repacks, title.path / "source.trim0.partial.mkv",
                          title.logs, ".trim0", log)
        if abs(second.duration_s - expected_s) <= tol:
            kept = second
        else:
            mismatch = True
            kept = second if second.duration_s > first.duration_s else first
        other = first if kept is second else second
        other.path.unlink(missing_ok=True)
    elif expected_s is not None and abs(first.duration_s - expected_s) > tol:
        mismatch = True
    records = []
    for i, codec, bits in repacks:
        md5_in = read_md5(kept.md5_in[i].read_text(encoding="utf-8"))
        run = ctx.runner.run("ffmpeg", ["-nostdin", "-v", "error", "-i", str(kept.path),
                                        "-map", f"0:a:{i}", "-c:a", "pcm_s32le", "-f", "md5", "-"],
                             log=log)
        md5_out = read_md5(run.text)
        if md5_out != md5_in:
            kept.path.unlink(missing_ok=True)
            title.source.unlink(missing_ok=True)
            raise DvdupError(f"audio stream {i}: decoded md5 {md5_out} of the {codec} repack "
                             f"differs from the pcm_dvd input's {md5_in}; source.mkv deleted")
        records.append(AudioRepack(stream=i, to=codec, bits=bits, md5=md5_in))  # type: ignore[arg-type]
    shutil.move(str(kept.path), str(title.source))
    kept.path = title.source
    return kept, mismatch, records


def demux_title(ctx: Context, disc_id: str, n: int) -> TitleInfo:
    disc = ctx.disc(disc_id)
    titles = load_titles(ctx, disc_id)
    info = titles.get(n)
    title = disc.title(n)
    ifos = sorted(disc.video_ts.glob("*.IFO"))
    stamp = title.stamps / "demux.json"
    if info.tracks and stamps.should_skip(stamp, ifos, [title.source], force=ctx.force):
        return info
    log = ctx.stage_log(disc, "demux", title)
    base = ["-f", "dvdvideo", "-title", str(n), "-preindex", "1"]
    kept, mismatch, records = remux(
        ctx, [*base, "-i", str(disc.path)], title, log, expected_s=info.duration_s,
        retry_args=[*base, "-trim", "0", "-i", str(disc.path)])
    info.demux_duration_s = kept.duration_s
    info.demux_trim_mismatch = mismatch
    info.audio_repack = records
    info.tracks = track_list(ctx.runner, title.source, log)
    if mismatch:
        ctx.say(f"warning: title {n}: source.mkv lasts {kept.duration_s:.3f} s, the probe says "
                f"{info.duration_s:.3f} s, even with -trim 0 (demux_trim_mismatch recorded)")
    save_titles(ctx, titles)
    stamps.record(stamp, ifos)
    return info
