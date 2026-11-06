"""Synthetic clips made with ffmpeg at test time (plumbing only; never stage-4 decisions)."""

from __future__ import annotations

import subprocess
from pathlib import Path

FFMPEG = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y"]

VIDEO = {
    # progressive 29.97 coded as interlaced MPEG-2, like a DVD
    "progressive": ("testsrc2=size=720x480:rate=30000/1001", ""),
    # 23.976 film, hard telecined to 29.97 (3:2)
    "telecine": ("testsrc2=size=720x480:rate=24000/1001", "telecine=first_field=top:pattern=23"),
    # true 59.94 fields woven to 29.97 interlaced frames
    "interlaced": ("testsrc2=size=720x480:rate=60000/1001",
                   "tinterlace=mode=interleave_top"),
}
AUDIO = {
    "ac3": ["-c:a", "ac3", "-b:a", "192k"],
    "pcm16": ["-c:a", "pcm_dvd"],
    "pcm24": ["-c:a", "pcm_dvd", "-sample_fmt", "s32"],
}


def run(args: list[str]) -> None:
    subprocess.run(args, check=True, stdin=subprocess.DEVNULL, capture_output=True)


def make_clip(path: Path, *, kind: str = "progressive", seconds: float = 3.0,
              audio: str | None = "ac3", container: str = "mkv", chapters: bool = True,
              gop: int = 15, open_gop: bool = False, video_delay_s: float = 0.0,
              aspect: str = "4:3") -> Path:
    """A 720x480 MPEG-2 clip. container 'mkv' gets two chapters; 'vob' is `-f dvd`."""
    src, vf = VIDEO[kind]
    args = [*FFMPEG, "-f", "lavfi", "-i", f"{src}:duration={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}"]
    meta = None
    if chapters and container == "mkv":
        meta = path.with_suffix(".ffmeta")
        half = int(seconds * 500)
        meta.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND="
                        f"{half}\ntitle=One\n[CHAPTER]\nTIMEBASE=1/1000\nSTART={half}\nEND="
                        f"{int(seconds * 1000)}\ntitle=Two\n", encoding="utf-8")
        args += ["-i", str(meta)]
    args += ["-map", "0:v"] + (["-map", "1:a"] if audio else [])
    if meta is not None:
        args += ["-map_chapters", str(2 if audio else 1)]
    if vf:
        args += ["-vf", vf]
    args += ["-c:v", "mpeg2video", "-b:v", "6M", "-g", str(gop), "-bf", "2",
             "-flags", "+ilme+ildct" + ("" if open_gop else "+cgop"), "-top", "1",
             "-sc_threshold", "1000000000",
             "-aspect", aspect]
    if audio:
        args += [*AUDIO[audio], "-ac", "2"]
    if video_delay_s:
        args += ["-output_ts_offset", "0"]
    if container == "vob":
        args += ["-f", "dvd"]
    args.append(str(path))
    run(args)
    if video_delay_s:
        shifted = path.with_name(path.stem + ".delayed" + path.suffix)
        run([*FFMPEG, "-itsoffset", str(video_delay_s), "-i", str(path), "-i", str(path),
             "-map", "0:v", "-map", "1:a?", "-map", "1:s?", "-c", "copy", "-map_chapters", "1",
             str(shifted)])
        shifted.replace(path)
    return path
