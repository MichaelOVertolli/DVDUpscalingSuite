"""safe_name whitelist and path containment (Design -> Security constraints)."""

from __future__ import annotations

from pathlib import Path

import pytest

from dvdup.errors import ContainmentError, DvdupError
from dvdup.names import safe_name
from dvdup.paths import WorkDir, ensure_inside


def test_whitelist_keeps_allowed_characters() -> None:
    assert safe_name("Show (1999) - S01E03, Tom & Jerry's.v2_x") == (
        "Show (1999) - S01E03, Tom & Jerry's.v2_x")


def test_disallowed_characters_become_single_spaces() -> None:
    assert safe_name('a/b\\c:d*e?f"g<h>i|j\x00k\nl  m') == "a b c d e f g h i j k l m"


def test_leading_dash_and_dot_are_stripped() -> None:
    assert safe_name("-rf /") == "rf"
    assert safe_name("..hidden") == "hidden"
    assert safe_name(" .-. name") == "name"


def test_long_names_are_cut_to_200() -> None:
    assert len(safe_name("x" * 500)) == 200


@pytest.mark.parametrize("raw", ["", "   ", "///", "-.-", "éè"])
def test_empty_after_sanitizing_is_an_error(raw: str) -> None:
    with pytest.raises(DvdupError, match="no usable characters"):
        safe_name(raw)


def test_containment_accepts_a_child(tmp_path: Path) -> None:
    assert ensure_inside(tmp_path / "a" / "b", tmp_path) == (tmp_path / "a" / "b").resolve()


def test_containment_rejects_an_escape(tmp_path: Path) -> None:
    with pytest.raises(ContainmentError):
        ensure_inside(tmp_path / ".." / "elsewhere", tmp_path)


def test_containment_rejects_a_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(outside)
    with pytest.raises(ContainmentError):
        ensure_inside(root / "link" / "file", root)


def test_workdir_rejects_a_bad_disc_id(tmp_path: Path) -> None:
    with pytest.raises(Exception, match="16 lowercase hex"):
        WorkDir(tmp_path).disc("../../etc")
    assert WorkDir(tmp_path).disc("0123456789abcdef").path == (tmp_path / "0123456789abcdef").resolve()
