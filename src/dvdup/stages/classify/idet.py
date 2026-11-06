"""Pass 1 (ffmpeg idet + metadata=print): per-frame table, statistics, interlaced segments.

The end-of-run summary is evidence only, never a decision input: ffmpeg prints a zeroed first
block before the real one (the double-summary trap), so the parser takes the last block.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from dvdup.models import Segment
from dvdup.stages.classify.tables import IDET_HEADER, pct, read_csv_gz, write_csv_gz
from dvdup.thresholds import THRESHOLDS

COMBED = ("tff", "bff")
FRAME_RE = re.compile(r"^frame:(\d+)\s+pts:(\S+)\s+pts_time:(\S+)")
IDET_KEYS = {
    "lavfi.idet.single.current_frame": "single",
    "lavfi.idet.multiple.current_frame": "multiple",
    "lavfi.idet.repeated.current_frame": "repeated",
}
SUMMARY_RE = re.compile(r"(Repeated Fields|Single frame detection|Multi frame detection):(.*)$")


@dataclass(frozen=True)
class IdetRow:
    frame: int
    pts_time: str
    single: str
    multiple: str
    repeated: str


def parse_metadata_print(lines: Iterable[str]) -> Iterator[IdetRow]:
    """metadata=print lines -> rows in order (frame numbers count the frames printed)."""
    cur: dict[str, str] | None = None
    index = 0
    for line in lines:
        m = FRAME_RE.match(line)
        if m:
            if cur is not None:
                yield _row(cur)
            cur = {"frame": str(index), "pts_time": m.group(3)}
            index += 1
            continue
        if cur is None or "=" not in line:
            continue
        key, _, value = line.strip().partition("=")
        if key in IDET_KEYS:
            cur[IDET_KEYS[key]] = value
    if cur is not None:
        yield _row(cur)


def _row(c: dict[str, str]) -> IdetRow:
    return IdetRow(int(c["frame"]), c["pts_time"], c.get("single", ""), c.get("multiple", ""),
                   c.get("repeated", ""))


def write_idet_csv(path: Path, rows: Iterable[IdetRow]) -> int:
    return write_csv_gz(path, IDET_HEADER, ((r.frame, r.pts_time, r.single, r.multiple,
                                             r.repeated) for r in rows))


def read_idet_csv(path: Path) -> list[IdetRow]:
    return [IdetRow(int(r["frame"]), r["pts_time"], r["single"], r["multiple"], r["repeated"])
            for r in read_csv_gz(path)]


def summary_lines(stderr: str) -> list[str]:
    return [line for line in stderr.splitlines() if SUMMARY_RE.search(line)]


def parse_idet_summary(text: str) -> dict[str, dict[str, int]]:
    """The LAST summary block (the first one ffmpeg prints is zeroed)."""
    keys = {"Repeated Fields": "repeated", "Single frame detection": "single",
            "Multi frame detection": "multiple"}
    out: dict[str, dict[str, int]] = {}
    for line in text.splitlines():
        m = SUMMARY_RE.search(line)
        if m:
            pairs = re.findall(r"(\w+):\s*(\d+)", m.group(2))
            out[keys[m.group(1)]] = {k.lower(): int(v) for k, v in pairs}
    return out


@dataclass(frozen=True)
class Pass1Stats:
    frames: int
    multi_tff: int
    multi_bff: int
    interlaced_percent: float | None
    repeated_percent: float | None
    field_order_consistency: float | None
    dominant_order: str


def pass1_stats(rows: list[IdetRow]) -> Pass1Stats:
    """interlaced_percent = multi-frame (tff + bff) / total; repeated_percent = (top + bottom) /
    total; field_order_consistency = max(tff, bff) / (tff + bff); dominant order tff on a tie."""
    n = len(rows)
    tff = sum(r.multiple == "tff" for r in rows)
    bff = sum(r.multiple == "bff" for r in rows)
    repeated = sum(r.repeated in ("top", "bottom") for r in rows)
    return Pass1Stats(
        frames=n, multi_tff=tff, multi_bff=bff,
        interlaced_percent=pct(tff + bff, n), repeated_percent=pct(repeated, n),
        field_order_consistency=round(max(tff, bff) / (tff + bff), 4) if tff + bff else None,
        dominant_order="bff" if bff > tff else "tff")


def interlaced_segments(rows: list[IdetRow]) -> list[Segment]:
    """1-s buckets of pts_time with >= 50% multi-frame tff/bff; adjacent buckets merged; frame
    ranges half-open."""
    buckets: dict[int, list[tuple[int, bool]]] = {}
    for i, r in enumerate(rows):
        buckets.setdefault(math.floor(float(r.pts_time)), []).append((i, r.multiple in COMBED))
    hot = sorted(b for b, v in buckets.items()
                 if sum(c for _, c in v) / len(v) >= THRESHOLDS.interlaced_bucket_min)
    merged: list[list[int]] = []
    for b in hot:
        if merged and b == merged[-1][1]:
            merged[-1][1] = b + 1
        else:
            merged.append([b, b + 1])
    out = []
    for a, b in merged:
        frames = [i for k in range(a, b) for i, _ in buckets.get(k, [])]
        out.append(Segment(start_s=float(a), end_s=float(b), start_frame=min(frames),
                           end_frame=max(frames) + 1))
    return out
