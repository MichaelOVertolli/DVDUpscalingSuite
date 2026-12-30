# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project aims to follow
[Semantic Versioning](https://semver.org/).

## [0.1.0] - Unreleased

The first version: a complete pipeline from a disc image to a finished 1080p MKV. It has not yet been
run end to end on a full real disc; see "Known limitations".

### Added

- The `dvdup` command line with the stages `ingest`, `probe`, `demux`, `classify`, `filter`,
  `encode`, `mux` and `qc`, and the commands `label`, `run`, `import`, `versions`, `prune` and
  `bench`. Exit code 2 means "needs a human".
- **The classifier.** It measures each title (ffprobe flags, ffmpeg `idet`, and a VapourSynth
  field-matching pass) and writes a recipe with its evidence and its reason. The kinds are
  `progressive`, `soft_telecine`, `hard_telecine`, `interlaced`, `deinterlaced_telecine`, `mixed`
  and `ambiguous`. The decision is deterministic.
- **The recipe file** (`recipe.json`, schema 1), hand-editable, with `cadence.override` to protect
  edits from the classifier, and a generated JSON schema and field table.
- Filtering from the recipe: source access with BestSource, IVTC with VFM and VDecimate,
  QTempGaussMC deinterlacing, crop, resize to a square-pixel 1080p target, colour tagged as BT.601.
- Encoding with x265 (10-bit, default preset `medium`, `--preset` to override), a SHA-256 of the
  filtered stream as the restoration hash, and a per-encode `manifest.json`.
- Muxing with the original audio, subtitles and chapters, with the first-frame offset fix, the
  VobSub `size:` fix, one default audio track, and a duration guard and a start-offset guard.
- Lossless repack of LPCM audio (`pcm_dvd`) to `pcm_s16le` or `pcm_s24le`, checked with a decoded-audio
  md5.
- **Quality checks:** `duration`, `frame_count`, `output_combing`, `audio_alignment`,
  `video_start_offset` and `sixty_i_decimated`, with a report and three contact sheets.
- Resumable stages (stamps), `--force`, `prune` (explicit deletes only), and `bench` for timing
  presets.
- The runtime image (`Dockerfile`, Ubuntu 26.04, hash-pinned VapourSynth stack), the wrapper
  `scripts/dvdup.sh` (`--network none`), and a development sandbox image (`Dockerfilesbx`).
- Windows scripts for making an ISO and the disc's title keys from a drive (`scripts/windows/`).
- `rip_disc.ps1 -AllowBadSectors` for a damaged disc with an unreadable band: it tolerates a failed
  title-key read on a later part of a title set whose first part gave its key, images in one quick
  `ddrescue -n -N` pass with no retry, and marks the set `incomplete` with the unread sector ranges.
- `dvdup ingest --allow-unrescued` (also on `dvdup run`) for such an incomplete image: it warns
  with the unread bytes and sector ranges instead of failing, records them in `disc.json`, and
  notes the all-zero sectors of each title VOB set as `vob_zero_runs` in the scrambled-sector pass.
  `probe` refuses every title whose cells overlap one (`rejected_reason: unrescued`, one line per
  title), before the duplicate and play-all rules; `run`'s summary lists those titles as `refused`.
- `dvdup classify --capture-fixture` for making classifier test fixtures from a disc you own, and
  `scripts/capture_analysis.py check` for checking them.
- Documentation: README, install, usage, recipe, cadence, QC, reproducibility, security,
  development, troubleshooting, and the annotated design sketch.
- A test suite of 395 tests (23 integration), run on Linux, and `scripts/check_links.py` for the
  documentation's links.

### Changed (review fixes, before release)

These came from the pre-release review.

- **Classifier.**
  - A title with 1% to 45% of its frames flagged repeat-first-field (partly soft-telecined) is now
    `mixed`, `manual`, exit 2. Soft telecine now needs 45% (it was 30%); pure 3:2 flags 50%.
  - `deinterlaced_telecine` now needs a second test beside the duplicate-period score: at least 55%
    of the near-duplicates must sit on one position modulo 5 within 100-frame blocks
    (`duplicate_phase_share`, a new `cadence.evidence` field). A title that passes the score but
    not the phase test is `ambiguous`, `manual`, exit 2, so random near-duplicates no longer cost a
    frame in five. `thresholds_version` is `2026-11-09.u6`.
  - The "combing with no field order" row is gone from the decision: no real `idet` table can
    produce it.
- **Recipe checks.**
  - `plan.output_fps` must fit `plan.action` and the stream rate (`none`, `ignore_rff`,
    `decimate`, `bob`, and NTSC `ivtc` and `hybrid` at `24000/1001`). A wrong rate is refused when
    the recipe is read, not at the mux after the encode.
  - `plan.sharpen` (not zero) and `plan.letterbox_crop` (true) are refused; both are for version 2.
  - `label` refuses a name that another kept title of the disc already uses.
- **Errors.** Expected failures (an invalid or missing `recipe.json`, an unknown `--title`, an
  unusable name, a short `bench` title or an unknown preset, malformed `lsdvd` or `mkvmerge -J`
  output) print one `error:` line and exit 1, without a traceback. In `run`, one such title is
  `failed` in the summary and the others still run.
- **Encode and mux.**
  - `encode` re-runs only when the script or the x265 settings change: a new track name, language,
    `copy: false` or output name no longer re-encodes.
  - `manifest.json` records `video_sha256`, and `mux` refuses a `video.mkv` that came from another
    script or other x265 settings.
  - A failed encode deletes its partial files and the previous `video.hevc` and `video.mkv`.
  - `mux` re-runs when `source.mkv` changes, and checks that the manifest copy stays inside `out/`;
    a failed `demux` leaves no `source.partial.mkv`.
- **Ingest.**
  - The ddrescue mapfile that `rip_disc.ps1` writes for `X.raw.iso`, `X.map`, is now checked.
  - A disc that is already ingested is recognised from the image's own IFO files before the
    SHA-256, `dvdbackup` and the scrambled-sector scan, so it returns at once.
- **Portability.** The default `--pools` falls back to the CPU count where CPU affinity is
  unavailable. The test suite stays Linux-only.
- **Documentation.** The README, `cadence.md`, `recipe.md`, `usage.md`, `qc.md`,
  `troubleshooting.md` and `install.md` follow the changes above, and a few corrections from the
  documentation review were made. The README now says the tool *aims to* output every frame at the
  rate it was shot at, and `design.md` section 8 is marked as a record of decisions made when the
  sketch was written.

### Fixed

- `rip_disc.ps1` no longer fails gate `keys` on a disc that is not CSS-scrambled: it archives no
  title keys, prints that the disc is unscrambled, and marks the rip complete.
- `rip_disc.ps1` no longer fails gate `last_sector` on a disc whose volume is declared longer than
  its UDF partition: a blank last volume sector passes when it is zero slack after the partition's
  non-zero last sector.

### Known limitations

- **The classifier is calibrated on 7 titles from 5 discs and is unverified on a wider corpus.**
  Two allowances in the decision (up to 5 seconds of interlaced segments on the early exit, up to 10
  seconds of residual segments for hard telecine) were added during implementation.
- Every `mixed` title stops with exit 2 and needs a hand edit of its recipe. There is no
  per-stretch frame rate.
- Credit crawls and other video-made stretches inside a film judder in the output.
- Soft or blocky low-bitrate sources stay soft. There are no cleanup filters yet (the recipe's
  `cleanup` field must be empty).
- PAL is implemented and has never been run on a real disc.
- Reading a disc drive on Linux, and the ISO ingest path, are covered by tests of their checks only,
  not by a real `ddrescue` or `dvdbackup` run in the tests.
- The tier-2 restoration hash has been shown stable across thread counts on synthetic clips only.
- The speed of the `medium` preset has not been measured.
- The test suite does not run on Windows.
