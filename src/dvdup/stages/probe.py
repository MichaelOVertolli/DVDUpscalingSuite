"""Stage 1: `lsdvd -x -Oy` -> titles.json (unrescued, dedupe, play-all, too_short, multi-angle).

lsdvd 0.21's `-Oy` prints a Python dict literal (`lsdvd = { ... }`), which yaml.safe_load reads
once the `lsdvd = ` prefix is stripped (Unit 1 step 5). Every title is kept in titles.json with
`kept` and, when rejected, `rejected_reason`.
"""

from __future__ import annotations

import json
from typing import Any

import yaml

from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.models import Disc, TitleInfo, Titles, dump_model
from dvdup.thresholds import THRESHOLDS

DUP_LENGTH_TOLERANCE_S = 1.0
PLAY_ALL_TOLERANCE = 0.02
PLAY_ALL_SHARED = 0.9


def parse_lsdvd(text: str) -> dict[str, Any]:
    body = text.strip()
    if not body.startswith("lsdvd"):
        raise DvdupError("lsdvd output does not start with 'lsdvd = {'")
    body = body.split("=", 1)[1]
    try:
        data = yaml.safe_load(body)
    except yaml.YAMLError as exc:
        raise DvdupError(f"cannot parse lsdvd output: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("track"), list):
        raise DvdupError("lsdvd output has no 'track' list")
    return data


def duration_s(length: float, fps: float) -> float:
    """lsdvd counts NTSC time at 30 fps: scale 29.97 titles by 1001/1000 (M0 2026-11-04)."""
    return round(length * 1001 / 1000, 3) if abs(fps - 29.97) < 0.01 else length


def _cells(track: dict[str, Any]) -> list[tuple[int, int]]:
    return [(int(c["first_sector"]), int(c["last_sector"])) for c in track.get("cell") or []]


def _size(cells: list[tuple[int, int]]) -> int:
    return sum(b - a + 1 for a, b in cells)


ZeroRuns = dict[str, list[tuple[int, int]]]


def unrescued_overlaps(data: dict[str, Any],
                       zero_runs: ZeroRuns) -> dict[int, list[tuple[int, int]]]:
    """Title number -> the zero runs (disc.json `vob_zero_runs`, sectors of the title VOB set) that
    its cells overlap, in its own VTS; titles clear of every run are left out."""
    try:
        out: dict[int, list[tuple[int, int]]] = {}
        for t in data["track"]:
            runs = zero_runs.get(f"{int(t.get('vts', 0)):02d}", [])
            hit = [(a, b) for a, b in runs
                   if any(a <= last and first <= b for first, last in _cells(t))]
            if hit:
                out[int(t["ix"])] = hit
        return out
    except KeyError as exc:
        raise DvdupError(f"lsdvd output: a track or cell has no {exc} key") from exc


def classify_titles(data: dict[str, Any], *, too_short_s: float,
                    zero_runs: ZeroRuns | None = None) -> list[TitleInfo]:
    """`zero_runs` (disc.json `vob_zero_runs`): titles whose cells overlap one are refused as
    `unrescued` before every other rule (D29)."""
    try:
        return _classify_titles(data, too_short_s=too_short_s,
                                refused=unrescued_overlaps(data, zero_runs or {}))
    except KeyError as exc:
        raise DvdupError(f"lsdvd output: a track or cell has no {exc} key") from exc


def _classify_titles(data: dict[str, Any], *, too_short_s: float,
                     refused: dict[int, list[tuple[int, int]]]) -> list[TitleInfo]:
    tracks: list[dict[str, Any]] = data["track"]
    info: dict[int, dict[str, Any]] = {}
    for t in tracks:
        cells = _cells(t)
        fps = float(t.get("fps") or 0)
        length = float(t["length"])
        info[int(t["ix"])] = {
            "ix": int(t["ix"]), "length": length, "duration_s": duration_s(length, fps),
            "fps": fps, "format": str(t.get("format", "")), "aspect": str(t.get("aspect", "")),
            "width": int(t.get("width", 720)), "height": int(t.get("height", 480)),
            "vts": int(t.get("vts", 0)), "chapters": len(t.get("chapter") or []),
            "cells": len(cells), "size_sectors": _size(cells), "angles": int(t.get("angles", 1)),
            "audio_streams": len(t.get("audio") or []),
            "subtitle_streams": len(t.get("subp") or []),
            "kept": True, "rejected_reason": None, "duplicate_of": None, "needs_review": False,
        }
    cellsets = {int(t["ix"]): set(_cells(t)) for t in tracks}

    # Unrescued first, so a duplicate of a refused title is judged against kept titles only.
    for ix in refused:
        info[ix].update(kept=False, rejected_reason="unrescued")

    for ix, t in info.items():
        if t["kept"] and t["length"] < too_short_s:
            t.update(kept=False, rejected_reason="too_short")

    # Duplicates: same duration (+-1 s), cell count and size as a kept title with at least as
    # many chapters (ties: the lower title number is kept).
    kept_so_far: list[int] = []
    for ix in sorted((i for i, t in info.items() if t["kept"]),
                     key=lambda i: (-info[i]["chapters"], i)):
        t = info[ix]
        for k in kept_so_far:
            o = info[k]
            if (abs(o["length"] - t["length"]) <= DUP_LENGTH_TOLERANCE_S
                    and o["cells"] == t["cells"] and o["size_sectors"] == t["size_sectors"]):
                t.update(kept=False, rejected_reason="duplicate_of", duplicate_of=k)
                break
        else:
            kept_so_far.append(ix)

    # Play-all: the duration is within 2% of the sum of two or more other titles whose content
    # it contains (>= 90% of each one's sectors in cells this title also plays).
    for ix in sorted(info, key=lambda i: -info[i]["length"]):
        t = info[ix]
        if not t["kept"]:
            continue
        parts: list[int] = []
        seen: list[frozenset[tuple[int, int]]] = []
        for jx, o in info.items():
            if jx == ix or o["vts"] != t["vts"] or o["length"] >= t["length"] or not o["cells"]:
                continue
            mine = cellsets[jx]
            shared = _size(sorted(mine & cellsets[ix]))
            key = frozenset(mine)
            if shared >= PLAY_ALL_SHARED * o["size_sectors"] and key not in seen:
                seen.append(key)
                parts.append(jx)
        total = sum(info[j]["length"] for j in parts)
        if len(parts) >= 2 and abs(total - t["length"]) <= PLAY_ALL_TOLERANCE * t["length"]:
            t.update(kept=False, rejected_reason="play_all")

    for t in info.values():
        if t["kept"] and t["angles"] > 1:
            t["needs_review"] = True
    return [TitleInfo.model_validate(info[int(t["ix"])]) for t in tracks]


def probe(ctx: Context, disc_id: str) -> Titles:
    """Run lsdvd on the disc's VIDEO_TS parent and write titles.json (labels already in an
    existing titles.json are kept)."""
    disc = ctx.disc(disc_id)
    if not disc.video_ts.is_dir():
        raise DvdupError(f"{disc.video_ts} does not exist; run `dvdup ingest` first")
    if disc.titles_json.exists() and not ctx.force:
        return Titles.model_validate_json(disc.titles_json.read_text(encoding="utf-8"))
    run = ctx.runner.run("lsdvd", ["-x", "-Oy", str(disc.path)], log=ctx.stage_log(disc, "probe"))
    data = parse_lsdvd(run.text)
    zero_runs = (Disc.model_validate_json(disc.disc_json.read_text(encoding="utf-8")).vob_zero_runs
                 if disc.disc_json.exists() else None)
    titles = classify_titles(data, too_short_s=THRESHOLDS.too_short_s, zero_runs=zero_runs)
    tracks = {int(t["ix"]): t for t in data["track"]}
    for ix, runs in unrescued_overlaps(data, zero_runs or {}).items():
        sectors = ", ".join(f"{a}\u2013{b}" for a, b in runs)
        ctx.say(f"title {ix}: refused, its cells overlap unread sectors {sectors} of "
                f"VTS_{int(tracks[ix].get('vts', 0)):02d} (ingested with --allow-unrescued)")
    if disc.titles_json.exists():
        old = json.loads(disc.titles_json.read_text(encoding="utf-8"))
        names = {t["ix"]: t.get("output_name") for t in old.get("titles", [])}
        for t in titles:
            t.output_name = names.get(t.ix)
    result = Titles(disc_id=disc_id, titles=titles)
    disc.titles_json.write_text(dump_model(result), encoding="utf-8")
    (disc.path / "lsdvd.txt").write_text(run.text, encoding="utf-8")
    return result


def load_titles(ctx: Context, disc_id: str) -> Titles:
    disc = ctx.disc(disc_id)
    if not disc.titles_json.exists():
        raise DvdupError(f"{disc.titles_json} does not exist; run `dvdup probe {disc_id}` first")
    return Titles.model_validate_json(disc.titles_json.read_text(encoding="utf-8"))


def save_titles(ctx: Context, titles: Titles) -> None:
    ctx.disc(titles.disc_id).titles_json.write_text(dump_model(titles), encoding="utf-8")
