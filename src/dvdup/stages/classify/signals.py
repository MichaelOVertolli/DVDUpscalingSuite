"""The ffprobe prior (evidence only): interlaced_frame, top_field_first and repeat_pict per coded
frame -> flags.json (the fixture format). repeat_pict on >= 45% of progressive-content frames is
the soft-telecine tell (rff_soft_min); 1-45% is a partly soft-telecined title (D22)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from dvdup.stages.classify.tables import pct


def parse_compact(lines: Iterable[str]) -> Iterator[dict[str, str]]:
    """`ffprobe -of compact=p=0` lines -> {key: value}."""
    for line in lines:
        fields = dict(p.split("=", 1) for p in line.strip().split("|") if "=" in p)
        if fields:
            yield fields


def flags_summary(frames: Iterable[dict[str, str]]) -> dict[str, object]:
    total = interlaced = tff = rff = 0
    for f in frames:
        total += 1
        interlaced += f.get("interlaced_frame") == "1"
        tff += f.get("top_field_first") == "1"
        rff += f.get("repeat_pict", "0") not in ("0", "")
    return {
        "frames": total,
        "interlaced_frames": interlaced,
        "tff_frames": tff,
        "rff_frames": rff,
        "flag_interlaced_percent": pct(interlaced, total),
        "flag_rff_percent": pct(rff, total),
        "flag_tff_percent": pct(tff, total),
    }
