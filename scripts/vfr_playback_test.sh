#!/usr/bin/env bash
# Make the VFR playback-test clips for plan dvd-pipeline-v2_d9949c7c, Pre-unit P step 1, from
# scratch. Runs on the host (Git Bash or Linux); needs docker and the runtime image. Every tool
# runs in the image with --network none.
#
#   scripts/vfr_playback_test.sh [out_dir] [preset] [crf] [image]
#
# out_dir  default <repo>/out/playback-test (gitignored). Its .mkv clips and README.txt are
#          rewritten on every run. Intermediates, timestamps files, subtitles and verify.json
#          go to <out_dir>.build, which is emptied first.
# preset   x265 preset, default fast. crf: default 20. image: default dvdup:dev.
#
# What it makes (see the README.txt it writes): vfr-test, vfr-test-videofirst, vfr-test-novui,
# vfr-test-dd60, vfr-test-burnin, vfr-test-srt, cfr60-test, ctrl-23976, ctrl-5994, colour-601,
# colour-709, colour-601-vui (.mkv). Mechanism as the plan's "Verified 2026-11-08" 1-5: frames
# piped as y4m at the nominal rate into x265, then mkvmerge --timestamps with a
# "# timestamp format v2" file. All timing is on a tick of 1001/120000 s (a 23.976 frame is 5
# ticks, a 59.94 frame 2), so frame times, range boundaries and pan positions are exact
# integers. vfr-test-dd60 gets its DefaultDuration from mkvpropedit after the mux (mkvmerge
# ignores --default-duration when --timestamps is given). The VobSub track is written directly
# (.idx + .sub: DVD SPU RLE in MPEG-PS packs), because the image has no spumux and ffmpeg
# cannot turn text into bitmap subtitles.
#
# Afterwards it checks every file (frame pts against the exact times, range boundaries, video
# end time, 3:2 run lengths, beep onsets, tracks and default flags, VUI and Matroska colour) and
# exits 1 if a check fails. Takes about half an hour at the default preset.
set -euo pipefail

repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
out="${1:-$repo/out/playback-test}"
preset="${2:-fast}"
crf="${3:-20}"
image="${4:-dvdup:dev}"
build="$out.build"
clips=(vfr-test vfr-test-videofirst vfr-test-novui vfr-test-dd60 vfr-test-burnin vfr-test-srt
       cfr60-test ctrl-23976 ctrl-5994 colour-601 colour-709 colour-601-vui)

mkdir -p -- "$out"
rm -rf -- "$build"
mkdir -p -- "$build"
for c in "${clips[@]}"; do rm -f -- "$out/$c.mkv"; done

# Git Bash on Windows: keep /o and /b as container paths, and hand docker C:/... host paths.
export MSYS_NO_PATHCONV=1
host_out="$(cd -- "$out" && pwd)"
host_build="$(cd -- "$build" && pwd)"
if command -v cygpath >/dev/null 2>&1; then
    host_out="$(cygpath -m "$host_out")"
    host_build="$(cygpath -m "$host_build")"
fi
in_image() {  # in_image args...: python in the image, out and build mounted, no network
    docker run --rm --network none -v "$host_out:/o" -v "$host_build:/b" --entrypoint python \
        "$image" "$@"
}

cat >"$build/gen.py" <<'GEN_PY'
"""Make the Pre-unit P playback-test clips (runs inside dvdup:dev, --network none).

argv: <out_dir> <build_dir> <preset> <crf> [clip ...]
All timing is on a tick of 1001/120000 s: a 23.976 frame is 5 ticks, a 59.94 frame 2 ticks,
so every frame time, range boundary and pan position is an exact integer number of ticks.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
from dataclasses import dataclass, field
from fractions import Fraction as Fr
from pathlib import Path

import numpy as np

OUT, BUILD = Path(sys.argv[1]), Path(sys.argv[2])
PRESET, CRF = sys.argv[3], sys.argv[4]
ONLY = set(sys.argv[5:])
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
FF = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y"]
TICK = Fr(1001, 120000)               # seconds
STEP = {"F": 5, "V": 2}               # ticks per unique frame
PX_PER_TICK = 3                       # pan: 15 px per 23.976 frame, 6 px per 59.94 frame
PERIOD = 480                          # the strip repeats every 480 px
W, H, BAND_Y, BAND_H = 1920, 1080, 240, 600
RATE_TEXT = {"F": "23.976", "V": "59.94"}
POOLS = str(len(os.sched_getaffinity(0)))
SR = 48000
BEEP_S = 0.15


def run(args: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True, **kw)


def secs(ticks: int) -> Fr:
    return ticks * TICK


# ---------------------------------------------------------------- clip specs
@dataclass
class Clip:
    name: str
    ranges: list[tuple[str, int]]     # (F|V, unique frames)
    mode: str = "vfr"                 # vfr | cfr60 | cfr24
    novui: bool = False
    dd60: bool = False
    subs: str | None = None           # vobsub | srt | burnin
    beeps_at_boundaries: bool = True
    # filled in by layout()
    segs: list[dict] = field(default_factory=list)
    slots: int = 0
    total_ticks: int = 0

    @property
    def boundaries(self) -> list[int]:
        return [s["T0"] for s in self.segs[1:]]


MAIN = [("F", 720), ("V", 900), ("F", 720), ("V", 900), ("F", 720)]
VFIRST = [("V", 900), ("F", 720), ("V", 900), ("F", 720), ("V", 1800)]
CLIPS = [
    Clip("vfr-test", MAIN, subs="vobsub"),
    Clip("vfr-test-videofirst", VFIRST),
    Clip("vfr-test-novui", MAIN, novui=True),
    Clip("vfr-test-dd60", MAIN, dd60=True),
    Clip("vfr-test-burnin", MAIN, subs="burnin"),
    Clip("vfr-test-srt", MAIN, subs="srt"),
    Clip("cfr60-test", MAIN, mode="cfr60", subs="vobsub"),   # run (b) covers it too
    Clip("ctrl-23976", [("F", 2880)], mode="cfr24", beeps_at_boundaries=False),
    Clip("ctrl-5994", [("V", 7200)], mode="cfr60", beeps_at_boundaries=False),
]


def layout(c: Clip) -> None:
    slot = tick = uniq = 0
    for i, (kind, frames) in enumerate(c.ranges):
        k = kind
        if c.mode == "cfr60" and kind == "F":
            k = "F32"
            assert frames % 2 == 0
            nslots = frames * 5 // 2
        else:
            nslots = frames
        c.segs.append(dict(i=i, kind=kind, k=k, S=slot, n=nslots, T0=tick, U0=uniq,
                           frames=frames))
        slot += nslots
        tick += frames * STEP[kind]
        uniq += frames
    c.slots, c.total_ticks = slot, tick


# ---------------------------------------------------------------- expressions
def seg_expr(s: dict, what: str) -> str:
    m = f"(n-{s['S']})"
    if s["k"] == "F32":
        k = f"floor((2*{m}+1)/5)"
        return f"({s['T0']}+5*{k})" if what == "tick" else f"({s['U0']}+{k})"
    if what == "tick":
        return f"({s['T0']}+{STEP[s['k']]}*{m})"
    return f"({s['U0']}+{m})"


def piecewise(c: Clip, what: str) -> str:
    expr = seg_expr(c.segs[-1], what)
    for s in reversed(c.segs[:-1]):
        expr = f"if(lt(n,{s['S'] + s['n']}),{seg_expr(s, what)},{expr})"
    return expr


def esc(text: str) -> str:
    """A literal for drawtext's text inside a quoted filter-script option."""
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’").replace("%", "\\%")


def drawtext(text: str, *, x: str, y: str, size: int, color: str = "white", font: str = FONT,
             enable: str | None = None, border: int = 0) -> str:
    opts = [f"fontfile={font}", f"fontsize={size}", f"fontcolor={color}", f"x={x}", f"y={y}",
            f"text='{text}'"]
    if border:
        opts += [f"borderw={border}", "bordercolor=black"]
    if enable:
        opts.append(f"enable='{enable}'")
    return "drawtext=" + ":".join(opts)


# ---------------------------------------------------------------- cues
def cues(c: Clip) -> list[tuple[Fr, Fr, str]]:
    out = []
    for j, s in enumerate(c.segs[1:], 1):
        b = secs(s["T0"])
        a, z = RATE_TEXT[c.segs[j - 1]["kind"]], RATE_TEXT[s["kind"]]
        out.append((b - 2, b + 2, f"switch {j}: {a} → {z}"))
    return out


# ---------------------------------------------------------------- strip
def make_strip() -> Path:
    strip = BUILD / "strip.png"
    if strip.exists():
        return strip
    p = f"mod(X,{PERIOD})"
    bars = "+".join([f"between({p},0,47)", f"between({p},96,119)", f"between({p},144,155)",
                     f"between({p},180,185)", f"between({p},210,212)",
                     f"between({p},240,299)*lt(mod({p},4),2)",
                     f"between({p},330,449)*lt(mod({p},8),4)"])
    lum = (f"if(lt(Y,200),255*mod(floor(X/40)+floor(Y/40),2),"
           f"if(lt(Y,400),255*gt({bars},0),128))")
    g = [f"color=c=black:size={PERIOD * 5}x{BAND_H}:rate=1", "format=gray",
         f"geq=lum='{lum}'", "format=rgb24"]
    for i in range(5):
        g.append(f"drawbox=x={PERIOD * i + 460}:y=0:w=8:h={BAND_H}:color=red:t=fill")
    for j in range(PERIOD * 5 // 120):
        g.append(drawtext(chr(65 + j % 4), x=str(120 * j + 22), y="430", size=130,
                          color="black", font=MONO))
    (BUILD / "strip.fg").write_text(",".join(g) + "[v]\n", encoding="utf-8")
    run([*FF, "-/filter_complex", str(BUILD / "strip.fg"), "-map", "[v]", "-frames:v", "1",
         str(strip)])
    return strip


# ---------------------------------------------------------------- video
def video_graph(c: Clip) -> str:
    tick = piecewise(c, "tick")
    uniq = piecewise(c, "uniq")
    g = [f"crop=w={W}:h={BAND_H}:x='mod({PX_PER_TICK}*{tick},{PERIOD})':y=0",
         f"pad=w={W}:h={H}:x=0:y={BAND_Y}:color=black",
         f"drawbox=x=0:y={BAND_Y + BAND_H}:w={W}:h={H - BAND_Y - BAND_H}:color=0x202020:t=fill",
         drawtext(esc(c.name + ".mkv"), x="40", y="24", size=64),
         drawtext(f"frame %{{eif\\:{uniq}\\:d\\:5}}", x="w-tw-40", y="24", size=64, font=MONO),
         drawtext(f"t %{{eif\\:floor(({tick})*1001/120000)\\:d}}."
                  f"%{{eif\\:mod(floor(({tick})*1001/120),1000)\\:d\\:3}} s",
                  x="w-tw-40", y="120", size=64, font=MONO)]
    nseg = len(c.segs)
    for s in c.segs:
        label = RATE_TEXT[s["kind"]] + " fps"
        if s["k"] == "F32":
            label = "23.976 as 3:2 in 59.94"
        if nseg > 1:
            label += f"   range {s['i'] + 1}/{nseg}"
        col = "yellow" if s["kind"] == "F" else "cyan"
        g.append(drawtext(esc(label), x="40", y="112", size=84, color=col,
                          enable=f"between(n,{s['S']},{s['S'] + s['n'] - 1})"))
    if c.subs == "burnin":
        for a, z, text in cues(c):
            g.append(drawtext(esc(text), x="(w-tw)/2", y=f"{H - 170}", size=72, border=5,
                              enable=f"gte({tick},{float(a / TICK)})*lt({tick},{float(z / TICK)})"))
    g +=["scale=out_color_matrix=bt601:out_range=tv", "format=yuv420p10le"]
    return "[0:v]" + ",".join(g) + "[v]\n"


def nominal(c: Clip) -> str:
    return "24000/1001" if c.mode == "cfr24" else "60000/1001"


def x265_args(hevc: Path, fps: str, *, novui: bool, colour: str) -> list[str]:
    a = ["x265", "--y4m", "--input", "-", "--output", str(hevc), "--crf", CRF,
         "--preset", PRESET, "--profile", "main10", "--output-depth", "10",
         "--colorprim", colour, "--transfer", colour, "--colormatrix", colour,
         "--range", "limited", "--chromaloc", "0", "--sar", "1:1", "--fps", fps,
         "--pools", POOLS, "--log-level", "error", "--no-progress"]
    if novui:
        a.append("--no-vui-timing-info")
    return a


def encode(ff_args: list[str], x265: list[str]) -> None:
    ff = subprocess.Popen([*ff_args, "-strict", "-1", "-f", "yuv4mpegpipe", "-"],
                          stdout=subprocess.PIPE)
    # x265 4.1 logs "unable to set thread affinity for NUMA node mask" in the container (no
    # /sys/devices/system/node); harmless, so its stderr is shown only on failure.
    x = subprocess.run(x265, stdin=ff.stdout, stderr=subprocess.PIPE, text=True)
    ff.stdout.close()
    if ff.wait() or x.returncode:
        raise SystemExit(f"encode failed: ffmpeg {ff.returncode}, x265 {x.returncode}\n{x.stderr}")


def make_video(c: Clip, strip: Path) -> Path:
    fg = BUILD / f"{c.name}.fg"
    fg.write_text(video_graph(c), encoding="utf-8")
    hevc = BUILD / f"{c.name}.hevc"
    fps = nominal(c)
    encode([*FF, "-loop", "1", "-framerate", fps, "-i", str(strip), "-/filter_complex", str(fg),
            "-map", "[v]", "-frames:v", str(c.slots)],
           x265_args(hevc, fps, novui=c.novui, colour="smpte170m"))
    return hevc


def write_timestamps(c: Clip) -> Path:
    lines = ["# timestamp format v2"]
    for s in c.segs:
        for m in range(s["frames"]):
            t = s["T0"] + STEP[s["kind"]] * m
            lines.append(f"{float(secs(t) * 1000):.6f}")
    lines.append(f"{float(secs(c.total_ticks) * 1000):.6f}")
    p = BUILD / f"{c.name}.tc.txt"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


# ---------------------------------------------------------------- audio
AC3_DELAY = 256  # samples: ffmpeg's AC-3 encoder priming, measured (verify.py's beep onsets)


def make_audio(name: str, beeps: list[Fr], total: Fr) -> Path:
    d = f"({AC3_DELAY}/{SR})"
    gate = "+".join([f"between(t+{d},{float(b)},{float(b) + BEEP_S})" for b in beeps])
    e = f"0.5*sin(2*PI*1000*(t+{d}))*gt({gate},0)+0.002*(2*random(0)-1)"
    ac3 = BUILD / f"{name}.ac3"
    run([*FF, "-f", "lavfi", "-i",
         f"aevalsrc=exprs='{e}|{e}':s={SR}:c=stereo:d={float(total)}",
         "-c:a", "ac3", "-b:a", "192k", str(ac3)])
    return ac3


# ---------------------------------------------------------------- VobSub
SUB_W, SUB_H, SUB_Y = 640, 52, 400        # bitmap on the 720x480 DVD canvas
SUB_PALETTE = ["000000", "ffffff", "000000", "808080"] + ["000000"] * 12


def render_cue(text: str) -> np.ndarray:
    raw = run([*FF, "-f", "lavfi", "-i", f"color=c=0x00ff00:size={SUB_W}x{SUB_H}",
               "-vf", drawtext(esc(text), x="(w-tw)/2", y="(h-th)/2", size=34, border=3),
               "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
              stdout=subprocess.PIPE).stdout
    rgb = np.frombuffer(raw, np.uint8).reshape(SUB_H, SUB_W, 3).astype(np.int32)
    refs = np.array([[0, 255, 0], [255, 255, 255], [0, 0, 0], [128, 128, 128]])
    dist = ((rgb[:, :, None, :] - refs[None, None]) ** 2).sum(-1)
    return dist.argmin(-1).astype(np.uint8)     # 0 bg, 1 fill, 2 outline, 3 edge


def rle_line(row: np.ndarray) -> list[int]:
    nib: list[int] = []
    i, n = 0, len(row)
    while i < n:
        c = int(row[i])
        j = i
        while j < n and row[j] == c and j - i < 255:
            j += 1
        run_ = j - i
        if run_ < 4:
            nib += [(run_ << 2 | c)]
        elif run_ < 16:
            nib += [run_ >> 2, (run_ & 3) << 2 | c]
        elif run_ < 64:
            v = run_ << 2 | c                                  # 12 bits: 0000 nnnnnn cc
            nib += [0, (v >> 4) & 0xF, v & 0xF]
        else:
            v = run_ << 2 | c                                  # 16 bits: 000000 nnnnnnnn cc
            nib += [0, (v >> 8) & 0xF, (v >> 4) & 0xF, v & 0xF]
        i = j
    if len(nib) % 2:
        nib.append(0)
    return nib


def rle_field(bmp: np.ndarray, start: int) -> bytes:
    nib: list[int] = []
    for y in range(start, bmp.shape[0], 2):
        nib += rle_line(bmp[y])
    return bytes((nib[k] << 4) | nib[k + 1] for k in range(0, len(nib), 2))


def spu(bmp: np.ndarray, x: int, y: int, dur_units: int) -> bytes:
    h, w = bmp.shape
    top, bot = rle_field(bmp, 0), rle_field(bmp, 1)
    top_off = 4
    bot_off = top_off + len(top)
    c1 = bot_off + len(bot)
    x2, y2 = x + w - 1, y + h - 1
    dcsq1_len = 4 + 3 + 3 + 7 + 5 + 1 + 1
    c2 = c1 + dcsq1_len
    d1 = (struct.pack(">HH", 0, c2) + bytes([0x03, 0x32, 0x10, 0x04, 0xFF, 0xF0, 0x05,
                                              x >> 4, (x & 0xF) << 4 | x2 >> 8, x2 & 0xFF,
                                              y >> 4, (y & 0xF) << 4 | y2 >> 8, y2 & 0xFF,
                                              0x06]) +
          struct.pack(">HH", top_off, bot_off) + bytes([0x01, 0xFF]))
    assert len(d1) == dcsq1_len
    d2 = struct.pack(">HH", dur_units, c2) + bytes([0x02, 0xFF])
    body = top + bot + d1 + d2
    return struct.pack(">HH", 4 + len(body), c1) + body


def pack_header(scr: int) -> bytes:
    bits = (0b01 << 46) | ((scr >> 30) & 7) << 43 | 1 << 42 | ((scr >> 15) & 0x7FFF) << 27 \
        | 1 << 26 | (scr & 0x7FFF) << 11 | 1 << 10 | 0 << 1 | 1
    mux = (25200 << 2) | 3
    return b"\x00\x00\x01\xba" + bits.to_bytes(6, "big") + mux.to_bytes(3, "big") + b"\xf8"


def pts_bytes(pts: int) -> bytes:
    return bytes([0x21 | ((pts >> 29) & 0x0E), (pts >> 22) & 0xFF, ((pts >> 14) & 0xFE) | 1,
                  (pts >> 7) & 0xFF, ((pts << 1) & 0xFE) | 1])


def ps_packets(data: bytes, pts: int) -> bytes:
    out = b""
    first = True
    while data:
        hdr = b"\x81\x80\x05" + pts_bytes(pts) if first else b"\x81\x00\x00"
        room = 2048 - 14 - 6 - len(hdr) - 1
        chunk = data[:room]
        if 0 < room - len(chunk) < 6:
            chunk = data[:room - 6]
        data = data[len(chunk):]
        pes = hdr + b"\x20" + chunk
        pkt = pack_header(pts) + b"\x00\x00\x01\xbd" + struct.pack(">H", len(pes)) + pes
        pad = 2048 - len(pkt)
        if pad:
            pkt += b"\x00\x00\x01\xbe" + struct.pack(">H", pad - 6) + b"\xff" * (pad - 6)
        assert len(pkt) == 2048
        out += pkt
        first = False
    return out


def make_vobsub(c: Clip) -> Path:
    base = BUILD / f"{c.name}.vobsub"
    sub = b""
    idx = ["# VobSub index file, v7 (do not modify this line!)", "size: 720x480", "org: 0, 0",
           "scale: 100%, 100%", "alpha: 100%", "smooth: OFF", "fadein/out: 0, 0",
           "align: OFF at LEFT TOP", "time offset: 0", "forced subs: OFF",
           "palette: " + ", ".join(SUB_PALETTE),
           "custom colors: OFF, tridx: 0000, colors: 000000, 000000, 000000, 000000",
           "langidx: 0", "", "id: en, index: 0"]
    for a, z, text in cues(c):
        bmp = render_cue(text)
        dur_units = round((z - a) * 90000 / 1024)
        pts = round(a * 90000)
        ms = round(a * 1000)
        idx.append(f"timestamp: {ms // 3600000:02d}:{ms // 60000 % 60:02d}:"
                   f"{ms // 1000 % 60:02d}:{ms % 1000:03d}, filepos: {len(sub):09x}")
        sub += ps_packets(spu(bmp, (720 - SUB_W) // 2, SUB_Y, dur_units), pts)
    base.with_suffix(".sub").write_bytes(sub)
    base.with_suffix(".idx").write_text("\n".join(idx) + "\n", encoding="utf-8")
    return base.with_suffix(".idx")


def make_srt(c: Clip) -> Path:
    def ts(t: Fr) -> str:
        ms = round(t * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    blocks = [f"{i}\n{ts(a)} --> {ts(z)}\n{text}\n" for i, (a, z, text) in enumerate(cues(c), 1)]
    p = BUILD / f"{c.name}.srt"
    p.write_text("\n".join(blocks), encoding="utf-8")
    return p


# ---------------------------------------------------------------- mux
COLOUR_MKV = {"smpte170m": "6", "bt709": "1"}


def mux(name: str, hevc: Path, audio: Path, *, mkv_colour: str | None, timestamps: Path | None,
        dd: str | None, subs: tuple[str, Path] | None, vname: str) -> Path:
    """mkv_colour None = colour only in the HEVC VUI, as dvdup v1 muxes (mkvmerge does not copy
    the VUI into Matroska colour elements)."""
    out = OUT / f"{name}.mkv"
    a = ["mkvmerge", "-q", "-o", str(out), "--title", name,
         "--language", "0:und", "--track-name", f"0:{vname}"]
    if mkv_colour:
        cc = COLOUR_MKV[mkv_colour]
        a += ["--colour-matrix-coefficients", f"0:{cc}", "--colour-primaries", f"0:{cc}",
              "--colour-transfer-characteristics", f"0:{cc}", "--colour-range", "0:1"]
    if timestamps:
        a += ["--timestamps", f"0:{timestamps}"]
    if dd:
        a += ["--default-duration", f"0:{dd}p"]
    a += [str(hevc), "--language", "0:en", "--track-name", "0:AC-3 stereo, beeps at switches",
          str(audio)]
    if subs:
        kind, path = subs
        a += ["--language", "0:en", "--default-track-flag", "0:no", "--forced-display-flag", "0:no",
              "--track-name", f"0:{kind} switch cues"]
        if kind == "SRT":
            a += ["--sub-charset", "0:UTF-8"]
        a.append(str(path))
    run(a, env={**os.environ, "LANG": "C.UTF-8"})
    if dd and timestamps:
        # mkvmerge 97 ignores --default-duration next to --timestamps: it derives DefaultDuration
        # from the timestamps (here the commoner 23.976 step). Set the header field afterwards;
        # the block timestamps are untouched.
        num, den = (int(x) for x in dd.split("/"))
        run(["mkvpropedit", "-q", str(out), "--edit", "track:v1", "--set",
             f"default-duration={round(1e9 * den / num)}"], env={**os.environ, "LANG": "C.UTF-8"})
    return out


def make_pan_clip(c: Clip, strip: Path) -> dict:
    layout(c)
    hevc = make_video(c, strip)
    total = secs(c.total_ticks)
    beeps = [Fr(0)] + ([secs(b) for b in c.boundaries] if c.beeps_at_boundaries else [])
    audio = make_audio(c.name, beeps, total)
    subs = None
    if c.subs == "vobsub":
        subs = ("VobSub", make_vobsub(c))
    elif c.subs == "srt":
        subs = ("SRT", make_srt(c))
    if c.mode == "vfr":
        ts, dd = write_timestamps(c), ("60000/1001" if c.dd60 else None)
        vname = "HEVC VFR 23.976/59.94"
    else:
        ts, dd = None, nominal(c)
        vname = f"HEVC CFR {'23.976' if c.mode == 'cfr24' else '59.94'}"
    mux(c.name, hevc, audio, mkv_colour=None, timestamps=ts, dd=dd, subs=subs, vname=vname)
    hevc.unlink()
    return dict(name=c.name, mode=c.mode, dd60=c.dd60, slots=c.slots, total_ticks=c.total_ticks,
                boundaries_s=[float(secs(b)) for b in c.boundaries], beeps_s=[float(b) for b in beeps],
                segs=c.segs, cues=[(float(a), float(z), t) for a, z, t in cues(c)]
                if c.subs else [])


# ---------------------------------------------------------------- colour
CHECKER = [  # ColorChecker-like patches, commonly published approximate sRGB values
    (115, 82, 68), (194, 150, 130), (98, 122, 157), (87, 108, 67), (133, 128, 177),
    (103, 189, 170), (214, 126, 44), (80, 91, 166), (193, 90, 99), (94, 60, 108),
    (157, 188, 64), (224, 163, 46), (56, 61, 150), (70, 148, 73), (175, 54, 60),
    (231, 199, 31), (187, 86, 149), (8, 133, 161), (243, 243, 242), (200, 200, 200),
    (160, 160, 160), (122, 122, 121), (85, 85, 85), (52, 52, 52)]
NAMES = ["dark skin", "light skin", "blue sky", "foliage", "blue flower", "bluish green",
         "orange", "purplish blue", "moderate red", "purple", "yellow green", "orange yellow",
         "blue", "green", "red", "yellow", "magenta", "cyan", "white", "neutral 8",
         "neutral 6.5", "neutral 5", "neutral 3.5", "black"]


def colour_stills(tag: str, desc: str) -> tuple[Path, Path]:
    def header(what: str) -> list[str]:
        return [drawtext(esc(f"colour-{tag}.mkv"), x="(w-tw)/2", y="14", size=56, border=4),
                drawtext(esc(desc), x="(w-tw)/2", y="82", size=40, border=3),
                drawtext(esc(what), x="(w-tw)/2", y="134", size=30, border=3)]
    bars = BUILD / f"bars-{tag}.png"
    g = ["smptehdbars=size=1920x1080:rate=1", "zscale=matrixin=709:rangein=limited:range=full",
         "format=rgb24", *header("SMPTE HD colour bars")]
    (BUILD / f"bars-{tag}.fg").write_text(",".join(g) + "[v]\n", encoding="utf-8")
    run([*FF, "-/filter_complex", str(BUILD / f"bars-{tag}.fg"), "-map", "[v]", "-frames:v", "1",
         str(bars)])
    pat = BUILD / f"patches-{tag}.png"
    g = ["color=c=0x666666:size=1920x1080:rate=1", "format=rgb24",
         *header("ColorChecker-style patches (approximate sRGB values); large: the two skin tones")]
    pw, ph, gx, gy, x0, y0 = 290, 170, 22, 14, 47, 184
    for i, (r, gg, b) in enumerate(CHECKER):
        cx, cy = x0 + (i % 6) * (pw + gx), y0 + (i // 6) * (ph + gy)
        g.append(f"drawbox=x={cx}:y={cy}:w={pw}:h={ph}:color=0x{r:02x}{gg:02x}{b:02x}:t=fill")
        g.append(drawtext(esc(NAMES[i]), x=str(cx + 10), y=str(cy + ph - 34), size=26,
                          border=2))
    # a large skin-tone pair under the grid
    yb = y0 + 4 * (ph + gy)
    g.append(f"drawbox=x={x0}:y={yb}:w=900:h={1080 - yb - 20}:color=0x735244:t=fill")
    g.append(f"drawbox=x={x0 + 926}:y={yb}:w=900:h={1080 - yb - 20}:color=0xc29682:t=fill")
    (BUILD / f"patches-{tag}.fg").write_text(",".join(g) + "[v]\n", encoding="utf-8")
    run([*FF, "-/filter_complex", str(BUILD / f"patches-{tag}.fg"), "-map", "[v]",
         "-frames:v", "1", str(pat)])
    return bars, pat


TO_601 = ("zscale=primariesin=170m:transferin=601:primaries=170m:transfer=601:"
          "matrix=170m:range=limited")
COLOUR_CLIPS = {
    # tag: (overlay label, x265/VUI colour, Matroska colour elements, conversion)
    "601": ("BT.601 (smpte170m), tagged in the HEVC stream and the MKV", "smpte170m",
            "smpte170m", f"{TO_601},format=yuv420p10le"),
    "709": ("converted to BT.709, tagged bt709 in the HEVC stream and the MKV", "bt709",
            "bt709", f"{TO_601},format=yuv444p16le,zscale=matrixin=170m:primariesin=170m:"
            "transferin=601:rangein=limited:matrix=709:primaries=709:transfer=709:"
            "range=limited,format=yuv420p10le"),
    "601-vui": ("BT.601 (smpte170m), tagged in the HEVC stream only, as dvdup v1 writes",
                "smpte170m", None, f"{TO_601},format=yuv420p10le"),
}


def make_colour_clip(tag: str) -> dict:
    name = f"colour-{tag}"
    label, colour, mkv_colour, conv = COLOUR_CLIPS[tag]
    bars, pat = colour_stills(tag, label)
    frames, block = 720, 120                       # 30.03 s at 23.976, 5.005 s per still
    fps = "24000/1001"
    fg = BUILD / f"{name}.fg"
    fg.write_text(f"[0:v][1:v]overlay=format=gbrp:enable='mod(floor(n/{block}),2)',{conv}[v]\n",
                  encoding="utf-8")
    hevc = BUILD / f"{name}.hevc"
    encode([*FF, "-loop", "1", "-framerate", fps, "-i", str(bars), "-loop", "1", "-framerate",
            fps, "-i", str(pat), "-/filter_complex", str(fg), "-map", "[v]", "-frames:v",
            str(frames)], x265_args(hevc, fps, novui=False, colour=colour))
    audio = make_audio(name, [Fr(0)], Fr(frames * 1001, 24000))
    mux(name, hevc, audio, mkv_colour=mkv_colour, timestamps=None, dd=fps, subs=None,
        vname=f"HEVC CFR 23.976 {'BT.709' if colour == 'bt709' else 'BT.601'}")
    hevc.unlink()
    return dict(name=name, mode="cfr24", slots=frames, colour=colour, mkv_colour=mkv_colour)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    strip = make_strip()
    made = []
    for c in CLIPS:
        if not ONLY or c.name in ONLY:
            print(f"== {c.name}", flush=True)
            made.append(make_pan_clip(c, strip))
    for tag in COLOUR_CLIPS:
        if not ONLY or f"colour-{tag}" in ONLY:
            print(f"== colour-{tag}", flush=True)
            made.append(make_colour_clip(tag))
    log = BUILD / "made.json"            # merged, so a run of some clips keeps the others
    old = json.loads(log.read_text(encoding="utf-8")) if log.exists() else []
    names = {m["name"] for m in made}
    order = [c.name for c in CLIPS] + [f"colour-{t}" for t in COLOUR_CLIPS]
    merged = sorted([m for m in old if m["name"] not in names] + made,
                    key=lambda m: order.index(m["name"]))
    log.write_text(json.dumps(merged, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
GEN_PY

cat >"$build/verify.py" <<'VERIFY_PY'
"""Verify the playback-test clips against made.json (runs inside dvdup:dev).

argv: <out_dir> <build_dir>. Writes <build_dir>/verify.json and prints a summary; exits 1 on a
failed check.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from fractions import Fraction as Fr
from pathlib import Path

import numpy as np

OUT, BUILD = Path(sys.argv[1]), Path(sys.argv[2])
TICK = Fr(1001, 120000)
STEP = {"F": 5, "V": 2}
ENV = {**os.environ, "LANG": "C.UTF-8"}
failed: list[str] = []


def sh(args: list[str]) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True, env=ENV).stdout


def check(ok: bool, what: str) -> None:
    if not ok:
        failed.append(what)


def expected_times(m: dict) -> list[Fr]:
    """Each output frame's exact presentation time, in seconds."""
    t: list[Fr] = []
    for s in m["segs"]:
        if m["mode"] == "vfr":
            t += [(s["T0"] + STEP[s["kind"]] * i) * TICK for i in range(s["frames"])]
        else:  # constant rate: one output slot per frame
            step = 5 if m["mode"] == "cfr24" else 2
            t += [(s["S"] + i) * step * TICK for i in range(s["n"])]
    return t


def probe_frames(path: Path) -> list[float]:
    out = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
              "frame=pts_time", "-of", "csv=p=0", str(path)])
    return [float(x.strip(",")) for x in out.split() if x.strip(",")]


def beep_onsets(path: Path, beeps: list[float]) -> list[float]:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1",
                          "-f", "f32le", "-"], check=True, capture_output=True).stdout
    x = np.abs(np.frombuffer(raw, np.float32))
    res = []
    for b in beeps:
        lo = max(0, int((b - 0.1) * 48000))
        seg = x[lo:int((b + 0.2) * 48000)]
        hit = np.flatnonzero(seg > 0.1)
        res.append(round(float((lo + hit[0]) / 48000 - b) * 1000, 3) if hit.size else None)
    return res


def runs(md5s: list[str]) -> list[int]:
    out: list[int] = []
    for i, h in enumerate(md5s):
        if i and h == md5s[i - 1]:
            out[-1] += 1
        else:
            out.append(1)
    return out


def pulldown_runs(name: str) -> dict:
    """cfr60-test's rendered picture (before x265): run lengths of identical frames over the
    first 40 slots of film range 1 and video range 2."""
    def md5s(start: int) -> list[str]:
        fg = BUILD / f"{name}.select.fg"
        graph = (BUILD / f"{name}.fg").read_text(encoding="utf-8").rstrip()
        fg.write_text(graph.removesuffix("[v]") + f",select='gte(n,{start})'[v]\n",
                      encoding="utf-8")
        out = sh(["ffmpeg", "-v", "error", "-loop", "1", "-framerate", "60000/1001", "-i",
                  str(BUILD / "strip.png"), "-/filter_complex", str(fg),
                  "-map", "[v]", "-frames:v", "40", "-f", "framemd5", "-"])
        fg.unlink()
        return [ln.split(",")[-1].strip() for ln in out.splitlines() if not ln.startswith("#")]
    return {"film": runs(md5s(0)), "video": runs(md5s(1800))[:16]}


def vui_colour(path: Path) -> dict:
    """Colour as the HEVC bitstream (VUI) carries it: the track copied out to raw Annex B, so
    the Matroska colour elements cannot leak in."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-c", "copy",
                          "-frames:v", "5", "-f", "hevc", "-"], check=True,
                         capture_output=True).stdout
    out = subprocess.run(["ffprobe", "-v", "error", "-f", "hevc", "-show_entries",
                          "stream=color_primaries,color_transfer,color_space,color_range",
                          "-of", "json", "-"], input=raw, check=True, capture_output=True).stdout
    return json.loads(out)["streams"][0]


def mkv_colour(path: Path) -> dict:
    keys = {"Color matrix coefficients", "Color range", "Color transfer",
            "Color primaries"}
    d = {}
    for line in sh(["mkvinfo", str(path)]).splitlines():
        s = line.strip("|+ ").strip()
        k, _, v = s.partition(":")
        if k in keys:
            d[k] = v.strip()
    return d


def main() -> None:
    made = json.loads((BUILD / "made.json").read_text(encoding="utf-8"))
    report = []
    for m in made:
        path = OUT / f"{m['name']}.mkv"
        r: dict = {"file": path.name, "size_mb": round(path.stat().st_size / 1e6, 1)}
        st = json.loads(sh(["ffprobe", "-v", "error", "-show_entries",
                            "stream=index,codec_name,profile,width,height,pix_fmt,color_range,"
                            "color_space,color_transfer,color_primaries:format=duration",
                            "-of", "json", str(path)]))
        v = st["streams"][0]
        r["video"] = {k: v.get(k) for k in ("codec_name", "profile", "width", "height", "pix_fmt")}
        r["vui_colour"] = vui_colour(path)
        r["mkv_colour"] = mkv_colour(path)
        want_mkv = {"smpte170m": "6", "bt709": "1", None: None}[m.get("mkv_colour")]
        check(r["mkv_colour"] == ({} if want_mkv is None else {
            "Color matrix coefficients": want_mkv, "Color range": "1",
            "Color transfer": want_mkv, "Color primaries": want_mkv}),
            f"{path.name}: MKV colour {r['mkv_colour']}")
        r["container_duration_s"] = float(st["format"]["duration"])
        j = json.loads(sh(["mkvmerge", "-J", str(path)]))
        r["tracks"] = [{"id": t["id"], "type": t["type"], "codec": t["codec"],
                        "default": t["properties"].get("default_track"),
                        "forced": t["properties"].get("forced_track"),
                        "lang": t["properties"].get("language"),
                        "default_duration_ns": t["properties"].get("default_duration")}
                       for t in j["tracks"]]
        check(r["video"]["codec_name"] == "hevc" and r["video"]["profile"] == "Main 10"
              and (r["video"]["width"], r["video"]["height"]) == (1920, 1080),
              f"{path.name}: not HEVC Main 10 1920x1080")
        want = m.get("colour", "smpte170m")
        check(r["vui_colour"] == {"color_range": "tv", "color_space": want,
                                  "color_transfer": want, "color_primaries": want},
              f"{path.name}: VUI colour {r['vui_colour']}")
        subs = [t for t in r["tracks"] if t["type"] == "subtitles"]
        check(all(t["default"] is False for t in subs), f"{path.name}: a subtitle is default")
        dd = r["tracks"][0]["default_duration_ns"]
        want_dd = {"cfr24": 41708333, "cfr60": 16683333}.get(m["mode"])
        if m.get("dd60"):
            want_dd = 16683333
        if want_dd:
            check(dd == want_dd, f"{path.name}: default duration {dd}, want {want_dd}")
        if m["mode"] == "cfr60" and len(m.get("segs", [])) > 1:
            r["pulldown_runs"] = pulldown_runs(m["name"])
            check(r["pulldown_runs"]["film"] == [2, 3] * 8 and
                  r["pulldown_runs"]["video"] == [1] * 16,
                  f"{path.name}: 3:2 runs {r['pulldown_runs']}")
        if "segs" in m:
            pts = probe_frames(path)
            exp = expected_times(m)
            r["frames"] = len(pts)
            check(len(pts) == len(exp), f"{path.name}: {len(pts)} frames, want {len(exp)}")
            n = min(len(pts), len(exp))
            err = [abs(pts[i] - float(exp[i])) * 1000 for i in range(n)]
            r["max_pts_error_ms"] = round(max(err), 3)
            check(max(err) <= 0.5 + 1e-6, f"{path.name}: pts error {max(err):.3f} ms")
            ranges = []
            pos = 0
            for s in m["segs"]:
                cnt = s["frames"] if m["mode"] == "vfr" else s["n"]
                p = pts[pos:pos + cnt]
                steps = sorted({round((b - a) * 1000) for a, b in zip(p, p[1:])})
                mean = (p[-1] - p[0]) / (len(p) - 1) * 1000
                start_exp = float(s["T0"] * TICK)
                ranges.append({"rate": {"F": "23.976", "V": "59.94"}[s["kind"]] +
                               (" (3:2)" if s["k"] == "F32" else ""),
                               "frames": cnt, "start_s": round(p[0], 3),
                               "start_err_ms": round((p[0] - start_exp) * 1000, 3),
                               "steps_ms": steps, "mean_step_ms": round(mean, 4)})
                want_step = (1001 / 24 if (m["mode"] == "vfr" and s["kind"] == "F")
                             or m["mode"] == "cfr24" else 1001 / 60)
                check(abs(mean - want_step) < 0.01, f"{path.name}: mean step {mean}")
                check(abs(p[0] - start_exp) * 1000 <= 1.0, f"{path.name}: boundary off")
                pos += cnt
            r["ranges"] = ranges
            end = float(m["total_ticks"] * TICK)
            last_dur = (5 if m["mode"] == "cfr24" or (m["mode"] == "vfr" and
                                                       m["segs"][-1]["kind"] == "F") else 2)
            r["video_end_s"] = round(pts[-1] + float(last_dur * TICK), 4)
            check(abs(r["video_end_s"] - end) < 0.001, f"{path.name}: video end {r['video_end_s']}")
            # The beep at 0 s can only start after the AC-3 encoder's 256 priming samples
            # (5.33 ms); the boundary beeps are compensated for it.
            r["beep_onset_err_ms"] = beep_onsets(path, m["beeps_s"])
            e = r["beep_onset_err_ms"]
            check(None not in e and 0 <= e[0] <= 6 and all(abs(x) <= 1.0 for x in e[1:]),
                  f"{path.name}: beep onsets {e}")
            if subs:
                out = sh(["ffprobe", "-v", "error", "-select_streams", "s:0", "-show_entries",
                          "packet=pts_time,duration_time", "-of", "csv=p=0", str(path)])
                r["sub_cues"] = [ln.strip(",") for ln in out.split()]
                check(len(r["sub_cues"]) == len(m["cues"]), f"{path.name}: sub cue count")
        else:
            pts = probe_frames(path)
            r["frames"] = len(pts)
            steps = sorted({round((b - a) * 1000) for a, b in zip(pts, pts[1:])})
            r["steps_ms"] = steps
            err = max(abs(p - i * 1001 / 24000) for i, p in enumerate(pts)) * 1000
            r["max_pts_error_ms"] = round(err, 3)
            check(err <= 0.5 + 1e-6 and len(pts) == m["slots"], f"{path.name}: CFR timing")
        report.append(r)
    (BUILD / "verify.json").write_text(json.dumps(report, indent=1, ensure_ascii=False),
                                       encoding="utf-8")
    for r in report:
        print(json.dumps(r, ensure_ascii=False))
    if failed:
        print("FAILED:\n  " + "\n  ".join(failed))
        sys.exit(1)
    print("all checks passed")


if __name__ == "__main__":
    main()
VERIFY_PY

cat >"$out/README.txt" <<'README_TXT'
DVDUpscalingSuite playback test (plan v2, Pre-unit P)
=====================================================

These clips test whether Plex -> the Plex app on the LG OLED C2 plays a file whose frame rate
switches between 23.976 and 59.94 inside one file (VFR), and whether BT.601 colour tags are
honoured. Copy this whole folder into a Plex library and play the clips on the TV.

All clips are 1920x1080 HEVC Main 10 with stereo AC-3 audio and no real content: a striped
pattern pans to the left at the same speed (about 360 pixels per second) in every range of
every clip, so the rates can be compared directly.

On screen: top left, the clip name and the current range's rate (yellow = 23.976, cyan =
59.94) with its range number; top right, a frame counter (unique pictures) and the time.
Audio: a 1-kHz beep at 0:00 and exactly at each switch; quiet hiss in between.


THE CLIPS
---------
Ranges are whole NTSC frames, so "30 s" is 30.03 s and "15 s" is 15.015 s; each file is
2:00.12 long.

vfr-test.mkv            The main VFR test. 23.976 (30 s), 59.94 (15 s), 23.976 (30 s),
                        59.94 (15 s), 23.976 (30 s). Switches at 0:30.03, 0:45.05, 1:15.08
                        and 1:30.09. Has a VobSub (DVD picture) subtitle track, off by default.
vfr-test-videofirst.mkv The same idea, but starting with 59.94: 59.94 (15 s), 23.976 (30 s),
                        59.94 (15 s), 23.976 (30 s), 59.94 (30 s). Switches at 0:15.02,
                        0:45.05, 1:00.06, 1:30.09. Tests whether the player locks to the first
                        rate it sees.
vfr-test-novui.mkv      vfr-test without the frame-rate field inside the HEVC stream.
vfr-test-dd60.mkv       vfr-test with the file's "default frame duration" set to 59.94.
                        (Two ways of hinting the rate; see which one the TV follows.)
vfr-test-burnin.mkv     vfr-test with the subtitle cues burned into the picture. No subtitle
                        track.
vfr-test-srt.mkv        vfr-test with the same cues as a text (SRT) subtitle track, off by
                        default.
cfr60-test.mkv          The same ranges as one constant 59.94 stream: the 23.976 ranges are
                        shown with 3:2 repeats, as a 60 Hz TV shows 24p. The alternative to
                        VFR. Has the same VobSub track as vfr-test, off by default.
ctrl-23976.mkv          Control: the pan at a constant 23.976 for 2 minutes.
ctrl-5994.mkv           Control: the pan at a constant 59.94 for 2 minutes.
colour-601.mkv          30 s: SMPTE colour bars and colour patches (with two large skin
                        tones), alternating every 5 s. Tagged BT.601, the DVD standard.
colour-709.mkv          The same pictures converted to BT.709 and tagged so (the HD standard).
colour-601-vui.mkv      Same as colour-601, but tagged only inside the video stream, exactly as
                        dvdup v1 writes its files (colour-601 also has the MKV container tags).


SET-UP
------
Plex app on the TV: version 5.74.0 or later. Direct Play on, Direct Stream on, the DTS
  option unticked.
Plex account subtitles: "Manually selected", so no track turns itself on.
Plex server, runs (a) and (b): turn on the option that disables video stream transcoding
  (Settings > Transcoder, advanced). A file that cannot Direct Play then fails visibly
  instead of being silently re-timed. Turn it off again for run (c).
TV picture: Real Cinema On, TruMotion Off, OLED Motion Off. Write down any change.
Watch the server dashboard (Plex Web > Dashboard, "Now Playing") during each run and note
  what it says for video and for audio: Direct Play, Direct Stream or Transcode.


THE RUNS
--------
(a) Direct Play, subtitles off: every clip.
(b) Direct Play attempt with the VobSub track turned on: vfr-test and cfr60-test.
(c) Forced transcode, subtitles off: vfr-test and cfr60-test. Set the app's playback quality
    to a low bitrate (for example 720p 4 Mbps) so the server has to transcode.
Also: vfr-test-srt with its SRT track turned on, and vfr-test-burnin (nothing to turn on).
    The question for both: does Plex still Direct Play?
Colour: play colour-601, colour-709 and colour-601-vui one after another and compare them
    at the same picture (bars, then patches).


WHAT TO LOOK FOR
----------------
1. Pan smoothness in each range, against the controls. The 23.976 ranges should look like
   ctrl-23976, the 59.94 ranges like ctrl-5994. A 59.94 range that looks as steppy as
   23.976, or a regular hitch every second or so, means frames are being dropped or
   repeated. Compare cfr60-test with vfr-test: same, better or worse?
2. Each switch (you hear the beep): black screen, freeze, stutter, picture jump, audio
   drop-out, or the TV showing a mode change.
3. Beep sync: the rate label changes colour at the switch; the beep should come at the same
   moment, not before or after. Also check the beep at 0:00 and that sync holds to the end.
4. Subtitles (runs b, srt, burnin): each cue reads "switch N: <rate> -> <rate>". It should
   appear 2 s before its switch and leave 2 s after it (use the time shown on screen).
5. Colour: the three colour clips should look the same. If colour-601 (or colour-601-vui)
   shows a shift against colour-709, mainly in the skin tones, reds and greens, the BT.601
   tag is being ignored. Note which of the two 601 clips shifts.


RESULTS
-------
Fill in one line per clip and run. Switch columns: ok / black / freeze / stutter / jump.
Pan: same as control / worse (how). Sync: ok / early / late.

clip                 run  dashboard (video/audio)  sw1   sw2   sw3   sw4   pan 23.976  pan 59.94  sync  subs on time
-------------------  ---  -----------------------  ----  ----  ----  ----  ----------  ---------  ----  ------------
vfr-test             a
vfr-test             b
vfr-test             c
vfr-test-videofirst  a
vfr-test-novui       a
vfr-test-dd60        a
vfr-test-burnin      a
vfr-test-srt         srt
cfr60-test           a
cfr60-test           b
cfr60-test           c
ctrl-23976           a                                 -     -     -     -                 -
ctrl-5994            a                                 -     -     -     -     -

colour clip          dashboard (video)   looks like colour-709? (yes / shift: where)
-------------------  ------------------  ------------------------------------------
colour-601
colour-709           (reference)
colour-601-vui

TV settings used (if not Real Cinema On, TruMotion Off, OLED Motion Off):
Plex app version:                Plex Media Server version:
Notes:
README_TXT

in_image -I /b/gen.py /o /b "$preset" "$crf"
in_image -I /b/verify.py /o /b
echo "clips and README.txt in $out; checks in $build/verify.json"
