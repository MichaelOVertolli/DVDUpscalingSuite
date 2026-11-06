"""Tool version probes (`dvdup versions`, manifest contents). Probed once per process, cached."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

# tool -> (argv after the executable, regex whose group 1 (or a formatter) is the version)
PROBES: dict[str, tuple[list[str], str]] = {
    "ffmpeg": (["-version"], r"^ffmpeg version (\S+)"),
    "ffprobe": (["-version"], r"^ffprobe version (\S+)"),
    "x265": (["--version"], r"HEVC encoder version (\S+)"),
    "mkvmerge": (["--version"], r"^mkvmerge v(\S+)"),
    "mkvextract": (["--version"], r"^mkvextract v(\S+)"),
    "lsdvd": (["-V"], r"^lsdvd (\S+)"),
    "dvdbackup": (["--version"], r"^dvdbackup (\S+)"),
    "ddrescue": (["--version"], r"^GNU ddrescue (\S+)"),
    "vspipe": (["--version"], r"^Core (R\d+)"),
    "vs-python": (["-I", "-c", ("import importlib.metadata as m, vapoursynth, vsdeinterlace; "
                   "print('vapoursynth', m.version('vapoursynth'), 'vsjetpack', "
                   "m.version('vsjetpack'))")],
                  r"^vapoursynth (\S+) vsjetpack (\S+)"),
}
# Required by the pipeline from Stage 0 on a device or ISO; ddrescue/dvdbackup only for ingest.
REQUIRED = ("ffmpeg", "ffprobe", "x265", "mkvmerge", "mkvextract", "lsdvd", "vspipe", "vs-python")
OPTIONAL = ("dvdbackup", "ddrescue")


def parse_version(tool: str, text: str) -> str | None:
    """The version in a tool's `--version` text, or None if the regex finds nothing."""
    m = re.search(PROBES[tool][1], text, re.MULTILINE)
    if not m:
        return None
    if tool == "vs-python":
        return f"vapoursynth {m.group(1)}, vsjetpack {m.group(2)}"
    return m.group(1)


def vs_python() -> str:
    """The interpreter that runs VapourSynth-side scripts: `DVDUP_VS_PYTHON`, else this one."""
    return os.environ.get("DVDUP_VS_PYTHON") or sys.executable


def resolve(tool: str) -> str | None:
    """The executable path for a tool name (PATH lookup; `vs-python` via DVDUP_VS_PYTHON)."""
    if tool == "vs-python":
        exe = vs_python()
        return exe if os.path.exists(exe) else shutil.which(exe)
    return shutil.which(tool)


@dataclass(frozen=True)
class ToolVersion:
    tool: str
    version: str | None
    path: str | None
    required: bool


class VersionCache:
    def __init__(self) -> None:
        self._cache: dict[str, ToolVersion] = {}

    def clear(self) -> None:
        self._cache.clear()

    def get(self, tool: str) -> ToolVersion:
        if tool not in self._cache:
            self._cache[tool] = _probe(tool)
        return self._cache[tool]


def _probe(tool: str) -> ToolVersion:
    path = resolve(tool)
    version = None
    if path is not None and tool in PROBES:
        try:
            done = subprocess.run([path, *PROBES[tool][0]], capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=60, check=False)
            text = (done.stdout + done.stderr).decode("utf-8", errors="replace")
            version = parse_version(tool, text)
        except (OSError, subprocess.TimeoutExpired):
            version = None
    return ToolVersion(tool=tool, version=version, path=path, required=tool in REQUIRED)


CACHE = VersionCache()


def all_versions() -> list[ToolVersion]:
    return [CACHE.get(t) for t in (*REQUIRED, *OPTIONAL)]


def version_map(tools: tuple[str, ...] | list[str]) -> dict[str, str]:
    return {t: CACHE.get(t).version or "missing" for t in tools}
