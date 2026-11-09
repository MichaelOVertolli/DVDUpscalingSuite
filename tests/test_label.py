"""`dvdup label`: --set, interactive prompts, sanitizing, recipe update."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from dvdup.cli import app
from dvdup.models import Titles, dump_model, dump_recipe, load_recipe
from dvdup.stages.probe import classify_titles, parse_lsdvd
from tests.helpers import DISCS, make_recipe

DISC = "0123456789abcdef"


def _setup(tmp_path: Path) -> Path:
    data = parse_lsdvd((DISCS / "tv-b" / "lsdvd.yaml").read_text(encoding="utf-8"))
    titles = Titles(disc_id=DISC, titles=classify_titles(data, too_short_s=60.0))
    disc = tmp_path / "work" / DISC
    disc.mkdir(parents=True)
    (disc / "titles.json").write_text(dump_model(titles), encoding="utf-8")
    return disc


def _names(disc: Path) -> dict[int, str | None]:
    titles = Titles.model_validate_json((disc / "titles.json").read_text(encoding="utf-8"))
    return {t.ix: t.output_name for t in titles.titles}


def _invoke(tmp_path: Path, args: list[str], stdin: str | None = None) -> object:
    return CliRunner().invoke(app, ["--work", str(tmp_path / "work"), "label", DISC, *args],
                              input=stdin)


def test_set_names_one_title(tmp_path: Path) -> None:
    disc = _setup(tmp_path)
    result = _invoke(tmp_path, ["--set", "2", "Some Show - S01E02 - Pilot"])
    assert result.exit_code == 0, result.output  # type: ignore[attr-defined]
    names = _names(disc)
    assert names[2] == "Some Show - S01E02 - Pilot"
    assert names[1] is None


def test_name_is_sanitized(tmp_path: Path) -> None:
    disc = _setup(tmp_path)
    _invoke(tmp_path, ["--set", "1", "-Bad/Name: here?"])
    assert _names(disc)[1] == "Bad Name here"


def test_set_on_a_rejected_title_fails(tmp_path: Path) -> None:
    _setup(tmp_path)
    result = _invoke(tmp_path, ["--set", "5", "Play all"])
    assert result.exit_code == 1  # type: ignore[attr-defined]


def test_interactive_prompts_each_kept_title_and_blank_keeps(tmp_path: Path) -> None:
    disc = _setup(tmp_path)
    _invoke(tmp_path, ["--set", "3", "Old Three"])
    kept = [t.ix for t in Titles.model_validate_json(
        (disc / "titles.json").read_text(encoding="utf-8")).titles if t.kept]
    answers = ["Episode One", "", "", "Episode Four"] + [""] * (len(kept) - 4)
    result = _invoke(tmp_path, [], stdin="\n".join(answers) + "\n")
    assert result.exit_code == 0, result.output  # type: ignore[attr-defined]
    names = _names(disc)
    assert (names[1], names[2], names[3], names[4]) == ("Episode One", None, "Old Three",
                                                         "Episode Four")
    assert "2660" in result.output  # type: ignore[attr-defined]  # the listing shows durations


def test_existing_recipe_gets_the_new_name(tmp_path: Path) -> None:
    disc = _setup(tmp_path)
    recipe_path = disc / "titles" / "2" / "recipe.json"
    recipe_path.parent.mkdir(parents=True)
    recipe_path.write_text(dump_recipe(make_recipe(title=2, output_name=None)),
                           encoding="utf-8")
    _invoke(tmp_path, ["--set", "2", "Named Later"])
    assert load_recipe(recipe_path).output_name == "Named Later"


def test_a_name_with_no_usable_characters_is_an_error_line(tmp_path: Path) -> None:
    _setup(tmp_path)
    result = _invoke(tmp_path, ["--set", "1", "///"])
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert "error: " in result.output  # type: ignore[attr-defined]
    assert "no usable characters" in result.output  # type: ignore[attr-defined]


def test_a_name_another_kept_title_uses_is_refused(tmp_path: Path) -> None:
    disc = _setup(tmp_path)
    assert _invoke(tmp_path, ["--set", "1", "Episode One"]).exit_code == 0  # type: ignore[attr-defined]
    result = _invoke(tmp_path, ["--set", "2", "episode one"])  # one file on Windows
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert "error: " in result.output and "title 1" in result.output  # type: ignore[attr-defined]
    assert _names(disc)[2] is None
    # renaming a title to its own name is not a collision
    assert _invoke(tmp_path, ["--set", "1", "Episode One"]).exit_code == 0  # type: ignore[attr-defined]


def test_two_prompted_titles_given_one_name_are_refused(tmp_path: Path) -> None:
    disc = _setup(tmp_path)
    kept = [t.ix for t in Titles.model_validate_json(
        (disc / "titles.json").read_text(encoding="utf-8")).titles if t.kept]
    answers = ["Same", "Same"] + [""] * (len(kept) - 2)
    result = _invoke(tmp_path, [], stdin="\n".join(answers) + "\n")
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert "error: " in result.output  # type: ignore[attr-defined]
    assert set(_names(disc).values()) == {None}
