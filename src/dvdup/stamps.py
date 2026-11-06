"""Idempotency stamps (Design -> Tool runner, logging, stamps).

`.stamps/<stage>.json` = {inputs: {path: fingerprint}, recipe_sha256?, tool_versions,
dvdup_version}. A stage skips when its stamp matches and its outputs exist; `--force` ignores it.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path

from dvdup import __version__
from dvdup.models import Stamp, dump_model

FULL_HASH_LIMIT = 256 * 1024 * 1024
EDGE = 4 * 1024 * 1024


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(path: Path) -> str:
    """sha256 for files <= 256 MiB, else size:mtime_ns:sha256(first 4 MiB + last 4 MiB)."""
    st = path.stat()
    if st.st_size <= FULL_HASH_LIMIT:
        return sha256_file(path)
    h = hashlib.sha256()
    with path.open("rb") as fh:
        h.update(fh.read(EDGE))
        fh.seek(st.st_size - EDGE)
        h.update(fh.read(EDGE))
    return f"{st.st_size}:{st.st_mtime_ns}:{h.hexdigest()}"


def build(inputs: Sequence[Path], *, recipe_sha256: str | None = None,
          tool_versions: dict[str, str] | None = None) -> Stamp:
    return Stamp(inputs={str(p): fingerprint(p) for p in inputs}, recipe_sha256=recipe_sha256,
                 tool_versions=tool_versions or {}, dvdup_version=__version__)


def record(stamp_file: Path, inputs: Sequence[Path], *, recipe_sha256: str | None = None,
           tool_versions: dict[str, str] | None = None) -> None:
    stamp_file.parent.mkdir(parents=True, exist_ok=True)
    stamp = build(inputs, recipe_sha256=recipe_sha256, tool_versions=tool_versions)
    stamp_file.write_text(dump_model(stamp), encoding="utf-8")


def should_skip(stamp_file: Path, inputs: Sequence[Path], outputs: Sequence[Path], *,
                force: bool, recipe_sha256: str | None = None,
                tool_versions: dict[str, str] | None = None) -> bool:
    if force or not stamp_file.exists() or not all(p.exists() for p in outputs):
        return False
    if not all(p.exists() for p in inputs):
        return False
    try:
        old = Stamp.model_validate_json(stamp_file.read_text(encoding="utf-8"))
    except ValueError:
        return False
    new = build(inputs, recipe_sha256=recipe_sha256, tool_versions=tool_versions)
    return old.model_dump() == new.model_dump()
