# Developing dvdup

This page is for people who change the code or add test data. For using the tool, see
[usage.md](usage.md).

## Set-up

The project uses [uv](https://docs.astral.sh/uv/) and Python 3.12.

```sh
uv sync
uv run pytest -q                 # the whole suite
uv run ruff check .              # lint
uv run mypy                      # strict on src/
```

**Dependencies change only through uv.** Use `uv add <package>` (or `uv add --dev <package>`) and
`uv remove <package>`. Do not edit the dependency lists in `pyproject.toml` by hand: uv manages the
lockfile and a hand edit makes them drift. The VapourSynth packages are the exception: they are Linux
wheels kept out of `uv.lock`, pinned with hashes in `requirements/vapoursynth.txt` (compiled from
`requirements/vapoursynth.in` with `uv pip compile --generate-hashes`), and installed into the same
virtual environment by the Dockerfiles.

The code is in `src/dvdup/`:

| Path | What it holds |
|---|---|
| `cli.py` | the typer app; thin, it parses arguments, calls a stage and maps errors to exit codes |
| `models.py` | the pydantic models: recipe, disc, titles, manifest, QC report, stamp |
| `thresholds.py` | every classifier and QC number, in one frozen dataclass |
| `paths.py`, `names.py` | the work-directory layout, containment checks, `safe_name` |
| `tools.py`, `versions.py` | the tool runner (argument lists only, logged) and version probes |
| `stamps.py` | the idempotency stamps |
| `stages/` | one module per stage; `classify/` holds the measuring and the decision |
| `templates/` | the VapourSynth script templates (Jinja2) |
| `vs/analyze.py` | the helper imported by the generated analysis script |

## Tests

The suite is **test-light**: every test is written first and run to watch its assertion fail, then
the code is written to pass it. There is no mutation testing. A test is never weakened, skipped
or deleted to make the suite pass.

| Marker | Meaning |
|---|---|
| (none) | Runs anywhere the dependencies are installed. |
| `integration` | Needs the real tools: ffmpeg, x265, mkvmerge, VapourSynth and its plugins. These run real tools on synthetic clips. |
| `private_fixtures` | Reads the per-frame measurement tables in `tests/fixtures/_private/`, which are not in the repository. |

Useful commands:

```sh
uv run pytest -q                                              # everything (about 5 minutes with integration)
uv run pytest -q -m "not integration and not private_fixtures"  # what a fresh clone can run
uv run pytest -q -m integration                               # only the real-tool tests
```

A fresh clone has no `tests/fixtures/_private/` (it is gitignored), so deselect `private_fixtures`
there. In the maintainer's sandbox the full suite had 395 tests, and the subset without
`integration` and `private_fixtures` had 366.

**The suite runs on Linux only at present**: the sandbox or the runtime image. A Windows host
cannot run it. `encode.py` falls back to the CPU count where `os.sched_getaffinity` is missing, so
the program itself does not depend on Linux for that; the suite stays Linux-only, because several
tests use symbolic links, POSIX paths and shell-script stubs, and the tools they run against are
installed only in the sandbox and the runtime image. Run the tests in the container or the sandbox.

What the tests use:

- **Real tools on synthetic clips** for plumbing: frame counts, frame properties, muxing, exit
  codes, flags, the tier-2 hash being the same at different thread counts. Synthetic clips are made
  at test time (`tests/clips.py`), and a tiny two-title `VIDEO_TS` is built with `dvdauthor`
  (`tests/dvd_structure.py`).
- **Captured real titles** for every classifier *decision*. Synthetic content fools `idet`: either
  it reports combing on clean frames, or it has nothing to measure. So no test of a decision uses a
  synthetic clip.
- **Fakes** (`tests/fakes.py`, `tests/stubs/`) only for tools that need a physical disc, such as
  `ddrescue` and `dvdbackup`, and to check command lines.

Test helpers live under `tests/`. Production code carries no method, parameter or flag that only
the tests use.

## The sandbox

Development happens in an offline Docker sandbox, built from `Dockerfilesbx`. It has the runtime
image's tools, plus `dvdauthor` (it builds the synthetic `VIDEO_TS` trees), the project's
dependencies from `uv.lock`, and the same hash-pinned VapourSynth stack, so a generated script
that runs under `vspipe` there is evidence for the runtime image too. Only physical disc access
(`ddrescue`, CSS on a drive) is faked.

Inside it, `UV_NO_SYNC=1` makes `uv run` use the image's environment as it is, because the project
has a build backend and there is no network to fetch it. `dvdup` is imported from `src/` through
pytest's `pythonpath` and mypy's `mypy_path`. Consequently `uv add` is done outside the sandbox,
followed by an image rebuild.

## Capture a classifier fixture from a disc you own

The classifier's tests need real measurements, because synthetic clips do not stand in for them.
A **fixture** is the measurements of one real title (numbers, not video), plus a label saying what
the title is. You make one from a disc you own, and nothing in it contains the disc's pictures.

**Prerequisites:** the disc is ingested and probed, the title is demuxed (`source.mkv` exists), and
you have watched the title enough to label it: film or video, and how the cadence looks. Run
everything in the runtime image.

```sh
scripts/dvdup.sh demux <disc-id> --title 3
scripts/dvdup.sh classify <disc-id> --title 3 \
    --capture-fixture hard_telecine-c --fixture-disc film-c --fixtures /work/fixtures
```

- `--capture-fixture SLUG` names the fixture. Use a **class slug**: the title's class and a letter,
  such as `soft_telecine-a`, `progressive-b`. A slug is lower case letters, digits, `_` and `-`.
  **Never put a disc, film or episode name in a slug, a label or a note.**
- `--fixture-disc` names the disc's fixture (default: the same as the slug); use a class-like name
  such as `film-c` or `tv-b`.
- `--fixtures` is where the files go (default: `tests/fixtures`). In the container, point it into
  the mounted work directory, as above, and copy the files out.
- `--disc-label` gives the volume label to replace in `lsdvd.yaml`, when it is not the one in
  `disc.json`.

It needs exactly one `--title`. It runs the measuring once with the field-matched second pass over
the whole title (whatever pass 1 says), then writes:

| Path (shown for the default fixture root, `tests/fixtures`) | Public? | Contents |
|---|---|---|
| `tests/fixtures/_private/titles/<slug>/` (`flags.json`, `idet.csv.gz`, `idet_summary.txt`, `match.csv.gz`) | **no**: gitignored | The per-frame tables, about 50 KB to 3 MB per title. They are the classifier's real inputs. |
| `tests/fixtures/titles/<slug>/label.json` | yes | The hand label (below) and how the capture was made. |
| `tests/fixtures/titles/<slug>/summary.json` | yes | Every evidence figure, derived from the private tables, with no timestamps. |
| `tests/fixtures/discs/<disc>/lsdvd.yaml` | yes | `lsdvd`'s description of the disc's structure, with the volume label replaced by the disc slug. |

The public files are a few kilobytes and contain no video and no title name. The private tables stay
on your machine.

**Then label it by hand.** Edit `titles/<slug>/label.json`: set `kind` and `action` to what the
title really is (the classifier's guess is not the label), give a rough `era` such as "late-1990s
TV episode", write `notes` about what you saw, and set `confirmed` to `true` only after you
have watched the title. Do not copy the classifier's answer into the label.

**Then check the fixture set:**

```sh
uv run python scripts/capture_analysis.py check tests/fixtures
```

It verifies that the public folders hold exactly the expected files, that each is under the size cap
(500 KB by default), that the private folders are complete, that every `summary.json` equals a
fresh derivation from the private tables, and that nothing in the tree is video or an unexpected
file type. Because it reads the private tables, it works only on the machine that captured them.
Commit only the public files. The private ones stay out of git.

### Add a corpus title

A fixture added to `tests/fixtures/titles/` becomes part of the corpus the classifier is tested
against. After capturing and labelling it:

1. Add its slug to the three hard-coded `SLUGS` lists: `tests/helpers.py`, `tests/test_idet.py` and
   `tests/test_match.py`. Tests assert that the fixture directories match those lists exactly.
2. Run `uv run pytest tests/test_decide.py -q`. `test_every_fixture_gets_its_labelled_class_and_action`
   now checks the new title: the classifier must produce the class and action in your label.
3. If it does not, **do not change the label to match.** Look at the evidence and decide whether
   the label or the classifier is wrong. If the classifier is, that is a finding about a threshold
   ([cadence.md](cadence.md#thresholds-and-their-validation-status)), and any change to a threshold
   needs a new `thresholds_version` and must keep every other fixture's verdict. Write the test for the
   change first.
4. Add a test if the title shows a new shape.

## Working rules

These started as the working rules for the AI coding assistant that wrote much of the code (moved
here from the design sketch); they are good rules for anyone.

- **No third-party application code in your head or in the repo while writing code.** See
  [security.md](security.md#how-this-was-written-no-third-party-application-code). If another
  project needs consulting, that is a separate task whose output is prose findings, not code.
- **Never use `shell=True`, and never put a disc-derived string into a command string.** Use
  argument lists.
- **Check filter APIs against the installed package before using them.** vs-jetpack's API differs
  from every tutorial. Use `help()`, `inspect.signature`, and the dumps in
  `docs/reference/tool-dumps/`, not parameter names remembered from the AviSynth era. A name that is
  in neither is unknown: do not guess.
- **Audio samples are never altered.** Streams are copied with `-c:a copy`. The only exception is
  LPCM, which Matroska cannot hold: it is repacked losslessly (`pcm_s16le` or `pcm_s24le`) and proved
  with a decoded-audio md5. No lossy or compressing audio codec appears anywhere.
- **Never write a setting into the `.vpy` template that is not in the recipe.** Templates take
  parameters; they do not decide.
- **Prefer failing loudly to guessing.** A low-confidence classification stops and asks for a
  human. A wrong recipe wastes hours of CPU time and may not be noticed for months.
- **Every stage is idempotent**: it skips when its output exists and its inputs are unchanged.
- **Log every external command** with its full argument list and the tool's version.
- **Tests for decisions use captured real titles.** Synthetic clips are for plumbing only.
- **Small commits, one stage at a time**, working end to end before adding breadth.

See [CONTRIBUTING.md](../CONTRIBUTING.md) for how to send a change.
