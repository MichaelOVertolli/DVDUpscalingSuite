"""Work-directory layout and containment checks (Design -> Work directory and files)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from dvdup.errors import ContainmentError, DvdupError

DISC_ID_RE = re.compile(r"^[0-9a-f]{16}$")


def ensure_inside(path: Path, root: Path) -> Path:
    """Resolve `path` and assert it lies inside `root` (or is `root`). Returns the resolved path."""
    resolved = path.resolve()
    base = root.resolve()
    if resolved != base and base not in resolved.parents:
        raise ContainmentError(f"{path} resolves to {resolved}, outside {base}")
    return resolved


def check_disc_id(disc_id: str) -> str:
    if not DISC_ID_RE.match(disc_id):
        raise DvdupError(f"disc id {disc_id!r} is not 16 lowercase hex digits")
    return disc_id


@dataclass(frozen=True)
class WorkDir:
    """The `--work` root: `work/{disc_id}/...`."""

    root: Path

    def disc(self, disc_id: str) -> DiscDir:
        path = ensure_inside(self.root / check_disc_id(disc_id), self.root)
        return DiscDir(path=path, work=self)

    @property
    def incoming(self) -> Path:
        return self.root / "_incoming"


@dataclass(frozen=True)
class DiscDir:
    path: Path
    work: WorkDir

    @property
    def disc_id(self) -> str:
        return self.path.name

    @property
    def iso(self) -> Path:
        return self.path / "disc.iso"

    @property
    def iso_map(self) -> Path:
        return self.path / "disc.iso.map"

    @property
    def video_ts(self) -> Path:
        return self.path / "VIDEO_TS"

    @property
    def disc_json(self) -> Path:
        return self.path / "disc.json"

    @property
    def titles_json(self) -> Path:
        return self.path / "titles.json"

    @property
    def pipeline_log(self) -> Path:
        return self.path / "pipeline.log"

    def title(self, n: int) -> TitleDir:
        if n < 1:
            raise DvdupError(f"title number {n} must be >= 1")
        return TitleDir(path=ensure_inside(self.path / "titles" / str(n), self.path), disc=self,
                        number=n)


@dataclass(frozen=True)
class TitleDir:
    path: Path
    disc: DiscDir
    number: int

    @property
    def source(self) -> Path:
        return self.path / "source.mkv"

    @property
    def analysis(self) -> Path:
        return self.path / "analysis"

    @property
    def recipe(self) -> Path:
        return self.path / "recipe.json"

    @property
    def script(self) -> Path:
        return self.path / "script.vpy"

    @property
    def hevc(self) -> Path:
        return self.path / "video.hevc"

    @property
    def video(self) -> Path:
        return self.path / "video.mkv"

    @property
    def hevc_partial(self) -> Path:
        return self.path / "video.partial.hevc"

    @property
    def video_partial(self) -> Path:
        return self.path / "video.partial.mkv"

    @property
    def manifest(self) -> Path:
        return self.path / "manifest.json"

    @property
    def logs(self) -> Path:
        return self.path / "logs"

    @property
    def stamps(self) -> Path:
        return self.path / ".stamps"

    @property
    def qc(self) -> Path:
        return self.path / "qc"
