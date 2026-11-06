"""`dvdup run`: stops with exit 2 on unlabeled titles; continues past a manual title and
summarizes; a mixed title makes the run exit 2."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from dvdup.cli import app
from dvdup.errors import NeedsHumanError
from dvdup.models import TitleInfo, Titles, dump_model
from dvdup.stages import run as run_mod

DISC = "0123456789abcdef"


def _disc(tmp_path: Path, names: dict[int, str | None]) -> None:
    disc = tmp_path / "work" / DISC
    (disc / "VIDEO_TS").mkdir(parents=True)
    titles = [TitleInfo(ix=n, length=100, duration_s=100.1, fps=29.97, kept=True,
                        output_name=name) for n, name in names.items()]
    titles.append(TitleInfo(ix=9, length=5, duration_s=5.0, fps=29.97, kept=False,
                            rejected_reason="too_short"))
    (disc / "titles.json").write_text(dump_model(Titles(disc_id=DISC, titles=titles)),
                                      encoding="utf-8")


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    seen: list[tuple[str, int]] = []

    def stage(name: str, manual: set[int] = frozenset()):  # type: ignore[no-untyped-def,assignment]
        def fn(ctx, disc_id, n, **kw):  # type: ignore[no-untyped-def]
            seen.append((name, n))
            if n in manual:
                raise NeedsHumanError(f"title {n}: Mixed: ... v2's per-range VFR ...")

        return fn

    monkeypatch.setattr(run_mod, "probe", lambda ctx, disc_id: None)
    monkeypatch.setattr(run_mod, "demux_title", stage("demux"))
    monkeypatch.setattr(run_mod, "classify_title", stage("classify", {2}))
    for name in ("filter_title", "encode_title", "mux_title", "qc_title"):
        monkeypatch.setattr(run_mod, name, stage(name))
    return seen


def _invoke(tmp_path: Path) -> object:
    return CliRunner().invoke(app, ["--work", str(tmp_path / "work"), "--out",
                                    str(tmp_path / "out"), "run", DISC])


def test_unlabeled_titles_stop_before_any_stage(tmp_path: Path,
                                                calls: list[tuple[str, int]]) -> None:
    _disc(tmp_path, {1: "One", 2: None})
    result = _invoke(tmp_path)
    assert result.exit_code == 2  # type: ignore[attr-defined]
    assert "label" in result.output  # type: ignore[attr-defined]
    assert calls == []


def test_continues_past_a_manual_title_and_summarizes(tmp_path: Path,
                                                      calls: list[tuple[str, int]]) -> None:
    _disc(tmp_path, {1: "One", 2: "Two", 3: "Three"})
    result = _invoke(tmp_path)
    assert result.exit_code == 2  # type: ignore[attr-defined]
    assert ("qc_title", 1) in calls and ("qc_title", 3) in calls
    assert ("filter_title", 2) not in calls
    out = result.output  # type: ignore[attr-defined]
    assert "title 1" in out and "done" in out
    assert "title 2" in out and "stopped" in out and "v2" in out


def test_all_titles_done_exits_0(tmp_path: Path, calls: list[tuple[str, int]]) -> None:
    _disc(tmp_path, {1: "One", 3: "Three"})
    result = _invoke(tmp_path)
    assert result.exit_code == 0, result.output  # type: ignore[attr-defined]
    assert [n for s, n in calls if s == "qc_title"] == [1, 3]
