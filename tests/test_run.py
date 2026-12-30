"""`dvdup run`: stops with exit 2 on unlabeled titles; continues past a manual title and
summarizes; a mixed title makes the run exit 2."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from dvdup.cli import app
from dvdup.errors import NeedsHumanError
from dvdup.models import Recipe, TitleInfo, Titles, dump_model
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


def test_a_bad_recipe_or_a_missing_file_fails_one_title_and_the_summary_prints(
        tmp_path: Path, calls: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch) -> None:
    def filter_title(ctx, disc_id, n, **kw):  # type: ignore[no-untyped-def]
        calls.append(("filter_title", n))
        if n == 1:
            Recipe.model_validate_json('{"schema": 1}')  # a hand-edited recipe gone wrong
        if n == 3:
            raise FileNotFoundError(2, "No such file or directory", "script.vpy")

    monkeypatch.setattr(run_mod, "filter_title", filter_title)
    _disc(tmp_path, {1: "One", 3: "Three", 4: "Four"})
    result = _invoke(tmp_path)
    assert result.exit_code == 1  # type: ignore[attr-defined]
    out = result.output  # type: ignore[attr-defined]
    lines = {ln.split()[1]: ln for ln in out.splitlines() if ln.startswith("title ")
             and ln.split()[1].isdigit()}
    assert sorted(lines) == ["1", "3", "4"], out
    assert "failed" in lines["1"] and "validation error" in lines["1"]
    assert "failed" in lines["3"] and "script.vpy" in lines["3"]
    assert "done" in lines["4"]
    assert ("qc_title", 4) in calls


def _cli(tmp_path: Path, *args: str) -> object:
    return CliRunner().invoke(app, ["--work", str(tmp_path / "work"), "--out",
                                    str(tmp_path / "out"), *args])


@pytest.mark.parametrize("stage", ["filter", "encode", "mux", "qc"])
def test_a_missing_recipe_is_an_error_line(tmp_path: Path, stage: str) -> None:
    _disc(tmp_path, {1: "One"})
    result = _cli(tmp_path, stage, DISC, "--title", "1")
    assert result.exit_code == 1  # type: ignore[attr-defined]
    out = result.output  # type: ignore[attr-defined]
    assert "error: " in out and "recipe.json does not exist" in out and "classify" in out


def test_an_invalid_hand_edited_recipe_is_an_error_line(tmp_path: Path) -> None:
    from tests.helpers import recipe_dict

    _disc(tmp_path, {1: "One"})
    bad = recipe_dict(**{"plan.crop": [0, 0, 3, 0]})
    path = tmp_path / "work" / DISC / "titles" / "1" / "recipe.json"
    path.parent.mkdir(parents=True)
    import json

    path.write_text(json.dumps(bad), encoding="utf-8")
    result = _cli(tmp_path, "filter", DISC, "--title", "1")
    assert result.exit_code == 1  # type: ignore[attr-defined]
    out = result.output  # type: ignore[attr-defined]
    assert "error: " in out and "even" in out and "Traceback" not in out


def test_an_unknown_title_number_is_an_error_line(tmp_path: Path) -> None:
    _disc(tmp_path, {1: "One"})
    result = _cli(tmp_path, "demux", DISC, "--title", "7")
    assert result.exit_code == 1  # type: ignore[attr-defined]
    out = result.output  # type: ignore[attr-defined]
    assert "error: " in out and "title 7" in out and "titles.json" in out


def test_the_summary_lists_refused_titles_with_the_reason(
        tmp_path: Path, calls: list[tuple[str, int]]) -> None:
    _disc(tmp_path, {1: "One", 3: "Three"})
    path = tmp_path / "work" / DISC / "titles.json"
    titles = Titles.model_validate_json(path.read_text(encoding="utf-8"))
    titles.titles.append(TitleInfo(ix=2, length=100, duration_s=100.1, fps=29.97, kept=False,
                                   rejected_reason="unrescued"))
    path.write_text(dump_model(titles), encoding="utf-8")
    result = _invoke(tmp_path)
    assert result.exit_code == 0, result.output  # type: ignore[attr-defined]
    out = result.output  # type: ignore[attr-defined]
    lines = [ln for ln in out.splitlines() if ln.startswith("title ") and ln.split()[1].isdigit()]
    assert [ln.split()[:3] for ln in lines] == [["title", "1", "done"], ["title", "2", "refused"],
                                                ["title", "3", "done"]], out
    assert "unrescued" in lines[1]
    assert ("demux", 2) not in calls


@pytest.mark.parametrize("command", ["ingest", "run"])
def test_allow_unrescued_is_documented_in_help(command: str) -> None:
    result = CliRunner().invoke(app, [command, "--help"], env={"COLUMNS": "200"})
    out = " ".join(result.output.split())  # type: ignore[attr-defined]
    assert "--allow-unrescued" in out
    assert "refused" in out
