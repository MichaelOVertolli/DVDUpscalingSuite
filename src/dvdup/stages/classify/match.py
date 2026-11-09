"""Pass 2 (VapourSynth VFM + VDecimate dry run, D4 = C): the per-frame residual-combing table
and what Stage 4 derives from it.

Residual segments: 1-s buckets on the rff=True 30000/1001 grid with >= 20% `_Combed`, gaps <= 1 s
merged, padded 0.5 s, clamped to the title. Near-duplicate (user, 2026-11-06): frame n is one when
totaldiff[n] <= near_dup_ratio x max(totaldiff[n-1], totaldiff[n+1]); the first and last frames
never are. duplicate_period_score: the share of non-overlapping 5-frame windows from frame 0 (full
windows only) holding exactly one near-duplicate. duplicate_phase_share (D21): in blocks of
`phase_block_frames` from frame 0, the near-duplicates on each block's most common position mod 5,
over all near-duplicates; random near-duplicates spread over the five positions, a 1-in-5 pattern
does not.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from dvdup.models import Segment
from dvdup.stages.classify.tables import MATCH_HEADER, pct, read_csv_gz, write_csv_gz
from dvdup.thresholds import THRESHOLDS

GRID_NUM, GRID_DEN = 30000, 1001
DUP_WINDOW = 5


@dataclass(frozen=True)
class MatchRow:
    frame: int
    combed: int | None
    match: int | None
    scenechange: int | None
    drop: int
    maxblockdiff: int
    totaldiff: int


def _opt(v: str) -> int | None:
    return int(v) if v != "" else None


def read_match_csv(path: Path) -> list[MatchRow]:
    return [MatchRow(int(r["frame"]), _opt(r["combed"]), _opt(r["match"]),
                     _opt(r["scenechange"]), int(r["drop"]), int(r["maxblockdiff"]),
                     int(r["totaldiff"])) for r in read_csv_gz(path)]


def write_match_csv(path: Path, rows: Iterable[MatchRow]) -> int:
    def cell(v: int | None) -> object:
        return "" if v is None else v

    return write_csv_gz(path, MATCH_HEADER, ((r.frame, cell(r.combed), cell(r.match),
                                              cell(r.scenechange), r.drop, r.maxblockdiff,
                                              r.totaldiff) for r in rows))


def grid_frame(t: float, n: int) -> int:
    """The first frame on the 30000/1001 grid whose time is >= t, clamped to [0, n]."""
    return min(n, max(0, math.ceil(round(t * GRID_NUM / GRID_DEN, 6))))


def residual_segments(combed: Sequence[int]) -> list[Segment]:
    buckets: dict[int, list[int]] = {}
    for n, c in enumerate(combed):
        buckets.setdefault(n * GRID_DEN // GRID_NUM, []).append(c)
    hot = sorted(b for b, v in buckets.items()
                 if sum(v) / len(v) >= THRESHOLDS.residual_bucket_min)
    segs: list[list[int]] = []
    for b in hot:
        if segs and b - segs[-1][1] <= THRESHOLDS.residual_gap_s:
            segs[-1][1] = b + 1
        else:
            segs.append([b, b + 1])
    n = len(combed)
    dur = n * GRID_DEN / GRID_NUM
    pad = THRESHOLDS.residual_pad_s
    out = []
    for a, b in segs:
        start, end = round(max(0.0, a - pad), 3), round(min(dur, b + pad), 3)
        out.append(Segment(start_s=start, end_s=end, start_frame=grid_frame(start, n),
                           end_frame=grid_frame(end, n)))
    return out


def run_length_histogram(combed: Sequence[int]) -> dict[str, int]:
    """Run length of consecutive combed frames -> count, keys in numeric order."""
    hist: dict[int, int] = {}
    run = 0
    for c in [*combed, 0]:
        if c:
            run += 1
        elif run:
            hist[run] = hist.get(run, 0) + 1
            run = 0
    return {str(k): hist[k] for k in sorted(hist)}


def near_duplicates(totaldiff: Sequence[int], ratio: float) -> list[bool]:
    n = len(totaldiff)
    return [0 < i < n - 1 and totaldiff[i] <= ratio * max(totaldiff[i - 1], totaldiff[i + 1])
            for i in range(n)]


def duplicate_period_score(near_dup: Sequence[bool]) -> float | None:
    windows = [sum(near_dup[i:i + DUP_WINDOW])
               for i in range(0, len(near_dup) - DUP_WINDOW + 1, DUP_WINDOW)]
    return round(sum(w == 1 for w in windows) / len(windows), 4) if windows else None


def duplicate_phase_share(near_dup: Sequence[bool], block: int) -> float | None:
    """None when there is no near-duplicate at all."""
    dominant = total = 0
    for start in range(0, len(near_dup), block):
        counts = [0] * DUP_WINDOW
        for n in range(start, min(start + block, len(near_dup))):
            if near_dup[n]:
                counts[n % DUP_WINDOW] += 1
        dominant += max(counts)
        total += sum(counts)
    return round(dominant / total, 4) if total else None


@dataclass(frozen=True)
class Pass2Stats:
    frames: int
    field_matching: bool
    residual_percent: float | None
    residual_segments: list[Segment] = field(default_factory=list)
    combed_run_length_histogram: dict[str, int] = field(default_factory=dict)
    duplicate_period_score: float | None = None
    near_duplicate_percent: float | None = None
    video_sourced_percent: float | None = None
    duplicate_phase_share: float | None = None


def pass2_stats(rows: Sequence[MatchRow], *, field_matching: bool,
                near_dup_ratio: float) -> Pass2Stats:
    n = len(rows)
    nd = near_duplicates([r.totaldiff for r in rows], near_dup_ratio)
    score = duplicate_period_score(nd)
    phase = duplicate_phase_share(nd, THRESHOLDS.phase_block_frames)
    if not field_matching:
        return Pass2Stats(frames=n, field_matching=False, residual_percent=None,
                          duplicate_period_score=score, near_duplicate_percent=pct(sum(nd), n),
                          duplicate_phase_share=phase)
    combed = [r.combed or 0 for r in rows]
    segs = residual_segments(combed)
    inside = sum(s.end_frame - s.start_frame for s in segs)
    return Pass2Stats(frames=n, field_matching=True, residual_percent=pct(sum(combed), n),
                      residual_segments=segs,
                      combed_run_length_histogram=run_length_histogram(combed),
                      duplicate_period_score=score, near_duplicate_percent=pct(sum(nd), n),
                      video_sourced_percent=pct(inside, n), duplicate_phase_share=phase)
