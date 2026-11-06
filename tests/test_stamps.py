"""Idempotency stamps: skip when unchanged, rerun on a recipe change, --force ignores them."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from dvdup import stamps


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path, Path]:
    src = tmp_path / "source.mkv"
    src.write_bytes(b"source")
    recipe = tmp_path / "recipe.json"
    recipe.write_text('{"a": 1}', encoding="utf-8")
    out = tmp_path / "script.vpy"
    return src, recipe, out


def test_skip_when_unchanged(files: tuple[Path, Path, Path], tmp_path: Path) -> None:
    src, recipe, out = files
    stamp_file = tmp_path / ".stamps" / "filter.json"
    assert not stamps.should_skip(stamp_file, [src, recipe], [out], force=False)
    out.write_text("x", encoding="utf-8")
    stamps.record(stamp_file, [src, recipe])
    assert stamps.should_skip(stamp_file, [src, recipe], [out], force=False)


def test_rerun_on_recipe_change(files: tuple[Path, Path, Path], tmp_path: Path) -> None:
    src, recipe, out = files
    stamp_file = tmp_path / ".stamps" / "filter.json"
    out.write_text("x", encoding="utf-8")
    stamps.record(stamp_file, [src, recipe], recipe_sha256=stamps.sha256_file(recipe))
    recipe.write_text('{"a": 2}', encoding="utf-8")
    assert not stamps.should_skip(stamp_file, [src, recipe], [out], force=False)


def test_rerun_when_an_output_is_missing(files: tuple[Path, Path, Path], tmp_path: Path) -> None:
    src, recipe, out = files
    stamp_file = tmp_path / ".stamps" / "filter.json"
    stamps.record(stamp_file, [src, recipe])
    assert not stamps.should_skip(stamp_file, [src, recipe], [out], force=False)


def test_force_ignores_a_matching_stamp(files: tuple[Path, Path, Path], tmp_path: Path) -> None:
    src, recipe, out = files
    stamp_file = tmp_path / ".stamps" / "filter.json"
    out.write_text("x", encoding="utf-8")
    stamps.record(stamp_file, [src, recipe])
    assert stamps.should_skip(stamp_file, [src, recipe], [out], force=False)
    assert not stamps.should_skip(stamp_file, [src, recipe], [out], force=True)


def test_large_files_use_size_mtime_and_head_tail(tmp_path: Path) -> None:
    big = tmp_path / "big.bin"
    with big.open("wb") as fh:
        fh.truncate(stamps.FULL_HASH_LIMIT + 1)
    fp = stamps.fingerprint(big)
    size, mtime, digest = fp.split(":")
    assert int(size) == stamps.FULL_HASH_LIMIT + 1
    assert int(mtime) == big.stat().st_mtime_ns
    assert len(digest) == 64
    os.utime(big, ns=(1, 1))
    assert stamps.fingerprint(big) != fp
    small = tmp_path / "small.bin"
    small.write_bytes(b"abc")
    assert stamps.fingerprint(small) == stamps.sha256_file(small)
