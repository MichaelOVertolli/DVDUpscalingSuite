# Contributing to dvdup

Thanks for looking. This is a small project with a specific aim: a DVD-to-1080p tool that measures
each title and tells you when it is not sure. Changes that keep it honest are welcome.

Read [docs/development.md](docs/development.md) first for set-up, the tests and the fixtures. This
page is the short list of rules.

## Before you start

- **Open an issue for anything big**, so we can agree on the shape before you write it.
- **Discs you own only.** `dvdup` is meant for copies of discs you own. Changes that exist to help
  copy discs you do not own are out of scope. See the legal note in the [README](README.md#legal-note).

## Rules for code

- **Write the test first and watch it fail**, then make it pass. Do not weaken an assertion, skip a
  failing test, or delete one to get a green run. If a test is wrong, say why in the change.
- **Tests for the classifier's decisions use captured real titles**, not synthetic clips; synthetic
  clips are for plumbing (frame counts, muxing, exit codes). See
  [docs/development.md](docs/development.md#tests).
- **No method, parameter or flag in production code that only the tests use.** Helpers go under
  `tests/`.
- **Never use `shell=True`.** Commands are argument lists. Anything that comes from a disc goes
  through `safe_name` before it is used in a path ([docs/security.md](docs/security.md)).
- **Audio samples are never altered.** Copy them. The one exception is the lossless LPCM repack
  that is already there, with its md5 guard.
- **Do not put a setting in the VapourSynth template that is not in the recipe.** The template
  places values; it makes no decisions.
- **Dependencies are added with `uv add`**, never by editing `pyproject.toml`.
- **No third-party application code.** Do not copy code from other DVD or video projects into this
  repository, and do not write code from reading theirs. Vendor documentation, a tool's `--help`
  and your own measurements are fine. If another project has an idea worth taking, describe the idea
  in an issue in your own words. [docs/security.md](docs/security.md#how-this-was-written-no-third-party-application-code)
  says why.
- A change to a threshold in `src/dvdup/thresholds.py` needs a new `thresholds_version`, and every
  fixture must still get its labelled class.

Run these before you send a change. All of them should pass:

```sh
uv run pytest -q -m "not integration and not private_fixtures"
uv run ruff check .
uv run mypy
uv run python scripts/check_links.py
```

The integration tests need the real tools (ffmpeg, x265, mkvmerge, VapourSynth) and run in the
sandbox image or the runtime image; see [docs/development.md](docs/development.md#the-sandbox). The
test suite does not run on Windows.

## Rules for fixtures

A fixture is the measurements of a title from a disc you own: numbers, not pictures.

- Name it by **class**: `hard_telecine-c`, `progressive-b`. **Never put a disc, film, show or episode
  name in a slug, a label, a note or a commit message.**
- Commit only the public files (`label.json`, `summary.json`, `lsdvd.yaml`). The per-frame tables
  are written to a gitignored folder and stay out of git, and no video goes in the repository at all.
- Label the title by what you saw, not by what the classifier said.

[The capture steps](docs/development.md#capture-a-classifier-fixture-from-a-disc-you-own) are in
the development guide, and `scripts/capture_analysis.py check` checks the set.

## Rules for documentation

- Update the docs in the same change as the behaviour. `docs/usage.md` lists every option in
  `dvdup <command> --help`; keep the two in step.
- Do not edit the field table in `docs/recipe.md` by hand. Change the model's descriptions and run
  `uv run python scripts/gen_recipe_docs.py`.
- Write for someone who owns DVDs and has never heard of telecine: plain sentences, the term
  explained the first time it appears (in [docs/cadence.md](docs/cadence.md)) or a link to it.
- State what has and has not been validated. A number you quote comes from the code or a
  measurement; say "not yet measured" if it is not.

## Commits

Small commits, one concern each, with a message that says why. `docs:` for documentation-only
changes.
