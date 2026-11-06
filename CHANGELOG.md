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
- `dvdup classify --capture-fixture` for making classifier test fixtures from a disc you own, and
  `scripts/capture_analysis.py check` for checking them.
- Documentation: README, install, usage, recipe, cadence, QC, reproducibility, security,
  development, troubleshooting, and the annotated design sketch.
- A test suite of 342 tests (23 integration), run on Linux, and `scripts/check_links.py` for the
  documentation's links.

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
