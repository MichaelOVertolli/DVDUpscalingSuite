"""Stage 5: recipe.json -> script.vpy via templates/script.vpy.j2.

The recipe is the only input. This module turns recipe values into Python literals (the QTGMC
stage calls included); the template only places them. Names used in the template come from
docs/reference/tool-dumps/ and the installed stack's .signature/help().
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from dvdup import __version__, stamps
from dvdup.context import Context
from dvdup.errors import NeedsHumanError
from dvdup.models import (
    QTGMC_ACTIONS,
    QTGMC_ENUMS,
    QTGMC_STAGES,
    DeintValue,
    Recipe,
    load_recipe,
    parse_ratio,
)
from dvdup.paths import TitleDir
from dvdup.templating import render


def _literal(stage: str, key: str, value: DeintValue) -> str:
    if isinstance(value, dict):
        ((cls, kwargs),) = value.items()
        return f"{cls}({', '.join(f'{k}={v!r}' for k, v in kwargs.items())})"
    if isinstance(value, str):
        enum = QTGMC_ENUMS[(stage, key)][0]
        return f"QTempGaussMC.{enum}.{value}"
    if isinstance(value, list):
        return repr(tuple(value))
    return repr(value)


def _kwargs(stage: str, settings: dict[str, DeintValue]) -> str:
    return ", ".join(f"{k}={_literal(stage, k, v)}" for k, v in settings.items())


def qtgmc_chain(recipe: Recipe) -> tuple[str, str, str]:
    """(stage calls except motion_blur, the ivtc/hybrid motion_blur kwargs, the bob suffix)."""
    d = recipe.plan.deinterlace
    calls = "".join(f".{stage}({_kwargs(stage, d[stage])})" for stage in QTGMC_STAGES
                    if stage in d and stage != "motion_blur")
    blur = d.get("motion_blur", {})
    single = ", ".join(x for x in (_kwargs("motion_blur", blur), "fps_divisor=2") if x)
    bob = f".motion_blur({_kwargs('motion_blur', blur)})" if blur else ""
    return calls, single, bob


def render_script(recipe: Recipe, source: Path, recipe_sha256: str) -> str:
    plan = recipe.plan
    if plan.action == "manual":
        raise NeedsHumanError(f"title {recipe.title}: plan.action is manual "
                              f"({recipe.cadence.reason}); set an action in recipe.json")
    out_fps = parse_ratio(plan.output_fps)
    stream_fps = parse_ratio(recipe.source.stream_fps)
    calls, single, bob = qtgmc_chain(recipe)
    tff = recipe.cadence.field_order == "tff"
    crop = tuple(plan.crop)
    target = plan.target
    assert target is not None
    segments = [(s.start_s, s.end_s) for s in recipe.cadence.evidence.residual_segments]
    return render(
        "script.vpy.j2", version=__version__, recipe_sha256=recipe_sha256,
        disc_id=recipe.disc_id, title=recipe.title, kind=recipe.cadence.kind,
        action=plan.action, output_fps=plan.output_fps, qtgmc=plan.action in QTGMC_ACTIONS,
        max_cache_mb=recipe.encode.max_cache_mb, source=repr(str(source)), rff=plan.rff,
        fpsnum=out_fps.numerator, fpsden=out_fps.denominator,
        field_based=2 if tff else 1, vfm_order=1 if tff else 0, qtgmc_chain=calls,
        motion_blur=single, bob_motion_blur=bob, decimate=out_fps < stream_fps,
        segments=repr(segments), grid_num=stream_fps.numerator, grid_den=stream_fps.denominator,
        crop=crop if any(crop) else None, target=target,
        resizer={"spline36": "Spline36", "lanczos": "Lanczos"}[plan.resizer],
        out_format={8: "YUV420P8", 10: "YUV420P10"}[recipe.encode.depth])


def source_path(recipe: Recipe, title: TitleDir) -> Path:
    return (title.path / recipe.source.path).resolve()


def recipe_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def filter_title(ctx: Context, disc_id: str, n: int) -> Path:
    disc = ctx.disc(disc_id)
    title = disc.title(n)
    recipe = load_recipe(title.recipe)
    digest = recipe_sha256(title.recipe)
    stamp = title.stamps / "filter.json"
    if stamps.should_skip(stamp, [title.recipe], [title.script], force=ctx.force,
                          recipe_sha256=digest) and recipe.plan.action != "manual":
        return title.script
    title.script.write_text(render_script(recipe, source_path(recipe, title), digest),
                            encoding="utf-8")
    stamps.record(stamp, [title.recipe], recipe_sha256=digest)
    return title.script
