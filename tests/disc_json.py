"""Write a disc.json the way ingest does, for tests that cannot build a partial ISO (the sandbox
has no ISO-building tool): `vob_zero_runs` placed as `ingest --allow-unrescued` records it."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from dvdup import __version__
from dvdup.models import Disc, dump_model


def write_zero_runs(disc_json: Path, disc_id: str,
                    runs: dict[str, list[tuple[int, int]]]) -> None:
    """Set `allow_unrescued` and `vob_zero_runs` in `disc_json` (created as an ISO ingest when it
    does not exist yet)."""
    if disc_json.exists():
        disc = Disc.model_validate_json(disc_json.read_text(encoding="utf-8"))
    else:
        disc = Disc(disc_id=disc_id, input_kind="iso",
                    date=datetime.now(UTC).isoformat(timespec="seconds"),
                    dvdup_version=__version__)
    disc.allow_unrescued = True
    disc.vob_zero_runs = runs
    disc_json.write_text(dump_model(disc), encoding="utf-8")
