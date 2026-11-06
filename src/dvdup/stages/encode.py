"""Stage 6: `vspipe -c y4m script.vpy -` -> relay (sha256 of the y4m stream: the tier-2
restoration hash) -> `x265 --y4m --input -` -> video.hevc -> `mkvmerge --default-duration` ->
video.mkv, then manifest.json.

Thread settings (`threads`, `pools`, `frame_threads`) and the preset may be overridden for one run;
they never touch recipe.json, they are recorded in the manifest, and none of them is part of the
tier-2 hash. `pools: null` means the CPU affinity count, never "omit --pools" (M0 2026-11-04).
"""

from __future__ import annotations

import os
import re
import shlex
from datetime import UTC, datetime
from pathlib import Path

from dvdup import __version__, stamps
from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.models import Manifest, Recipe, dump_model, load_recipe
from dvdup.stages.filter import recipe_sha256

TOOLS = ("vspipe", "vs-python", "x265", "mkvmerge")


def affinity() -> int:
    return len(os.sched_getaffinity(0))


def x265_argv(recipe: Recipe, hevc: Path, *, preset: str | None, pools: int | None,
              frame_threads: int | None) -> list[str]:
    e = recipe.encode
    argv = ["--y4m", "--input", "-", "--output", str(hevc), "--crf", f"{e.crf:g}",
            "--preset", preset or e.preset]
    argv += ["--profile", "main10", "--output-depth", "10"] if e.depth == 10 else [
        "--profile", "main", "--output-depth", "8"]
    argv += ["--colorprim", "smpte170m", "--transfer", "smpte170m", "--colormatrix", "smpte170m",
             "--range", "limited", "--chromaloc", "0", "--sar", "1:1",
             "--fps", recipe.plan.output_fps, "--pools", str(pools or e.pools or affinity())]
    ft = frame_threads or e.frame_threads
    if ft:
        argv += ["--frame-threads", str(ft)]
    return argv + list(e.extra_args)


def mkvmerge_argv(video: Path, hevc: Path, fps: str) -> list[str]:
    return ["-o", str(video), "--default-duration", f"0:{fps}p", str(hevc)]


def vspipe_argv(script: Path, threads: int | None) -> list[str]:
    return ["-c", "y4m", *(["-a", f"dvdup_threads={threads}"] if threads else []), str(script),
            "-"]


def encode_title(ctx: Context, disc_id: str, n: int, *, preset: str | None = None,
                 threads: int | None = None, pools: int | None = None,
                 frame_threads: int | None = None, dry_run: bool = False) -> Manifest | None:
    disc = ctx.disc(disc_id)
    title = disc.title(n)
    recipe = load_recipe(title.recipe)
    if recipe.encode.color != "keep_601":
        raise DvdupError(f"encode.color {recipe.encode.color!r} is reserved (D8); v1 only keeps "
                         "BT.601 (keep_601)")
    if recipe.plan.action == "manual":
        from dvdup.errors import NeedsHumanError

        raise NeedsHumanError(f"title {n}: plan.action is manual; nothing to encode")
    eff_threads = threads or recipe.encode.threads
    eff_pools = pools or recipe.encode.pools or affinity()
    eff_preset = preset or recipe.encode.preset
    vs_args = vspipe_argv(title.script, eff_threads)
    x_args = x265_argv(recipe, title.hevc, preset=preset, pools=pools,
                       frame_threads=frame_threads)
    m_args = mkvmerge_argv(title.video, title.hevc, recipe.plan.output_fps)
    if dry_run:
        print(shlex.join(["vspipe", *vs_args]) + " | " + shlex.join(["x265", *x_args]))
        print(shlex.join(["mkvmerge", *m_args]))
        return None
    if not title.script.exists():
        raise DvdupError(f"{title.script} does not exist; run `dvdup filter` first")
    digest = recipe_sha256(title.recipe)
    settings = {"x265.preset": eff_preset, "x265.pools": str(eff_pools),
                "x265.frame_threads": str(frame_threads or recipe.encode.frame_threads),
                "vs.threads": str(eff_threads)}
    stamp = title.stamps / "encode.json"
    inputs = [title.recipe, title.script]
    if stamps.should_skip(stamp, inputs, [title.video, title.manifest], force=ctx.force,
                          recipe_sha256=digest, tool_versions=settings):
        return Manifest.model_validate_json(title.manifest.read_text(encoding="utf-8"))
    log = ctx.stage_log(disc, "encode", title)
    info = ctx.runner.run("vspipe", ["--info", str(title.script)], log=log).text
    m = re.search(r"^Frames:\s*(\d+)", info, re.MULTILINE)
    if not m:
        raise DvdupError(f"vspipe --info gave no frame count:\n{info}")
    relay = ctx.runner.relay("vspipe", vs_args, "x265", x_args, log=log)
    ctx.runner.run("mkvmerge", m_args, log=log)
    manifest = Manifest(
        dvdup_version=__version__, recipe_sha256=digest, stream_sha256=relay.sha256,
        stream_bytes=relay.nbytes, frames=int(m.group(1)), output_fps=recipe.plan.output_fps,
        preset=eff_preset, pools=eff_pools,
        frame_threads=frame_threads or recipe.encode.frame_threads, threads=eff_threads,
        tool_versions={t: ctx.runner.version(t) for t in TOOLS},
        argv={"vspipe": ["vspipe", *vs_args], "x265": ["x265", *x_args],
              "mkvmerge": ["mkvmerge", *m_args]},
        encoded_at=datetime.now(UTC).isoformat(timespec="seconds"))
    title.manifest.write_text(dump_model(manifest), encoding="utf-8")
    stamps.record(stamp, inputs, recipe_sha256=digest, tool_versions=settings)
    return manifest
