"""`dvdup bench`: encode a seeded 60-s cut of a title at several presets and compare wall-clock,
size and SSIM (and VMAF when ffmpeg has libvmaf) against the slowest preset.

The cut comes from source.mkv (never `-f dvdvideo -ss`, which lands up to 7.8 s off), at a
seeded random offset between 10% and 90% of the title, so credits are avoided.
"""

from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass

from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.models import load_recipe
from dvdup.stages.encode import vspipe_argv, x265_argv
from dvdup.stages.filter import recipe_sha256, render_script

PRESET_ORDER = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow",
                "slower", "veryslow", "placebo")


def bench_offset(duration_s: float, seconds: float, seed: int) -> float:
    lo, hi = 0.1 * duration_s, 0.9 * duration_s - seconds
    if hi < lo:
        raise DvdupError(f"title too short ({duration_s:.0f} s) for a {seconds:.0f}-s cut "
                         "inside 10-90% of it")
    return round(random.Random(seed).uniform(lo, hi), 3)


@dataclass(frozen=True)
class BenchRow:
    preset: str
    wall_s: float
    size_bytes: int
    ssim: float | None
    vmaf: float | None


def format_table(rows: list[BenchRow], reference: str) -> str:
    head = f"{'preset':<10} {'wall_s':>8} {'size_MiB':>9} {'SSIM_vs_' + reference:>14} {'VMAF':>6}"
    out = [head]
    for r in rows:
        ssim = f"{r.ssim:.4f}" if r.ssim is not None else "-"
        vmaf = f"{r.vmaf:.2f}" if r.vmaf is not None else "-"
        out.append(f"{r.preset:<10} {r.wall_s:>8.1f} {r.size_bytes / 1048576:>9.1f} "
                   f"{ssim:>14} {vmaf:>6}")
    return "\n".join(out)


def bench_title(ctx: Context, disc_id: str, n: int, presets: list[str], seconds: float,
                seed: int) -> str:
    title = ctx.disc(disc_id).title(n)
    recipe = load_recipe(title.recipe)
    unknown = [p for p in presets if p not in PRESET_ORDER]
    if unknown or not presets:
        raise DvdupError(f"unknown x265 preset(s) {', '.join(map(repr, unknown))}; choose from "
                         f"{', '.join(PRESET_ORDER)}")
    offset = bench_offset(recipe.source.duration_s, seconds, seed)
    work = title.path / "bench"
    work.mkdir(parents=True, exist_ok=True)
    log = ctx.stage_log(ctx.disc(disc_id), "bench", title)
    clip = work / "clip.mkv"
    ctx.runner.run("ffmpeg", ["-nostdin", "-v", "error", "-y", "-ss", f"{offset:.3f}", "-i",
                              str(title.source), "-t", f"{seconds:g}", "-map", "0:v:0", "-c",
                              "copy", str(clip)], log=log)
    script = work / "script.vpy"
    script.write_text(render_script(recipe, clip, recipe_sha256(title.recipe)), encoding="utf-8")
    ordered = sorted(presets, key=PRESET_ORDER.index)
    reference = ordered[-1]
    outputs = {}
    walls = {}
    for p in ordered:
        hevc = work / f"{p}.hevc"
        start = time.monotonic()
        ctx.runner.relay("vspipe", vspipe_argv(script, recipe.encode.threads), "x265",
                         x265_argv(recipe, hevc, preset=p, pools=None, frame_threads=None),
                         log=log)
        walls[p] = time.monotonic() - start
        outputs[p] = hevc
    filters = ctx.runner.run("ffmpeg", ["-hide_banner", "-filters"], log=log).text
    rows = []
    for p in ordered:
        ssim = _metric(ctx, outputs[p], outputs[reference], "ssim", r"All:([\d.]+)", log)
        vmaf = (_metric(ctx, outputs[p], outputs[reference], "libvmaf",
                        r"VMAF score: ([\d.]+)", log) if " libvmaf " in filters else None)
        rows.append(BenchRow(p, walls[p], outputs[p].stat().st_size, ssim, vmaf))
    return (f"title {n}: {seconds:g} s from {offset:.1f} s (seed {seed})\n"
            + format_table(rows, reference))


def _metric(ctx: Context, a: object, b: object, flt: str, pattern: str,
            log: object) -> float | None:
    run = ctx.runner.run("ffmpeg", ["-nostdin", "-hide_banner", "-i", str(a), "-i", str(b),
                                    "-lavfi", flt, "-f", "null", "-"], check=False)
    m = re.search(pattern, run.stderr_text)
    if run.returncode != 0 or not m:
        raise DvdupError(f"ffmpeg {flt} comparison failed")
    return float(m.group(1))
