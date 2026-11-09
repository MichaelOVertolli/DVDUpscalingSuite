"""`dvdup label`: output names into titles.json (and any existing recipe.json)."""

from __future__ import annotations

from collections.abc import Callable

from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.models import dump_recipe, load_recipe
from dvdup.names import safe_name
from dvdup.stages.probe import load_titles, save_titles


def describe(ix: int, duration_s: float, chapters: int, angles: int, name: str | None) -> str:
    m, s = divmod(round(duration_s), 60)
    h, m = divmod(m, 60)
    return (f"title {ix:>2}  {h:d}:{m:02d}:{s:02d} ({duration_s:.0f} s)  {chapters} chapters"
            f"{f'  {angles} angles' if angles > 1 else ''}  name: {name or '-'}")


def _refuse_collisions(disc_id: str, names: dict[int, str | None],
                       changed: dict[int, str]) -> None:
    """Two kept titles of one disc may not share an output name (case-insensitively: one file
    on Windows), or the second mux would overwrite the first."""
    for ix in sorted(changed):
        other = next((j for j, name in sorted(names.items())
                      if j != ix and name and name.casefold() == changed[ix].casefold()), None)
        if other is not None:
            raise DvdupError(f"title {ix}: the name {changed[ix]!r} is already used by title "
                             f"{other} of disc {disc_id}; output names must differ")


def label(ctx: Context, disc_id: str, sets: dict[int, str],
          ask: Callable[[str, str], str] | None) -> dict[int, str]:
    """Apply `sets` (title -> raw name); when `ask` is given, prompt for each kept title
    (`ask(prompt, current)` returns the raw answer; blank keeps). Returns the names changed."""
    titles = load_titles(ctx, disc_id)
    by_ix = {t.ix: t for t in titles.titles}
    changed: dict[int, str] = {}
    for ix, raw in sets.items():
        t = by_ix.get(ix)
        if t is None or not t.kept:
            raise DvdupError(f"title {ix} is not a kept title of disc {disc_id}")
        changed[ix] = safe_name(raw)
    if ask is not None:
        for t in titles.titles:
            if not t.kept or t.ix in changed:
                continue
            answer = ask(describe(t.ix, t.duration_s, t.chapters, t.angles, t.output_name),
                         t.output_name or "").strip()
            if answer:
                changed[t.ix] = safe_name(answer)
    _refuse_collisions(disc_id, {t.ix: changed.get(t.ix, t.output_name)
                                 for t in titles.titles if t.kept}, changed)
    for ix, name in changed.items():
        by_ix[ix].output_name = name
        recipe_path = ctx.disc(disc_id).title(ix).recipe
        if recipe_path.exists():
            recipe = load_recipe(recipe_path)
            recipe.output_name = name
            recipe_path.write_text(dump_recipe(recipe), encoding="utf-8")
    save_titles(ctx, titles)
    return changed
