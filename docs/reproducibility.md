# What "reproducible" means here

The terms used here (telecine, IVTC, combing, 60i) are explained in [cadence.md](cadence.md).

A byte-identical output file is not a realistic goal, and chasing one wastes effort. x265's output
depends on its thread configuration, and on which CPU instructions the machine has. `dvdup`
tunes thread counts per machine, so two correct encodes of the same title can differ in their bytes.
Reproducibility is therefore defined in three tiers, from strongest to weakest, and each says what
you can rely on and how to check it.

## Tier 1: the decisions are identical

The same measurements always give the same recipe. `classify` measures a title once and stores the
results in `titles/<n>/analysis/`; deciding from those tables is a pure function of them and of the
numbers in `thresholds.py`. A recipe contains no timestamps, so two runs of the decision on the same
tables produce a **byte-identical** `recipe.json`. This is a hard requirement, and the tests check it
by running the decision twice on the captured fixtures and comparing.

What it lets you do: change a threshold, run `dvdup classify --verify-only`, and diff the new recipe
against the old one to see exactly what the change did. A classifier that gave different verdicts on
different runs would be a bug, not variance.

What it does not promise: that two *measurements* of the same file are identical down to the last
digit on different machines or tool versions. The tool versions are recorded for that reason
(tier 3).

## Tier 2: the restoration is verifiable, apart from the encoder

The VapourSynth filter graph is deterministic: each output frame is computed from the graph, and
VapourSynth's threading does not change what a frame contains. `dvdup` exploits that. During
`encode`, every byte that `vspipe` hands to x265 passes through a relay that computes a SHA-256 of the
whole stream. That is the **restoration hash**: a fingerprint of the filtered video before the
encoder touches it. It is stored in `manifest.json` as `stream_sha256`, next to `stream_bytes`.

If you run the same recipe again, with the same tools, and get the same `stream_sha256`, the
restoration did not change, even though the encoded file will differ at the byte level. That
separates the part you care about (did the deinterlacing change?) from the part you cannot control
(did the encoder pack its bits the same way?).

The hash is the same whatever the preset, the x265 thread settings, or the VapourSynth thread
count, because none of them changes the frames. So you can re-encode a title at a different preset
and still compare the hashes. To get the hash without encoding, pipe the script yourself:
`vspipe -c y4m titles/<n>/script.vpy - | sha256sum` gives the digest of the same stream (`encode
--dry-run` prints the exact `vspipe` command).

Two things would break tier 2, and the pipeline avoids both:

- **Random seeds.** Anything that uses a random number generator moves the hash on every run. The
  default recipe turns off the only such path in QTempGaussMC (`noise_restore` is 0 in the `basic`
  and `final` stages).
- **GPU filter variants.** OpenCL paths can vary with the driver and device. The recipe pins the
  CPU variant of the scaler used inside QTempGaussMC (`NNEDI3` with `gpu: false`), and no GPU
  filter is used.

**What has been checked.** The hash was identical at one and at four VapourSynth threads for each of
`ivtc`, `bob` and `hybrid` on synthetic clips, in the integration tests. It has **not** yet been
checked on real titles: that is part of the planned corpus run, so treat tier 2 on real content as
expected, not proven.

## Tier 3: the encode is reproducible in provenance

The encoded bytes are not reproducible, but how they were made is recorded. `manifest.json`, written at
the end of `encode`, holds:

| Field | Meaning |
|---|---|
| `dvdup_version` | the `dvdup` version |
| `recipe_sha256` | SHA-256 of `recipe.json` as it was when the video was encoded |
| `stream_sha256`, `stream_bytes` | the restoration hash (tier 2) and its length |
| `frames`, `output_fps` | the frame count and rate of the filtered video |
| `preset`, `pools`, `frame_threads`, `threads` | the settings actually used, including those given on the command line |
| `tool_versions` | the resolved version of `vspipe`, the VapourSynth and vsjetpack packages, `x265` and `mkvmerge` |
| `argv` | the full command lines of `vspipe`, `x265` and `mkvmerge` |
| `encoded_at` | when |

`mux` attaches the manifest inside the finished MKV (as `dvdup-manifest.json`) and writes a copy,
`out/<name>.manifest.json`, so a file carries its own provenance wherever it goes. The same facts
are in each stage's log under `titles/<n>/logs/` and in `pipeline.log`.

This is enough to rebuild a perceptually equivalent file on another machine: the recipe, the tool
versions and the command lines. To judge whether a re-encode is equivalent, compare pictures or
use SSIM and VMAF (`dvdup bench` computes both between presets); never compare checksums.

## The pins

The container is the reproducibility boundary. The base image is pinned by digest. The VapourSynth
packages are pinned by version and hash in `requirements/vapoursynth.txt`, and `uv.lock` pins the
Python dependencies. The apt tools (ffmpeg, x265, mkvtoolnix and the rest) are the versions
that Ubuntu 26.04 ships on the day the image is built, and they are recorded by `dvdup versions` and in
every manifest. The image is rebuilt when you choose to, never automatically.

## Thread settings

Thread settings stay tunable per machine, and that is fine. Do not pin `--pools` or
`--frame-threads` in pursuit of determinism: it would cost real speed for a guarantee that still
would not hold across different CPUs.
