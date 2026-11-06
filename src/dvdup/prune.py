"""`dvdup prune`: explicit deletes only; refuses without --yes."""

from __future__ import annotations

import shutil
from pathlib import Path

from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.paths import ensure_inside

INTERMEDIATES = ("source.mkv", "video.hevc", "video.mkv")
INTERMEDIATE_DIRS = ("vobsub", "bench")


def prune(ctx: Context, disc_id: str, *, iso: bool, intermediates: bool, yes: bool) -> list[Path]:
    if not (iso or intermediates):
        raise DvdupError("nothing to prune: give --iso and/or --intermediates")
    if not yes:
        raise DvdupError("prune deletes files; add --yes to confirm")
    disc = ctx.disc(disc_id)
    targets: list[Path] = []
    if iso:
        targets += [p for p in (disc.iso, disc.iso_map) if p.exists()]
    if intermediates:
        for tdir in sorted((disc.path / "titles").glob("*")):
            targets += [tdir / f for f in INTERMEDIATES if (tdir / f).exists()]
            targets += [tdir / d for d in INTERMEDIATE_DIRS if (tdir / d).is_dir()]
    for p in targets:
        ensure_inside(p, disc.path)
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()
    return targets
