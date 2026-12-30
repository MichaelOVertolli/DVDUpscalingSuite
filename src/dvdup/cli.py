"""The `dvdup` command line (typer, D2). Thin: parse, call a stage function, map errors to exit
codes (0 ok, 1 error, 2 needs a human)."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, TypeVar

import typer

from dvdup import __version__
from dvdup.context import Context
from dvdup.errors import EXPECTED_FAILURES, DvdupError, failure_text
from dvdup.versions import all_versions

app = typer.Typer(no_args_is_help=True, add_completion=False,
                  help="Non-AI, cadence-aware DVD to 1080p pipeline. Exit codes: 0 ok, 1 error, "
                       "2 needs a human (ambiguous or mixed cadence, unlabeled titles, a manual "
                       "recipe, a QC hard fail).")

T = TypeVar("T")


def _ctx(ctx: typer.Context) -> Context:
    obj = ctx.obj
    if not isinstance(obj, Context):
        obj = Context(work=Path(os.environ.get("DVDUP_WORK", "work")),
                      out=Path(os.environ.get("DVDUP_OUT", "out")))
        ctx.obj = obj
    return obj


def _guard[T](fn: Callable[[], T]) -> T:
    try:
        return fn()
    except DvdupError as exc:
        typer.echo(f"error: {exc}" if exc.exit_code == 1 else f"needs a human: {exc}", err=True)
        raise typer.Exit(exc.exit_code) from exc
    except EXPECTED_FAILURES as exc:
        typer.echo(f"error: {failure_text(exc)}", err=True)
        raise typer.Exit(1) from exc


@app.callback()
def main(
    ctx: typer.Context,
    work: Annotated[Path, typer.Option("--work", envvar="DVDUP_WORK",
                                       help="Work directory.")] = Path("work"),
    out: Annotated[Path, typer.Option("--out", envvar="DVDUP_OUT",
                                      help="Output directory for finished MKVs.")] = Path("out"),
    verbose: Annotated[bool, typer.Option("-v", "--verbose", help="Verbose output.")] = False,
) -> None:
    ctx.obj = Context(work=work, out=out, verbose=verbose)


@app.command()
def versions() -> None:
    """Print every tool's resolved version and path; exit 1 if a required tool is missing."""
    missing = False
    typer.echo(f"dvdup {__version__}")
    for v in all_versions():
        state = v.version or ("missing" if v.path is None else "unrecognized version")
        typer.echo(f"{v.tool:<11} {state:<34} {v.path or '-'}"
                   f"{'' if v.required else '  (ingest only)'}")
        if v.required and (v.path is None or v.version is None):
            missing = True
    if missing:
        typer.echo("a required tool is missing", err=True)
        raise typer.Exit(1)


DiscArg = Annotated[str, typer.Argument(help="The disc id (16 hex digits) under --work.")]


@app.command("label")
def label_cmd(
    ctx: typer.Context,
    disc_id: DiscArg,
    set_: Annotated[tuple[int, str] | None, typer.Option(
        "--set", help='N "Name": set title N\'s output name, non-interactively.')] = None,
) -> None:
    """Name the kept titles (the output file names). Lists each kept title (number, duration,
    chapters, angles, current name) and prompts for a name (blank keeps), unless --set is given.
    Names are sanitized; an existing recipe.json gets the new name too."""
    from dvdup.stages.label import label

    c = _ctx(ctx)
    sets = {set_[0]: set_[1]} if set_ is not None and set_[0] is not None else {}

    def ask(prompt: str, current: str) -> str:
        typer.echo(prompt)
        return str(typer.prompt("  new name (blank keeps)", default="", show_default=False))

    changed = _guard(lambda: label(c, disc_id, sets, None if sets else ask))
    for n, name in sorted(changed.items()):
        typer.echo(f"title {n}: {name}")


TitleOpt = Annotated[list[int] | None, typer.Option(
    "--title", "-t", help="Title number; repeatable. Default: every kept title.")]
ForceOpt = Annotated[bool, typer.Option("--force", help="Ignore stamps and redo the stage.")]


def _titles(c: Context, disc_id: str, titles: list[int] | None) -> list[int]:
    from dvdup.stages.probe import load_titles

    if titles:
        return titles
    return [t.ix for t in load_titles(c, disc_id).titles if t.kept]


def _per_title(c: Context, disc_id: str, titles: list[int] | None,
               fn: Callable[[int], object]) -> None:
    worst = 0
    for n in _guard(lambda: _titles(c, disc_id, titles)):
        try:
            fn(n)
        except DvdupError as exc:
            typer.echo(f"title {n}: {'error' if exc.exit_code == 1 else 'needs a human'}: {exc}",
                       err=True)
            worst = max(worst, exc.exit_code) if worst != 1 else 1
            if exc.exit_code == 1:
                worst = 1
        except EXPECTED_FAILURES as exc:
            typer.echo(f"title {n}: error: {failure_text(exc)}", err=True)
            worst = 1
    if worst:
        raise typer.Exit(worst)


@app.command("filter")
def filter_cmd(ctx: typer.Context, disc_id: DiscArg, title: TitleOpt = None,
               force: ForceOpt = False) -> None:
    """Render titles/<n>/script.vpy from recipe.json (exit 2 for a manual recipe)."""
    from dvdup.stages.filter import filter_title

    c = _ctx(ctx)
    c.force = force
    _per_title(c, disc_id, title, lambda n: typer.echo(filter_title(c, disc_id, n)))


@app.command("prune")
def prune_cmd(
    ctx: typer.Context, disc_id: DiscArg,
    iso: Annotated[bool, typer.Option("--iso", help="Delete disc.iso and its mapfile.")] = False,
    intermediates: Annotated[bool, typer.Option(
        "--intermediates", help="Delete source.mkv, video.hevc, video.mkv per title.")] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Confirm the deletion.")] = False,
) -> None:
    """Delete the archival ISO and/or per-title intermediates. Explicit only: needs --yes."""
    from dvdup.prune import prune

    c = _ctx(ctx)
    for p in _guard(lambda: prune(c, disc_id, iso=iso, intermediates=intermediates, yes=yes)):
        typer.echo(f"deleted {p}")


AllowUnrescuedOpt = Annotated[bool, typer.Option(
    "--allow-unrescued", help="Ingest an ISO whose ddrescue mapfile still has unread bytes (a "
    "partial rip, rip_disc.ps1 -AllowBadSectors): warn instead of failing, record the unread "
    "sectors and the all-zero sectors of each title VOB set in disc.json. Titles whose cells "
    "overlap those sectors are refused at probe. No effect on a device or a directory.")]


@app.command("run")
def run_cmd(
    ctx: typer.Context,
    target: Annotated[str, typer.Argument(
        help="A device (/dev/sr0, Linux only), an ISO, a VIDEO_TS parent directory, or the id "
             "of a disc already in --work.")],
    preset: Annotated[str | None, typer.Option(
        "--preset", help="x265 preset for this run only (recipe.json is not edited).")] = None,
    css_keys: Annotated[Path | None, typer.Option(
        "--css-keys", help="libdvdcss key-cache directory for an encrypted ISO.")] = None,
    allow_unrescued: AllowUnrescuedOpt = False,
    force: ForceOpt = False,
) -> None:
    """Every stage for one disc: ingest, probe, then per kept title demux, classify, filter,
    encode, mux and QC. Prints a summary (refused titles included); exit 2 if any title stopped
    for a human."""
    from dvdup.stages.run import exit_code, run_disc, summary

    c = _ctx(ctx)
    c.force = force
    results = _guard(lambda: run_disc(c, target, preset=preset, css_keys=css_keys,
                                      allow_unrescued=allow_unrescued))
    typer.echo(summary(results))
    code = exit_code(results)
    if code:
        raise typer.Exit(code)


@app.command("ingest")
def ingest_cmd(
    ctx: typer.Context,
    source: Annotated[Path, typer.Argument(
        help="A block device (Linux only), an ISO file, or a directory containing VIDEO_TS.")],
    css_keys: Annotated[Path | None, typer.Option(
        "--css-keys", help="libdvdcss key-cache directory (<LABEL>-<serial>-0000000000) for an "
                           "encrypted ISO.")] = None,
    name: Annotated[str | None, typer.Option(
        "--name", help="Label passed to dvdbackup -n (default: the volume label).")] = None,
    allow_unrescued: AllowUnrescuedOpt = False,
    force: ForceOpt = False,
) -> None:
    """Stage 0: rip or copy a disc into --work; prints the disc id."""
    from dvdup.stages.ingest import ingest

    c = _ctx(ctx)
    c.force = force
    typer.echo(_guard(lambda: ingest(c, source, css_keys=css_keys, label=name,
                                     allow_unrescued=allow_unrescued)))


@app.command("probe")
def probe_cmd(ctx: typer.Context, disc_id: DiscArg, force: ForceOpt = False) -> None:
    """Stage 1: lsdvd -> titles.json (unrescued, duplicates, play-all, too_short,
    multi-angle)."""
    from dvdup.stages.label import describe
    from dvdup.stages.probe import probe

    c = _ctx(ctx)
    c.force = force
    titles = _guard(lambda: probe(c, disc_id))
    for t in titles.titles:
        state = "kept" + (" (needs review)" if t.needs_review else "") if t.kept else (
            f"{t.rejected_reason}" + (f" {t.duplicate_of}" if t.duplicate_of else ""))
        typer.echo(f"{describe(t.ix, t.duration_s, t.chapters, t.angles, t.output_name)}"
                   f"  [{state}]")


@app.command("demux")
def demux_cmd(ctx: typer.Context, disc_id: DiscArg, title: TitleOpt = None,
              force: ForceOpt = False) -> None:
    """Stage 2: ffmpeg -f dvdvideo -> titles/<n>/source.mkv (stream copy; LPCM repacked
    losslessly and md5-verified)."""
    from dvdup.stages.demux import demux_title

    c = _ctx(ctx)
    c.force = force
    _per_title(c, disc_id, title, lambda n: typer.echo(
        f"title {n}: {c.disc(disc_id).title(n).source}"
        if demux_title(c, disc_id, n) else ""))


@app.command("classify")
def classify_cmd(
    ctx: typer.Context, disc_id: DiscArg, title: TitleOpt = None, force: ForceOpt = False,
    verify_only: Annotated[bool, typer.Option(
        "--verify-only", help="Re-decide from the existing analysis/ tables; no measuring.")
    ] = False,
    capture_fixture: Annotated[str | None, typer.Option(
        "--capture-fixture", help="Also write this title's classifier inputs as test fixture "
                                  "SLUG (needs one --title).")] = None,
    fixtures: Annotated[Path, typer.Option(
        "--fixtures", help="Fixture root for --capture-fixture.")] = Path("tests/fixtures"),
    fixture_disc: Annotated[str | None, typer.Option(
        "--fixture-disc", help="Slug of the disc fixture (default: SLUG).")] = None,
    disc_label: Annotated[str | None, typer.Option(
        "--disc-label", help="Volume label to replace in lsdvd.yaml (default: disc.json).")
    ] = None,
) -> None:
    """Stage 4: measure (ffprobe prior, idet, VFM/VDecimate) and write recipe.json. Exit 2 for
    an ambiguous or mixed title (plan.action manual)."""
    from dvdup.stages.classify.stage import classify_title

    c = _ctx(ctx)
    c.force = force
    if capture_fixture is not None:
        from dvdup.stages.classify.fixture import capture_fixture as capture

        if not title or len(title) != 1:
            typer.echo("--capture-fixture needs exactly one --title", err=True)
            raise typer.Exit(1)
        n = title[0]
        typer.echo(_guard(lambda: capture(c, disc_id, n, capture_fixture, fixtures,
                                          disc_slug=fixture_disc, label=disc_label)))
        return

    def one(n: int) -> None:
        r = classify_title(c, disc_id, n, verify_only=verify_only)
        typer.echo(f"title {n}: {r.cadence.kind} -> {r.plan.action} ({r.plan.output_fps}); "
                   f"{r.cadence.reason}")

    _per_title(c, disc_id, title, one)


@app.command("encode")
def encode_cmd(
    ctx: typer.Context, disc_id: DiscArg, title: TitleOpt = None, force: ForceOpt = False,
    preset: Annotated[str | None, typer.Option(
        "--preset", help="x265 preset for this run only; recipe.json is not edited.")] = None,
    threads: Annotated[int | None, typer.Option(
        "--threads", help="VapourSynth core.num_threads for this run.")] = None,
    pools: Annotated[int | None, typer.Option(
        "--pools", help="x265 --pools for this run (default: recipe, else CPU affinity).")
    ] = None,
    frame_threads: Annotated[int | None, typer.Option(
        "--frame-threads", help="x265 --frame-threads for this run.")] = None,
    dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="Print the vspipe | x265 and mkvmerge argv and exit.")] = False,
) -> None:
    """Stage 6: vspipe | relay (tier-2 sha256) | x265 -> video.mkv, and manifest.json."""
    from dvdup.stages.encode import encode_title

    c = _ctx(ctx)
    c.force = force

    def one(n: int) -> None:
        m = encode_title(c, disc_id, n, preset=preset, threads=threads, pools=pools,
                         frame_threads=frame_threads, dry_run=dry_run)
        if m is not None:
            typer.echo(f"title {n}: {m.frames} frames, stream sha256 {m.stream_sha256}")

    _per_title(c, disc_id, title, one)


@app.command("mux")
def mux_cmd(ctx: typer.Context, disc_id: DiscArg, title: TitleOpt = None,
            force: ForceOpt = False) -> None:
    """Stage 7: mkvmerge -> <out>/<name>.mkv (video start and duration guards)."""
    from dvdup.stages.mux import mux_title

    c = _ctx(ctx)
    c.force = force
    _per_title(c, disc_id, title, lambda n: typer.echo(mux_title(c, disc_id, n)))


@app.command("qc")
def qc_cmd(ctx: typer.Context, disc_id: DiscArg, title: TitleOpt = None) -> None:
    """Stage 8: checks and contact sheets -> titles/<n>/qc/report.json; exit 2 on any fail."""
    from dvdup.stages.qc import qc_title

    c = _ctx(ctx)

    def one(n: int) -> None:
        report = qc_title(c, disc_id, n)
        for check in report.checks:
            typer.echo(f"title {n}: {check.name:<20} {check.status:<5} {check.message}")

    _per_title(c, disc_id, title, one)


@app.command("import")
def import_cmd(
    ctx: typer.Context,
    file: Annotated[Path, typer.Argument(help="An existing MPEG-2 file (MKV, VOB, MPG).")],
    disc_id: Annotated[str | None, typer.Option(
        "--disc-id", help="Disc id to file it under (default: from the file's hash).")] = None,
    title: Annotated[int, typer.Option("--title", help="Title number.")] = 1,
) -> None:
    """Remux an existing file into a title directory; classify onward then works as usual."""
    from dvdup.importer import import_file

    c = _ctx(ctx)
    d, n = _guard(lambda: import_file(c, file, disc_id=disc_id, title=title))
    typer.echo(f"{d} title {n}")


@app.command("bench")
def bench_cmd(
    ctx: typer.Context, disc_id: DiscArg,
    title: Annotated[int, typer.Option("--title", help="Title number.")],
    presets: Annotated[str, typer.Option("--presets", help="Comma-separated x265 presets.")
                       ] = "fast,medium,slow",
    seconds: Annotated[float, typer.Option("--seconds", help="Length of the cut.")] = 60.0,
    seed: Annotated[int, typer.Option("--seed", help="Seed for the cut's offset.")] = 1,
) -> None:
    """Encode a seeded cut (10-90% of the title, from source.mkv) at several presets; report
    wall-clock, size, SSIM (and VMAF if available) against the slowest."""
    from dvdup.bench import bench_title

    c = _ctx(ctx)
    typer.echo(_guard(lambda: bench_title(c, disc_id, title,
                                          [p.strip() for p in presets.split(",")], seconds,
                                          seed)))
