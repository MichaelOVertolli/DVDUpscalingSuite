"""Pure-python helper imported by the generated analysis script (templates/analyze.py.j2), which
runs under DVDUP_VS_PYTHON. It never imports vapoursynth itself: the script hands it clips."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from dvdup.stages.classify.match import MatchRow, write_match_csv


def first_timecode_ms(timecodes: Path) -> float:
    """The first data line of a BestSource v2 timecodes file (ms): frame 0's pts."""
    for line in timecodes.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return float(line)
    raise ValueError(f"{timecodes}: no timecode lines")


def write_frames(path: Path, timecodes: Path, *, frames_rff: int, frames_coded: int) -> None:
    data = {"first_pts_ms": first_timecode_ms(timecodes), "frames_rff": frames_rff,
            "frames_coded": frames_coded}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def write_match(clip: Any, path: Path, *, field_matching: bool) -> int:
    """Frame props -> match.csv.gz. Without field matching, combed/match/scenechange are empty."""

    def rows() -> Iterator[MatchRow]:
        for n, f in enumerate(clip.frames()):
            p = f.props
            yield MatchRow(n,
                           int(p["_Combed"]) if field_matching else None,
                           int(p["VFMMatch"]) if field_matching else None,
                           int(p["VFMSceneChange"]) if field_matching else None,
                           int(p["VDecimateDrop"]), int(p["VDecimateMaxBlockDiff"]),
                           int(p["VDecimateTotalDiff"]))

    count = write_match_csv(path, rows())
    if count != clip.num_frames:
        raise RuntimeError(f"wrote {count} rows for {clip.num_frames} frames")
    return count
