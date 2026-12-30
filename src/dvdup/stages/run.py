"""`dvdup run`: every stage for one disc. Processes every title it can, prints a summary table
(titles refused as `unrescued` included), and exits 2 if any title stopped for a human (1 if any
title failed)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from dvdup.context import Context
from dvdup.errors import EXPECTED_FAILURES, DvdupError, NeedsHumanError, failure_text
from dvdup.paths import DISC_ID_RE
from dvdup.stages.classify.stage import classify_title
from dvdup.stages.demux import demux_title
from dvdup.stages.encode import encode_title
from dvdup.stages.filter import filter_title
from dvdup.stages.ingest import ingest
from dvdup.stages.mux import mux_title
from dvdup.stages.probe import load_titles, probe
from dvdup.stages.qc import qc_title


@dataclass
class TitleResult:
    title: int
    name: str
    status: str  # done | stopped | failed | refused
    detail: str


def run_disc(ctx: Context, target: str, *, preset: str | None = None,
             css_keys: Path | None = None, allow_unrescued: bool = False) -> list[TitleResult]:
    disc_id = target if DISC_ID_RE.match(target) else ingest(
        ctx, Path(target), css_keys=css_keys, allow_unrescued=allow_unrescued)
    probe(ctx, disc_id)
    titles = load_titles(ctx, disc_id)
    kept = [t for t in titles.titles if t.kept]
    unnamed = [t.ix for t in kept if not t.output_name]
    if unnamed:
        raise NeedsHumanError(f"titles {', '.join(map(str, unnamed))} of disc {disc_id} have no "
                              f"output name; run `dvdup label {disc_id}`, then run again")
    results = [TitleResult(t.ix, t.output_name or "-", "refused",
                           "unrescued: its cells overlap unread sectors (--allow-unrescued)")
               for t in titles.titles if t.rejected_reason == "unrescued"]
    for t in kept:
        name = t.output_name or "-"
        try:
            demux_title(ctx, disc_id, t.ix)
            classify_title(ctx, disc_id, t.ix)
            filter_title(ctx, disc_id, t.ix)
            encode_title(ctx, disc_id, t.ix, preset=preset)
            mux_title(ctx, disc_id, t.ix)
            qc_title(ctx, disc_id, t.ix)
        except NeedsHumanError as exc:
            results.append(TitleResult(t.ix, name, "stopped", str(exc)))
            continue
        except (DvdupError, *EXPECTED_FAILURES) as exc:
            results.append(TitleResult(t.ix, name, "failed", failure_text(exc).splitlines()[0]))
            continue
        results.append(TitleResult(t.ix, name, "done", ""))
    return sorted(results, key=lambda r: r.title)


def summary(results: list[TitleResult]) -> str:
    lines = [f"{'title':<8} {'status':<8} {'name':<40} detail"]
    for r in results:
        lines.append(f"title {r.title:<2} {r.status:<8} {r.name[:40]:<40} {r.detail}")
    return "\n".join(lines)


def exit_code(results: list[TitleResult]) -> int:
    if any(r.status == "failed" for r in results):
        return 1
    return 2 if any(r.status == "stopped" for r in results) else 0
