"""Gzip CSV tables in the fixture format (byte-reproducible: gzip mtime 0, level 9)."""

from __future__ import annotations

import csv
import gzip
import io
from collections.abc import Iterable, Sequence
from pathlib import Path

IDET_HEADER = ("frame", "pts_time", "single", "multiple", "repeated")
MATCH_HEADER = ("frame", "combed", "match", "scenechange", "drop", "maxblockdiff", "totaldiff")


def write_csv_gz(path: Path, header: Sequence[str], rows: Iterable[Sequence[object]]) -> int:
    """Write a gzip CSV with mtime 0 (reproducible bytes); return the data row count."""
    count = 0
    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz,
        io.TextIOWrapper(gz, encoding="utf-8", newline="") as text,
    ):
        w = csv.writer(text, lineterminator="\n")
        w.writerow(header)
        for row in rows:
            w.writerow(row)
            count += 1
    return count


def read_csv_gz(path: Path) -> list[dict[str, str]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def pct(part: int, whole: int) -> float | None:
    return round(100.0 * part / whole, 3) if whole else None
