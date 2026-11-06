"""`dvdup prune`: refuses without --yes; deletes only what was asked."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from dvdup.cli import app

DISC = "0123456789abcdef"


def _layout(tmp_path: Path) -> Path:
    disc = tmp_path / "work" / DISC
    t = disc / "titles" / "1"
    (t / "analysis").mkdir(parents=True)
    (disc / "VIDEO_TS").mkdir()
    for f in (disc / "disc.iso", disc / "disc.iso.map", disc / "VIDEO_TS" / "VIDEO_TS.IFO",
              t / "source.mkv", t / "video.hevc", t / "video.mkv", t / "recipe.json",
              t / "manifest.json", t / "analysis" / "idet.csv.gz", disc / "titles.json"):
        f.write_text("x", encoding="utf-8")
    return disc


def _prune(tmp_path: Path, *args: str) -> object:
    return CliRunner().invoke(app, ["--work", str(tmp_path / "work"), "prune", DISC, *args])


def _files(disc: Path) -> set[str]:
    return {str(p.relative_to(disc)) for p in disc.rglob("*") if p.is_file()}


def test_refuses_without_yes(tmp_path: Path) -> None:
    disc = _layout(tmp_path)
    before = _files(disc)
    result = _prune(tmp_path, "--iso", "--intermediates")
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert "--yes" in result.output  # type: ignore[attr-defined]
    assert _files(disc) == before


def test_iso_only(tmp_path: Path) -> None:
    disc = _layout(tmp_path)
    before = _files(disc)
    assert _prune(tmp_path, "--iso", "--yes").exit_code == 0  # type: ignore[attr-defined]
    assert before - _files(disc) == {"disc.iso", "disc.iso.map"}


def test_intermediates_only(tmp_path: Path) -> None:
    disc = _layout(tmp_path)
    before = _files(disc)
    assert _prune(tmp_path, "--intermediates", "--yes").exit_code == 0  # type: ignore[attr-defined]
    assert before - _files(disc) == {"titles/1/source.mkv", "titles/1/video.hevc",
                                     "titles/1/video.mkv"}


def test_nothing_asked_deletes_nothing(tmp_path: Path) -> None:
    disc = _layout(tmp_path)
    before = _files(disc)
    result = _prune(tmp_path, "--yes")
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert _files(disc) == before
