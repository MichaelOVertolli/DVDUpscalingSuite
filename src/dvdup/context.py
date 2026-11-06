"""Per-invocation settings shared by every stage: directories, force, verbosity, the runner."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from dvdup import __version__
from dvdup.paths import DiscDir, TitleDir, WorkDir
from dvdup.tools import CallLog, SubprocessRunner, ToolRunner


def timestamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


@dataclass
class Context:
    work: Path
    out: Path
    force: bool = False
    verbose: bool = False
    runner: ToolRunner = field(default_factory=SubprocessRunner)

    @property
    def workdir(self) -> WorkDir:
        return WorkDir(self.work)

    def disc(self, disc_id: str) -> DiscDir:
        return self.workdir.disc(disc_id)

    def stage_log(self, disc: DiscDir, stage: str, title: TitleDir | None = None) -> CallLog:
        paths = [disc.pipeline_log]
        if title is not None:
            paths.insert(0, title.logs / f"{stage}-{timestamp()}.log")
        return CallLog(paths)

    def say(self, message: str) -> None:
        print(message, file=sys.stderr if message.startswith("warning") else sys.stdout)

    def debug(self, message: str) -> None:
        if self.verbose:
            print(message, file=sys.stderr)


DVDUP_VERSION = __version__
