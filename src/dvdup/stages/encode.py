"""Stage 6: `vspipe -c y4m script.vpy -` -> relay (sha256 of the y4m stream: the tier-2
restoration hash) -> `x265 --y4m --input -` -> video.hevc -> `mkvmerge --default-duration` ->
video.mkv, then manifest.json.

Thread settings (`threads`, `pools`, `frame_threads`) and the preset may be overridden for one run;
they never touch recipe.json, they are recorded in the manifest, and none of them is part of the
tier-2 hash. `pools: null` means the CPU affinity count, never "omit --pools" (M0 2026-11-04).

The stage re-runs only when the video hash changes (D23): script.vpy without its provenance
header, plus the x265 settings and argv. x265 and mkvmerge write partial names, renamed on
success; a failure deletes video.hevc and video.mkv, so mux never finds a stale video.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from dvdup import __version__, stamps
from dvdup.context import Context
from dvdup.errors import DvdupError, NeedsHumanError
from dvdup.models import Manifest, Recipe, dump_model, load_recipe
from dvdup.paths import TitleDir
from dvdup.stages.filter import recipe_sha256, render_script, source_path

TOOLS = ("vspipe", "vs-python", "x265", "mkvmerge")


def affinity() -> int:
    """The CPUs this process may run on; the CPU count where sched_getaffinity is missing
    (macOS, Windows)."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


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


def script_body(text: str) -> str:
    """script.vpy without its provenance header (the leading `#` lines: dvdup version, recipe
    sha256, disc and title), so that a recipe edit that leaves the filter chain alone (a label, a
    track language, copy: false) does not change it."""
    lines = text.splitlines(keepends=True)
    head = 0
    while head < len(lines) and lines[head].startswith("#"):
        head += 1
    return "".join(lines[head:])


@dataclass(frozen=True)
class EncodePlan:
    """The effective settings and argv of one encode, and the video hash they give (D23)."""

    preset: str
    pools: int
    threads: int | None
    frame_threads: int | None
    vspipe: list[str]
    x265: list[str]
    mkvmerge: list[str]

    def video_sha256(self, script_text: str) -> str:
        """sha256 over the script body and the x265 settings: the encode stamp and the value
        mux compares against the manifest (R5, R6)."""
        data = {"script": script_body(script_text), "preset": self.preset, "pools": self.pools,
                "threads": self.threads, "frame_threads": self.frame_threads,
                "argv": {"vspipe": self.vspipe, "x265": self.x265, "mkvmerge": self.mkvmerge}}
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def encode_plan(recipe: Recipe, title: TitleDir, *, preset: str | None, threads: int | None,
                pools: int | None, frame_threads: int | None) -> EncodePlan:
    eff_threads = threads or recipe.encode.threads
    eff_pools = pools or recipe.encode.pools or affinity()
    eff_frame_threads = frame_threads or recipe.encode.frame_threads
    return EncodePlan(
        preset=preset or recipe.encode.preset, pools=eff_pools, threads=eff_threads,
        frame_threads=eff_frame_threads, vspipe=vspipe_argv(title.script, eff_threads),
        x265=x265_argv(recipe, title.hevc_partial, preset=preset, pools=eff_pools,
                       frame_threads=eff_frame_threads),
        mkvmerge=mkvmerge_argv(title.video_partial, title.hevc, recipe.plan.output_fps))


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
        raise NeedsHumanError(f"title {n}: plan.action is manual; nothing to encode")
    plan = encode_plan(recipe, title, preset=preset, threads=threads, pools=pools,
                       frame_threads=frame_threads)
    if dry_run:
        print(shlex.join(["vspipe", *plan.vspipe]) + " | " + shlex.join(["x265", *plan.x265]))
        print(shlex.join(["mkvmerge", *plan.mkvmerge]))
        return None
    if not title.script.exists():
        raise DvdupError(f"{title.script} does not exist; run `dvdup filter` first")
    video_sha = plan.video_sha256(title.script.read_text(encoding="utf-8"))
    stamp = title.stamps / "encode.json"
    if stamps.should_skip(stamp, [], [title.video, title.manifest], force=ctx.force,
                          recipe_sha256=video_sha):
        return Manifest.model_validate_json(title.manifest.read_text(encoding="utf-8"))
    log = ctx.stage_log(disc, "encode", title)
    outputs = (title.hevc_partial, title.video_partial, title.hevc, title.video)
    try:
        info = ctx.runner.run("vspipe", ["--info", str(title.script)], log=log).text
        m = re.search(r"^Frames:\s*(\d+)", info, re.MULTILINE)
        if not m:
            raise DvdupError(f"vspipe --info gave no frame count:\n{info}")
        relay = ctx.runner.relay("vspipe", plan.vspipe, "x265", plan.x265, log=log)
        title.hevc_partial.replace(title.hevc)
        ctx.runner.run("mkvmerge", plan.mkvmerge, log=log)
        title.video_partial.replace(title.video)
    except BaseException:
        for f in outputs:  # never leave a video that mux could pair with this recipe
            f.unlink(missing_ok=True)
        raise
    manifest = Manifest(
        dvdup_version=__version__, recipe_sha256=recipe_sha256(title.recipe),
        stream_sha256=relay.sha256, video_sha256=video_sha, stream_bytes=relay.nbytes,
        frames=int(m.group(1)), output_fps=recipe.plan.output_fps, preset=plan.preset,
        pools=plan.pools, frame_threads=plan.frame_threads, threads=plan.threads,
        tool_versions={t: ctx.runner.version(t) for t in TOOLS},
        argv={"vspipe": ["vspipe", *plan.vspipe], "x265": ["x265", *plan.x265],
              "mkvmerge": ["mkvmerge", *plan.mkvmerge]},
        encoded_at=datetime.now(UTC).isoformat(timespec="seconds"))
    title.manifest.write_text(dump_model(manifest), encoding="utf-8")
    stamps.record(stamp, [], recipe_sha256=video_sha)
    return manifest


def current_video_sha256(recipe: Recipe, title: TitleDir, manifest: Manifest) -> str:
    """The video hash that the recipe gives now, with the run settings the manifest recorded
    (preset, pools, threads, frame threads may be overridden per run). The script is rendered
    from the recipe, so an edit that `dvdup filter` has not picked up yet still counts."""
    plan = encode_plan(recipe, title, preset=manifest.preset, threads=manifest.threads,
                       pools=manifest.pools, frame_threads=manifest.frame_threads)
    return plan.video_sha256(render_script(recipe, source_path(recipe, title), ""))
