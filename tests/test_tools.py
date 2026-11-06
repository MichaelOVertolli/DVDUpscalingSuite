"""ToolRunner: log line content, ToolError's stderr tail, the relay, the version cache."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

import pytest

from dvdup.tools import CallLog, SubprocessRunner, ToolError


def test_log_line_has_time_argv_version_exit_wall_and_stderr_tail(
        tmp_path: Path, stub_path: Callable[..., Path], monkeypatch: pytest.MonkeyPatch) -> None:
    stub_path("ffmpeg")
    monkeypatch.setenv("STUB_STDERR_LINES", "30")
    log = CallLog([tmp_path / "a.log", tmp_path / "pipeline.log"])
    run = SubprocessRunner().run("ffmpeg", ["-i", "my file.mkv"], log=log)
    assert run.returncode == 0
    for path in log.paths:
        text = path.read_text(encoding="utf-8")
        first = text.splitlines()[0]
        assert first.startswith("20")  # ISO timestamp
        assert "ffmpeg -i 'my file.mkv'" in first
        assert "| ffmpeg 9.9-stub |" in first
        assert "exit 0" in first
        assert " s |" in first
        assert "ffmpeg stderr line 29" in text
        assert "ffmpeg stderr line 10" in text
        assert "ffmpeg stderr line 9\n" not in text  # only the last 20 lines


def test_tool_error_carries_the_stderr_tail(stub_path: Callable[..., Path],
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    stub_path("mkvmerge")
    monkeypatch.setenv("STUB_EXIT", "2")
    monkeypatch.setenv("STUB_STDERR_LINES", "25")
    with pytest.raises(ToolError) as info:
        SubprocessRunner().run("mkvmerge", ["-o", "x.mkv"])
    err = info.value
    assert err.returncode == 2
    assert err.stderr_tail[-1] == "mkvmerge stderr line 24"
    assert len(err.stderr_tail) == 20
    assert "mkvmerge stderr line 24" in str(err)


def test_missing_tool_is_a_tool_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ToolError, match="not found"):
        SubprocessRunner().run("x265", ["--help"])


def test_relay_hash_and_every_byte_delivered(tmp_path: Path, stub_path: Callable[..., Path],
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    stub_path("vspipe", "x265")
    size = 3 * 1024 * 1024 + 17
    sink = tmp_path / "received.bin"
    monkeypatch.setenv("STUB_VSPIPE_EMIT_BYTES", str(size))
    monkeypatch.setenv("STUB_X265_SINK", str(sink))
    result = SubprocessRunner().relay("vspipe", ["-c", "y4m", "s.vpy", "-"],
                                      "x265", ["--input", "-"])
    expected = (bytes(range(256)) * 4096 * 4)[:size]
    assert result.nbytes == size
    assert result.sha256 == hashlib.sha256(expected).hexdigest()
    assert sink.read_bytes() == expected


def test_versions_are_probed_once_per_process(tmp_path: Path, stub_path: Callable[..., Path],
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    bindir = stub_path("ffprobe")
    runner = SubprocessRunner()
    assert runner.version("ffprobe") == "9.9-stub"
    (bindir / "ffprobe").unlink()  # a second probe would now fail
    assert runner.version("ffprobe") == "9.9-stub"
