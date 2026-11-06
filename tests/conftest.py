"""Shared pytest configuration for the dvdup test suite."""

from __future__ import annotations

import os
import shlex
import stat
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

STUBS = Path(__file__).parent / "stubs"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "private_fixtures: reads the gitignored per-frame tables under "
        "tests/fixtures/_private/ (runs on the host and in the sandbox, not in public CI)")


@pytest.fixture
def stub_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """Put stub executables named `names` first on PATH; returns the stub directory."""
    bindir = tmp_path / "stubbin"
    bindir.mkdir()

    def install(*names: str) -> Path:
        for name in names:
            exe = bindir / name
            script = shlex.join([sys.executable, str(STUBS / "fake_tool.py")])
            exe.write_text(f'#!/bin/sh\nSTUB_NAME={shlex.quote(name)} exec {script} "$@"\n',
                           encoding="utf-8")
            exe.chmod(exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
        return bindir

    return install


@pytest.fixture(autouse=True)
def _fresh_version_cache() -> Iterator[None]:
    from dvdup import versions

    versions.CACHE.clear()
    yield
    versions.CACHE.clear()
