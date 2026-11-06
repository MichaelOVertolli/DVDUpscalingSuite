"""`dvdup versions`: regex per tool on captured --version strings; a missing tool exits 1."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from dvdup.cli import app
from dvdup.versions import parse_version

CAPTURED = {
    "ffmpeg": (("ffmpeg version 8.0.1-3ubuntu2 Copyright (c) 2000-2025 the FFmpeg developers\n"
               "built with gcc 15"), "8.0.1-3ubuntu2"),
    "ffprobe": ("ffprobe version 8.0.1-3ubuntu2 Copyright (c) 2007-2025", "8.0.1-3ubuntu2"),
    "x265": (("x265 [info]: HEVC encoder version 4.1+1-1d117be\n"
             "x265 [info]: build info [Linux][GCC 15.2.0][64 bit] 8bit+10bit+12bit"), "4.1+1-1d117be"),
    "mkvmerge": ("mkvmerge v97.0 ('You Don't Have A Clue') 64-bit", "97.0"),
    "mkvextract": ("mkvextract v97.0 ('You Don't Have A Clue') 64-bit", "97.0"),
    "lsdvd": ('lsdvd 0.21 - GPL Copyright (c) 2002-2005, 2014 "Written" by Chris Phillips', "0.21"),
    "dvdbackup": ("dvdbackup 0.4.2\nCopyright (C) 2002 Olaf Beck", "0.4.2"),
    "ddrescue": ("GNU ddrescue 1.30\nCopyright (C) 2026 Antonio Diaz Diaz.", "1.30"),
    "vspipe": (("VapourSynth Video Processing Library\nCopyright (c) 2012-2026 Fredrik Mellbin\n"
               "Core R82\nAPI R4.3"), "R82"),
    "vs-python": ("vapoursynth 82 vsjetpack 2.2.6", "vapoursynth 82, vsjetpack 2.2.6"),
}


@pytest.mark.parametrize("tool", sorted(CAPTURED))
def test_regex_per_tool(tool: str) -> None:
    text, expected = CAPTURED[tool]
    assert parse_version(tool, text) == expected


def test_unparseable_text_gives_none() -> None:
    assert parse_version("x265", "something else") is None


def test_missing_tool_exits_1(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    result = CliRunner().invoke(app, ["versions"])
    assert result.exit_code == 1
    assert "missing" in result.output


@pytest.mark.integration
def test_versions_in_the_image_all_present() -> None:
    result = CliRunner().invoke(app, ["versions"])
    assert result.exit_code == 0, result.output
    assert "8.0.1" in result.output and "R82" in result.output
