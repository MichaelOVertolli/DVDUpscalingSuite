# dvdup

`dvdup` turns a DVD you own into a 1080p MKV, without AI. It works out how each title was
made (film, video, or a mix), undoes the telecine (soft or hard) or deinterlaces it as well as it
can, scales it to 1080p, and encodes it with x265. Audio, subtitles and chapters are carried over unchanged.

It is a Python command-line tool that runs inside a pinned Docker image with no network access.

## Why

Most DVD-to-HD workflows apply one deinterlacer to everything. That is wrong for a lot of discs. A
film on DVD is usually stored as 29.97 frames per second with a repeating pattern that hides the
real 23.976 film frames (*telecine*). Run a deinterlacer on it and you blend frames that were never
meant to be blended. Run nothing and it stutters. Video shot at 59.94 fields per second needs the
opposite treatment.

`dvdup` measures each title first, writes the decision to a file you can read and edit
(`recipe.json`, with the evidence for it), and only then filters and encodes. The rule it aims to
follow is that every frame leaves at the rate it was shot at (see [Maturity and
validation](#maturity-and-validation) for how far that is shown). When it is not sure, it stops
and asks.
[docs/cadence.md](docs/cadence.md) explains the vocabulary (telecine, IVTC, combing, 60i) from
scratch.

## Non-goals

- AI or machine-learning upscaling. The 1080p output is a clean conversion, not a reimagining. A
  soft, blocky DVD stays soft and blocky at 1080p.
- Repairing damaged discs beyond `ddrescue` retries.
- A graphical interface.
- Beating a Blu-ray.
- PAL discs: the code has PAL paths, but they have never been run on a real disc.

The source assumption is a Region 1 NTSC disc (720×480, 4:3 or 16:9 anamorphic).

## Legal note

`dvdup` is for discs you own. In Canada, the Copyright Act's anti-circumvention provisions (s.
41.1) apply, and the personal format-shifting exception (s. 29.22) explicitly does not cover copies
made by circumventing a technological protection measure. Owning the disc does not by itself make
decrypting it lawful in Canada. Most commercial DVDs use such a measure
(CSS), and `dvdup`'s ingest stage decrypts with libdvdcss. This is not legal advice. The law
differs by country and changes; check what applies to you before you copy a disc.

## Quickstart

You need Linux (or another host where Docker can run) with Docker. On Windows, see
[docs/install.md](docs/install.md#windows-making-an-iso): Docker Desktop cannot see an optical
drive, so you make an ISO first.

Build the image and check the tools inside it:

```sh
docker build -t dvdup:dev .
scripts/dvdup.sh versions
```

`scripts/dvdup.sh` runs the image with `--network none`, mounts `./work` at `/work` and `./out` at
`/out`, and passes its arguments to `dvdup`. The container sees only those two directories, so put
an ISO under `./work`, for example `./work/isos/disc.iso`:

```sh
# 1. Ingest and probe. This stops (exit 2) because the titles have no names yet,
#    and prints the disc id (16 hex digits).
scripts/dvdup.sh run /work/isos/disc.iso

# To ingest without going further, `scripts/dvdup.sh ingest /work/isos/disc.iso` also prints
# the disc id. Making an ISO is covered in docs/install.md#windows-making-an-iso.

# 2. Name the titles; the names become the output file names.
scripts/dvdup.sh label <disc-id>

# 3. Demux, classify, filter, encode, mux and check every kept title.
scripts/dvdup.sh run <disc-id>
```

The finished files are in `./out`. With an optical drive on Linux, pass the device through:
`DVDUP_DEVICE=/dev/sr0 scripts/dvdup.sh run /dev/sr0`.

An encode at 1080p takes hours, not minutes: see [the encode section of
docs/usage.md](docs/usage.md#encode) for measured speeds and the `--preset` option. A title the
classifier cannot decide on stops with exit code 2 and says why; [docs/usage.md](docs/usage.md)
and [docs/troubleshooting.md](docs/troubleshooting.md) cover what to do next.

## The stages

Each stage is its own command, reads and writes files under `work/<disc-id>/`, and can be re-run on
its own. A stage whose inputs have not changed is skipped.

| # | Command | What it does | Main output |
|---|---|---|---|
| 0 | `ingest` | Rips a drive with `ddrescue`, or takes an ISO or a `VIDEO_TS` folder; decrypts with libdvdcss; checks that no scrambled sector is left | `VIDEO_TS/`, `disc.json` |
| 1 | `probe` | Lists every title; rejects duplicates, play-all titles and very short ones | `titles.json` |
| - | `label` | You name the kept titles | names in `titles.json` |
| 2 | `demux` | Copies one title into an MKV without re-encoding | `titles/<n>/source.mkv` |
| 3 | (none) | Frame-accurate source access happens inside stages 4 and 5 (BestSource) | |
| 4 | `classify` | Measures the title and decides what it is | `titles/<n>/recipe.json` |
| 5 | `filter` | Writes the VapourSynth script from the recipe | `script.vpy` |
| 6 | `encode` | Runs the script into x265 | `video.mkv`, `manifest.json` |
| 7 | `mux` | Joins the new video with the original audio, subtitles and chapters | `out/<name>.mkv` |
| 8 | `qc` | Checks the result and makes contact sheets | `qc/report.json` |

`run` does all of them for one disc. The other commands are `import`, `versions`, `prune` and
`bench`. See [docs/usage.md](docs/usage.md).

## Maturity and validation

This is version 0.1.0, unreleased. Read this section before trusting it with a collection.

- **The classifier is calibrated on 7 titles from 5 discs and is unverified on a wider corpus.**
  Every threshold in `thresholds.py` is a starting value. The decisions on those 7 captured titles
  come out as hand-labelled, which shows the rules fit that data, not that they generalise. The
  corpus run that tests them is still to do. See [docs/cadence.md](docs/cadence.md#thresholds-and-their-validation-status).
- **Stages 2 to 7 have been run by hand** on eight clips from the same five discs, and the results
  were watched. `dvdup run` has not yet been run end to end on a full real disc. The ISO and drive
  paths of stage 0 are tested only at their checks (ISO size, scrambled sectors), not against a
  real `ddrescue` or `dvdbackup` run.
- **Mixed titles stop.** A title that mixes film and video (for example, film with a video-made
  credit sequence) is classified `mixed` and waits for you. The automatic route for these is
  planned for a later version.
- **Two known limits.** Video-made content inside a film (a credit crawl, a title card) judders in
  the output; and a soft, low-bitrate disc stays soft. [docs/troubleshooting.md](docs/troubleshooting.md)
  covers both.
- **The test suite runs on Linux only** at present (the sandbox or the runtime image).
  [docs/development.md](docs/development.md) has the details.

## More documentation

| | |
|---|---|
| [docs/install.md](docs/install.md) | build the image, device access, Windows |
| [docs/usage.md](docs/usage.md) | every command, exit codes, resuming, presets |
| [docs/recipe.md](docs/recipe.md) | the recipe file and how to override it |
| [docs/cadence.md](docs/cadence.md) | telecine and the classifier, from scratch |
| [docs/qc.md](docs/qc.md) | the checks on the finished file |
| [docs/reproducibility.md](docs/reproducibility.md) | what "reproducible" means here |
| [docs/security.md](docs/security.md) | how disc data and tools are handled |
| [docs/troubleshooting.md](docs/troubleshooting.md) | symptoms, by stage |
| [docs/development.md](docs/development.md) | tests, fixtures, the dev sandbox |
| [docs/design.md](docs/design.md) | the original design sketch, annotated with what was measured |
| [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md) | |

## Licence

GNU General Public License v3.0 (see [LICENSE](LICENSE)).

The runtime image installs ffmpeg and x265 from Ubuntu's packages, and builds libdvdcss. These are
separate programs that `dvdup` starts as child processes. ffmpeg's Ubuntu build enables its GPL
components, and x265 and libdvdcss are GPL, so their licences apply to any image you build and
share. This is not legal advice.
