"""ToolRunner protocol and SubprocessRunner (Design -> Tool runner, logging).

argv lists only (never a shell); stdin is /dev/null unless given; every call is appended to its
log files with an ISO timestamp, the display argv, the tool version, the exit code, the wall time
and the last 20 stderr lines.
"""

from __future__ import annotations

import hashlib
import os
import shlex
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Protocol

from dvdup.errors import DvdupError
from dvdup.versions import CACHE, resolve

STDERR_TAIL = 20
CHUNK = 1024 * 1024


@dataclass
class CallLog:
    """The log files one call is appended to (a stage log and pipeline.log)."""

    paths: list[Path] = field(default_factory=list)

    def write(self, text: str) -> None:
        for p in self.paths:
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as fh:
                fh.write(text)


@dataclass
class CompletedRun:
    argv: list[str]
    returncode: int
    stdout: bytes
    stderr: bytes
    wall_s: float

    @property
    def text(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")

    @property
    def stderr_text(self) -> str:
        return self.stderr.decode("utf-8", errors="replace")


@dataclass
class RelayResult:
    sha256: str
    nbytes: int
    producer: CompletedRun
    consumer: CompletedRun


class ToolError(DvdupError):
    def __init__(self, tool: str, argv: Sequence[str], returncode: int | None,
                 stderr_tail: list[str], message: str = "") -> None:
        self.tool = tool
        self.argv = list(argv)
        self.returncode = returncode
        self.stderr_tail = stderr_tail
        head = message or f"{tool} exited {returncode}"
        tail = "\n".join(f"  {line}" for line in stderr_tail)
        super().__init__(f"{head}: {shlex.join(self.argv)}" + (f"\n{tail}" if tail else ""))


def tail_lines(data: bytes, n: int = STDERR_TAIL) -> list[str]:
    lines = data.decode("utf-8", errors="replace").splitlines()
    return [line.rstrip() for line in lines[-n:]]


class ToolRunner(Protocol):
    def run(self, tool: str, args: Sequence[str], *, cwd: Path | None = None,
            stdin: bytes | None = None, stdout: Path | None = None, log: CallLog | None = None,
            env: Mapping[str, str] | None = None, check: bool = True) -> CompletedRun: ...

    def relay(self, producer: str, producer_args: Sequence[str], consumer: str,
              consumer_args: Sequence[str], *, cwd: Path | None = None,
              log: CallLog | None = None,
              env: Mapping[str, str] | None = None) -> RelayResult: ...

    def version(self, tool: str) -> str: ...


def _log_entry(tool: str, version: str, run: CompletedRun) -> str:
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    head = (f"{stamp} | {tool} {version} | exit {run.returncode} | {run.wall_s:.2f} s | "
            f"{shlex.join(run.argv)}\n")
    return head + "".join(f"    {line}\n" for line in tail_lines(run.stderr))


class SubprocessRunner:
    """The production runner: real executables, `shell=False`, logged."""

    def version(self, tool: str) -> str:
        return CACHE.get(tool).version or "unknown"

    def _exe(self, tool: str) -> str:
        exe = resolve(tool)
        if exe is None:
            raise ToolError(tool, [tool], None, [], f"{tool} not found on PATH")
        return exe

    def _env(self, env: Mapping[str, str] | None) -> dict[str, str] | None:
        if env is None:
            return None
        merged = dict(os.environ)
        merged.update(env)
        return merged

    def run(self, tool: str, args: Sequence[str], *, cwd: Path | None = None,
            stdin: bytes | None = None, stdout: Path | None = None, log: CallLog | None = None,
            env: Mapping[str, str] | None = None, check: bool = True) -> CompletedRun:
        argv = [self._exe(tool), *args]
        display = [tool, *args]
        start = time.monotonic()
        out_fh: IO[bytes] | None = stdout.open("wb") if stdout is not None else None
        try:
            done = subprocess.run(argv, cwd=cwd, input=stdin,
                                  stdin=None if stdin is not None else subprocess.DEVNULL,
                                  stdout=out_fh if out_fh is not None else subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=self._env(env), check=False)
        finally:
            if out_fh is not None:
                out_fh.close()
        run = CompletedRun(argv=display, returncode=done.returncode,
                           stdout=done.stdout if out_fh is None else b"",
                           stderr=done.stderr, wall_s=time.monotonic() - start)
        if log is not None:
            log.write(_log_entry(tool, self.version(tool), run))
        if check and run.returncode != 0:
            raise ToolError(tool, display, run.returncode, tail_lines(run.stderr))
        return run

    def relay(self, producer: str, producer_args: Sequence[str], consumer: str,
              consumer_args: Sequence[str], *, cwd: Path | None = None,
              log: CallLog | None = None,
              env: Mapping[str, str] | None = None) -> RelayResult:
        """producer stdout -> (sha256 over every byte, 1 MiB chunks) -> consumer stdin."""
        p_argv = [self._exe(producer), *producer_args]
        c_argv = [self._exe(consumer), *consumer_args]
        start = time.monotonic()
        full_env = self._env(env)
        prod = subprocess.Popen(p_argv, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=full_env)
        cons = subprocess.Popen(c_argv, cwd=cwd, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=full_env)
        errs: dict[str, bytes] = {}

        def drain(name: str, stream: IO[bytes]) -> None:
            errs[name] = stream.read()

        assert prod.stdout and prod.stderr and cons.stdin and cons.stdout and cons.stderr
        threads = [threading.Thread(target=drain, args=("p", prod.stderr)),
                   threading.Thread(target=drain, args=("c", cons.stderr)),
                   threading.Thread(target=drain, args=("cout", cons.stdout))]
        for t in threads:
            t.start()
        digest = hashlib.sha256()
        nbytes = 0
        broken = False
        while True:
            chunk = prod.stdout.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
            nbytes += len(chunk)
            if not broken:
                try:
                    cons.stdin.write(chunk)
                except BrokenPipeError:
                    broken = True
        try:
            cons.stdin.close()
        except BrokenPipeError:
            broken = True
        prc, crc = prod.wait(), cons.wait()
        for t in threads:
            t.join()
        wall = time.monotonic() - start
        p_run = CompletedRun([producer, *producer_args], prc, b"", errs.get("p", b""), wall)
        c_run = CompletedRun([consumer, *consumer_args], crc, errs.get("cout", b""),
                             errs.get("c", b""), wall)
        if log is not None:
            log.write(_log_entry(producer, self.version(producer), p_run))
            log.write(_log_entry(consumer, self.version(consumer), c_run))
        if prc != 0:
            raise ToolError(producer, p_run.argv, prc, tail_lines(p_run.stderr))
        if crc != 0 or broken:
            raise ToolError(consumer, c_run.argv, crc, tail_lines(c_run.stderr),
                            f"{consumer} exited {crc}" + (" (closed its input early)"
                                                          if broken else ""))
        return RelayResult(sha256=digest.hexdigest(), nbytes=nbytes, producer=p_run,
                           consumer=c_run)
