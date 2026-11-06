"""FakeRunner: scripted tool results for unit tests (tools that need a disc, or argv checks)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from dvdup.tools import CallLog, CompletedRun, RelayResult, ToolError

Handler = Callable[[str, list[str], Path | None], CompletedRun | None]


def ok(args: Sequence[str], stdout: str | bytes = b"", stderr: str = "") -> CompletedRun:
    out = stdout.encode() if isinstance(stdout, str) else stdout
    return CompletedRun(list(args), 0, out, stderr.encode(), 0.0)


class FakeRunner:
    """Calls go to the first handler that returns a result; an unhandled call fails the test."""

    def __init__(self, *handlers: Handler) -> None:
        self.handlers = list(handlers)
        self.calls: list[tuple[str, list[str]]] = []

    def version(self, tool: str) -> str:
        return f"{tool}-fake"

    def run(self, tool: str, args: Sequence[str], *, cwd: Path | None = None,
            stdin: bytes | None = None, stdout: Path | None = None, log: CallLog | None = None,
            env: Mapping[str, str] | None = None, check: bool = True) -> CompletedRun:
        argv = list(args)
        self.calls.append((tool, argv))
        for h in self.handlers:
            result = h(tool, argv, stdout)
            if result is not None:
                if stdout is not None and result.stdout:
                    stdout.write_bytes(result.stdout)
                if check and result.returncode != 0:
                    raise ToolError(tool, [tool, *argv], result.returncode,
                                    result.stderr.decode().splitlines()[-20:])
                return result
        raise AssertionError(f"unexpected call: {tool} {argv}")

    def relay(self, producer: str, producer_args: Sequence[str], consumer: str,
              consumer_args: Sequence[str], *, cwd: Path | None = None,
              log: CallLog | None = None,
              env: Mapping[str, str] | None = None) -> RelayResult:
        p = self.run(producer, producer_args)
        c = self.run(consumer, consumer_args)
        return RelayResult(sha256="0" * 64, nbytes=0, producer=p, consumer=c)

    def calls_of(self, tool: str) -> list[list[str]]:
        return [a for t, a in self.calls if t == tool]
