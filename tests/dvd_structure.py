"""A tiny VIDEO_TS built with dvdauthor from synthetic clips, so probe (real lsdvd), demux
(real ffmpeg -f dvdvideo) and disc_id (real IFOs) run for real. `build_video_ts`: one titleset per
title, so each title's audio attributes are its own; `build_one_titleset`: every title in VTS 1,
one after another in its title VOB set."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from tests.clips import make_clip


@dataclass(frozen=True)
class TitleSpec:
    seconds: float = 4.0
    audio: str = "ac3"
    kind: str = "progressive"
    subtitle: bool = False
    chapters: tuple[str, ...] = ("0", "00:00:02.000")


def _subtitle(vob: Path, work: Path) -> Path:
    png = work / "sub.png"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=red:size=200x40,format=rgba", "-frames:v", "1", str(png)],
                   check=True, capture_output=True)
    xml = work / "sub.xml"
    xml.write_text('<subpictures format="NTSC"><stream><spu start="00:00:01.00" '
                   f'end="00:00:02.50" image="{png}" xoffset="100" yoffset="380"/>'
                   "</stream></subpictures>\n", encoding="utf-8")
    out = vob.with_name(vob.stem + ".sub.vob")
    with vob.open("rb") as fin, out.open("wb") as fout:
        subprocess.run(["spumux", "-s", "0", str(xml)], stdin=fin, stdout=fout, check=True,
                       capture_output=False, stderr=subprocess.DEVNULL)
    return out


def build_video_ts(root: Path, titles: list[TitleSpec]) -> Path:
    """Write `root/VIDEO_TS`; returns `root` (the VIDEO_TS parent)."""
    work = root.parent / (root.name + ".src")
    work.mkdir(parents=True, exist_ok=True)
    sets = []
    for i, spec in enumerate(titles, 1):
        vob = make_clip(work / f"t{i}.vob", kind=spec.kind, seconds=spec.seconds,
                        audio=spec.audio, container="vob")
        if spec.subtitle:
            vob = _subtitle(vob, work)
        sub = '<subpicture lang="en"/>' if spec.subtitle else ""
        sets.append(f'<titleset><titles><video format="ntsc" aspect="4:3"/>{sub}'
                    f'<pgc><vob file="{vob}" chapters="{",".join(spec.chapters)}"/></pgc>'
                    "</titles></titleset>")
    xml = work / "dvd.xml"
    xml.write_text(f'<dvdauthor dest="{root}"><vmgm />{"".join(sets)}</dvdauthor>\n',
                   encoding="utf-8")
    subprocess.run(["dvdauthor", "-x", str(xml)], check=True, capture_output=True,
                   env={**os.environ, "VIDEO_FORMAT": "NTSC"})
    return root


def build_one_titleset(root: Path, seconds: list[float]) -> Path:
    """Write `root/VIDEO_TS` with one progressive AC-3 title per entry of `seconds`, all in VTS 1
    (one PGC each); returns `root`."""
    work = root.parent / (root.name + ".src")
    work.mkdir(parents=True, exist_ok=True)
    pgcs = []
    for i, secs in enumerate(seconds, 1):
        vob = make_clip(work / f"t{i}.vob", seconds=secs, container="vob")
        pgcs.append(f'<pgc><vob file="{vob}" chapters="0,00:00:02.000"/></pgc>')
    xml = work / "dvd.xml"
    xml.write_text(f'<dvdauthor dest="{root}"><vmgm /><titleset><titles>'
                   f'<video format="ntsc" aspect="4:3"/>{"".join(pgcs)}</titles></titleset>'
                   "</dvdauthor>\n", encoding="utf-8")
    subprocess.run(["dvdauthor", "-x", str(xml)], check=True, capture_output=True,
                   env={**os.environ, "VIDEO_FORMAT": "NTSC"})
    return root
