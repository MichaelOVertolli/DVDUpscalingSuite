"""`dvdup bench`: the seeded offset stays within 10-90% of the title; the result table."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from dvdup.bench import BenchRow, bench_offset, format_table
from dvdup.cli import app
from dvdup.errors import DvdupError
from dvdup.models import dump_recipe
from tests.helpers import make_recipe


@pytest.mark.parametrize("seed", range(50))
def test_offset_within_10_to_90_percent(seed: int) -> None:
    duration, seconds = 3000.0, 60.0
    off = bench_offset(duration, seconds, seed)
    assert 0.1 * duration <= off
    assert off + seconds <= 0.9 * duration


def test_offset_is_reproducible_per_seed() -> None:
    assert bench_offset(3000.0, 60.0, 7) == bench_offset(3000.0, 60.0, 7)
    assert bench_offset(3000.0, 60.0, 7) != bench_offset(3000.0, 60.0, 8)


def test_short_title_is_refused() -> None:
    with pytest.raises(DvdupError, match="too short"):
        bench_offset(60.0, 60.0, 1)


def test_table() -> None:
    rows = [BenchRow("medium", 12.5, 10_485_760, 0.9912, None),
            BenchRow("slow", 30.0, 9_437_184, 1.0, None)]
    lines = format_table(rows, reference="slow").splitlines()
    assert lines[0].split() == ["preset", "wall_s", "size_MiB", "SSIM_vs_slow", "VMAF"]
    assert lines[1].split() == ["medium", "12.5", "10.0", "0.9912", "-"]
    assert lines[2].split() == ["slow", "30.0", "9.0", "1.0000", "-"]


def _bench(tmp_path: Path, *args: str) -> object:
    recipe = make_recipe()  # a 10-s title
    title = tmp_path / "work" / recipe.disc_id / "titles" / "1"
    title.mkdir(parents=True)
    (title / "recipe.json").write_text(dump_recipe(recipe), encoding="utf-8")
    return CliRunner().invoke(app, ["--work", str(tmp_path / "work"), "bench", recipe.disc_id,
                                    "--title", "1", *args])


def test_cli_short_title_is_an_error_line(tmp_path: Path) -> None:
    result = _bench(tmp_path, "--seconds", "60")
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert "error: " in result.output and "too short" in result.output  # type: ignore[attr-defined]


def test_cli_unknown_preset_is_an_error_line(tmp_path: Path) -> None:
    result = _bench(tmp_path, "--seconds", "1", "--presets", "fast,warp")
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert "error: " in result.output and "'warp'" in result.output  # type: ignore[attr-defined]
