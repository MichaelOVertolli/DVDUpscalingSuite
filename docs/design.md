# DVD → 1080p Restoration Pipeline — Project Plan

> **About this file.** This is the original design sketch (2026-11-02), kept as the provenance
> of the project and annotated with what was measured later. The original wording is struck
> through (~~like this~~) or quoted where it was found wrong, and each correction is a short
> **M0 2026-11-04** note with the measured fact. M0 was the hand run of the chain on eight clips
> from five discs; its numbers are in `research/results/m0-findings.md`. Claims that M0 checked and
> found right are marked **verified**.
>
> For what `dvdup` actually does, read the other documents ([usage.md](usage.md),
> [cadence.md](cadence.md), [recipe.md](recipe.md)); where this sketch and they disagree, they win.
> Three differences to know up front: the command is `dvdup` (the sketch says `pipeline`); in this
> version every `mixed` title stops for a human (the sketch's automatic `hybrid` and 120 fps
> variable-frame-rate options are not built); and the sketch's "Claude Code" working rules (§7)
> moved to [development.md](development.md#working-rules).

A non-AI, cadence-aware, batch DVD restoration pipeline. Disc in, correctly
deinterlaced or inverse-telecined 1080p MKV out, with chapters, all audio tracks,
and subtitles intact.

Read this whole file before writing code. The gotchas are the point of the
document — the happy path here is easy and the failure modes are silent.

## How much to trust this document

~~Nothing here has been run against a real DVD.~~ Claims come from three sources
with very different reliability, and they are *not* marked individually, so
calibrate by category:

> **M0 2026-11-04:** the chain from demux to mux has now been run on real discs (eight clips, five
> discs), which settled the claims marked below. The classifier's thresholds are still unverified on
> a wider corpus: see [cadence.md](cadence.md#thresholds-and-their-validation-status).


- **Verified directly** (2026-11-02, ffmpeg 6.1.1): that `idet` and
  `fieldmatch` run as described and what their output looks like, including
  the duplicate-summary trap; `bwdif` option semantics; that synthetic
  fixtures are useless for stage 4. Where this document contradicts a tool's
  own `--help` on your pinned build, **the tool is right**.
- **Taken from other people's working notes** — reported by practitioners who
  hit them, not reproduced here: the `dvdbackup` `disk`-group and `-n`
  requirements, the `ffms2` frame-rate misdetection, the `vivtc` meson install
  failure, the QTGMC `FPSDivisor` desync, the ~40fps throughput figure. These
  are credible and specific but may be version- or environment-dependent.
- **Design proposals** — the stage breakdown, the recipe schema, the
  reproducibility tiers, the QC checks. These are reasoning, not evidence.
  Change them freely when reality disagrees.

**M0 exists to invalidate things in this document.** Expect it to. When it
does, fix the plan in the same commit as the code.

---

## 1. Goals and non-goals

**Goals**

- Fully scripted: `pipeline run /dev/sr0` → finished MKV, no GUI, no manual clicks
  in the normal case.
- **Correct-by-cadence. Every frame leaves at the rate it was shot at.**
  Film-sourced content at 23.976, video-sourced at 59.94, and for titles that
  genuinely mix the two, both — carried in one 120fps VFR container
  (§5 stage 4) rather than forced into a single rate by dropping or inventing
  frames. The rule is never the *wrong* rate for a given frame; the output
  file's nominal rate is an encoding detail, not the goal.
- **Reproducible decisions, verifiable restoration, non-deterministic encode.**
  See §2a — bit-identical final files are not achievable and are not the
  target.
- Resumable. Every stage writes artifacts to disk; a crash in stage 6 does not
  mean re-ripping the disc.
- Auditable. Every output carries a manifest of tool versions and settings.

**Non-goals**

- AI/ML upscaling (Topaz, ESRGAN, waifu2x, RIFE). Explicitly out of scope.
- Repairing physically damaged discs beyond `ddrescue` retries.
- A GUI. A read-only status page is fine later; no interactive editing.
- Beating a Blu-ray. This is a faithful conversion, not a reimagining.

**Source assumptions**

- Region 1 NTSC, 720×480, 29.97fps stream, 4:3 or 16:9 anamorphic.
- PAL support is a stretch goal. Do not design it out, but do not test for it
  in phase 1.

---

## 2. Architecture

Nine stages (0–8). Each is a separate CLI subcommand, each reads and writes
files on disk, each is independently re-runnable.

```
0. ingest     disc      → work/{disc_id}/disc.iso + VIDEO_TS/ + disc.json
1. probe      VIDEO_TS  → work/{disc_id}/titles.json
2. demux      VIDEO_TS  → work/{disc_id}/titles/{n}/source.mkv  (stream copy)
3. index      source.mkv→ work/{disc_id}/titles/{n}/source.d2v  (OPTIONAL — see §5)
4. classify   source    → work/{disc_id}/titles/{n}/recipe.json
5. filter     recipe    → work/{disc_id}/titles/{n}/script.vpy   (generated)
6. encode     script.vpy→ work/{disc_id}/titles/{n}/video.mkv
7. mux        all       → out/{title_name}.mkv
8. qc         out + src → work/{disc_id}/titles/{n}/qc/report.json + contact sheets
```

Stage 4 is the interesting one. Stages 0–3 and 7 are plumbing. Stage 6 is a
long wait.

### Directory layout

```
work/{disc_id}/
  disc.iso              # archival master, never deleted by the pipeline
  VIDEO_TS/             # dvdbackup -M output, CSS-decrypted; stages 1-2 read this
  disc.json             # label, sha256, rip log, drive, date
  titles.json           # probe output, all titles, incl. rejected ones
  titles/{n}/
    source.mkv          # mpeg2video + ac3 + vobsub + chapters, all stream-copied
    source.d2v          # only if stage 3 was needed
    recipe.json         # the per-title decision record — hand-editable
    script.vpy          # generated from recipe.json
    video.mkv           # encoded video only
    manifest.json       # tool versions + settings for THIS encode (see §3)
    qc/
out/
  {Show} - S01E03 - {Title}.mkv
```

`disc_id` = sha256 of the IFO structure, first 16 hex chars. Stable across rips,
unlike volume labels which are frequently garbage or duplicated.

---

## 2a. What "reproducible" means here

Bit-identical output files are not achievable and chasing them wastes effort.
x265 is not bit-deterministic across differing thread-pool configurations, §5
stage 6 tunes thread counts per machine, and SIMD dispatch differs across CPUs.
So reproducibility is defined in three tiers, strongest first.

**Tier 1 — decisions are deterministic. Hard requirement, enforced by tests.**
Given the same `source.mkv` and the same pipeline version, stage 4 must emit a
**byte-identical `recipe.json`** (excluding timestamps). A classifier that
returns different verdicts on different runs is a bug, not variance. This is
the tier that actually matters: it is what makes the pipeline trustworthy and
what lets you re-run a disc after a fix and diff the result. Test it by
running stage 4 twice in CI against checked-in fixtures and comparing.

**Tier 2 — the restoration is verifiable, independent of the encoder.** The
VapourSynth filter graph *is* deterministic: each frame is computed from the
graph, and VS threading does not change frame content. So hash the filtered
video **before it reaches x265** — run `vspipe --y4m` and record a SHA-256 of
the stream in `manifest.json`. Re-running stage 5 later and getting the same
hash proves the restoration is unchanged, even though the encoded file will
differ. This isolates the part you care about (did the deinterlacing change?)
from the part you can't control (did the encoder pack bits identically?).

Two things break tier 2 and must therefore be pinned or avoided:
- **Grain and dither seeds.** Anything with an RNG (`AddGrain`, some dither
  modes) needs an explicit seed in the recipe, or the hash moves every run.
- **OpenCL filter variants** (`nnedi3cl`, QTGMC's `opencl=True`). GPU paths
  can vary by driver and device. Use CPU variants in the pipeline; reserve
  OpenCL for interactive previewing only.

**Tier 3 — the encode is reproducible in provenance, not in bytes.**
`manifest.json` records every resolved tool version, the full command lines,
the recipe hash and the tier-2 stream hash — enough to reconstruct a
perceptually equivalent file on any machine. QC compares re-encodes against
the recorded output with VMAF/SSIM thresholds, never with checksums.

**Consequence for §5 stage 6:** thread settings stay tunable per machine, and
that is fine. Do not pin `--pools` or `--frame-threads` in pursuit of
determinism — you would trade real throughput for a guarantee that still
wouldn't hold across CPU architectures.

---

## 3. Environment

Everything runs in one pinned container. **This is not optional.** The
VapourSynth Python ecosystem breaks itself regularly — havsfunc has been gutted
in favour of vs-jetpack, and a signature change in `vsdenoise` broke havsfunc's
QTGMC outright at one point. An unpinned environment will produce different
output next month.

- Debian/Ubuntu base, Python 3.12+
- VapourSynth R73 (vs-jetpack requires ≥R69)
- `vsjetpack` — QTGMC now lives here as `QTempGaussMC` in `vsdeinterlace`. It is
  a rewrite with **different parameter names** than the AviSynth/havsfunc version
  in every guide you'll find online. There is an official parameter mapping table
  in the vs-jetpack docs. Consult it; do not guess.
- **`vivtc` has no prebuilt Linux binary in vsrepo** and must be built from
  source (`meson setup builddir --buildtype release && meson compile -C
  builddir`, needs `meson` + `ninja-build`). `meson install` fails with a
  permissions error because it misdetects the Python install prefix — copy
  `builddir/vivtc.so` into the venv's `vapoursynth/plugins/` directory
  instead. Bake this into the Dockerfile so nobody rediscovers it.

> **Superseded (2026-11-02, Unit 0):** the whole VapourSynth stack, `vivtc` included, installs from
> pip wheels pinned by version and hash (`requirements/vapoursynth.txt`), so there is no source
> build and no `vivtc.so` copying. `d2vsource`, `d2vwitch` and the source-build notes are not
> needed: BestSource direct passed (see stage 3).

- VapourSynth plugins: `d2vsource`, `vivtc`, `znedi3`, `mvtools`, `zsmooth`,
  `bestsource`, `fmtconv`, `resize2`
- FFmpeg 7.x built with `--enable-gpl --enable-libdvdnav --enable-libdvdread`
- `libdvdcss2`, `libdvdread`, `libdvdnav`
- `dvdbackup`, `lsdvd`, `ddrescue`, `d2vwitch`
- `x265` (10-bit build), `mkvtoolnix`, `mediainfo`
- Optional: Subtitle Edit CLI (`seconv`, .NET) for VobSub→SRT OCR

Pin exact versions in the Dockerfile. **Record resolved versions per encode, in
`titles/{n}/manifest.json`, not in `disc.json`** — the disc is ripped once but
titles get re-encoded across container rebuilds, so a disc-level version record
goes stale and silently misattributes outputs. `disc.json` holds only what is
true of the rip itself (label, hashes, ddrescue log, drive, date). Emit
`pipeline versions` as a subcommand.

`d2vsource` and `d2vwitch` are listed above but are **only needed if stage 3
turns out to be necessary** (§5). Build the image without them first; add them
if BestSource-direct fails frame-accuracy checks.

---

## 4. The recipe file

This is the contract between the classifier and the encoder, and the thing a
human overrides when the classifier is unsure. Design it first; everything else
hangs off it.

```jsonc
{
  "schema": 1,
  "disc_id": "a1b2c3d4e5f60718",
  "title": 3,
  "source": {
    "resolution": [720, 480],
    "dar": "4:3",              // or "16:9"
    "par": "8:9",              // NTSC: 8:9 for 4:3, 32:27 for 16:9 — both anamorphic
    "stream_fps": "30000/1001",
    "duration_s": 1327.36,
    "field_order": "tff",      // tff | bff | progressive
    "colorimetry": "smpte170m"
  },
  "cadence": {
    // Either a single kind, or — for `mixed` — a "segments" list of
    // {start_frame, end_frame, kind} once segment mapping lands (§5 stage 4).
    "kind": "hard_telecine",   // progressive | soft_telecine | hard_telecine
                               // | interlaced | deinterlaced_telecine
                               // | mixed | ambiguous
    "confidence": 0.97,
    "evidence": {              // field names match §5's reference procedure
      "interlaced_percent": 0.99,
      "repeated_percent": 21.4,
      "field_order_consistency": 0.998,
      "residual_percent": 0.07,
      "residual_segments": [],
      "combed_run_length_histogram": {"1": 12, "2": 3},
      "detected_pattern": "3:2"
    },
    "override": false          // true = a human set this, classifier must not touch
  },
  "plan": {
    "action": "ivtc",          // none | ignore_rff | ivtc | decimate | bob
                               //   | hybrid     one cadence + QTGMC over
                               //                residual_segments
                               //   | segmented  per-range cadences, requires
                               //                cadence.segments
    "output_fps": "24000/1001",// 120000/1001 for the mixed-cadence VFR option
    "letterbox_crop": false,   // distinct from anamorphic handling (§5 stage 5)
    "crop": [0, 0, 2, 2],      // l, r, t, b — must be even on all sides
    "target": [1440, 1080],
    "cleanup": [],             // optional: "dering", "dehalo", "chroma_fix", "dedot"
    "sharpen": 0.0
  },
  "encode": {
    "codec": "x265",
    "crf": 18,
    "preset": "slow",
    "depth": 10
  },
  "tracks": {
    "audio": [
      {"index": 0, "lang": "en", "name": "Stereo",    "default": true,  "copy": true},
      {"index": 1, "lang": "en", "name": "Commentary","default": false, "copy": true}
    ],
    "subtitles": [
      {"index": 0, "lang": "en", "format": "vobsub", "ocr": false}
    ]
  },
  "output_name": "Show - S01E03 - Episode Title"
}
```

Rules:

- The classifier writes `cadence` and proposes `plan`. It never overwrites a
  recipe where `cadence.override == true`.
- `pipeline classify --force` regenerates, but backs up the old recipe first.
- The recipe is the only input to script generation. If a setting matters, it
  belongs here, not hardcoded in the .vpy template.

> **M0 2026-11-04:** the sample above is the sketch's. The default preset is now `medium`, not
> `"slow"` (`slow` measured 2.04 fps at 1080p on the M0 machine, about 27 hours for a feature). The
> real schema, generated from the code, is in [recipe.md](recipe.md).


---

## 5. Stage detail and gotchas

### Stage 0 — ingest

**Proven sequence** (from `ryantate314/dvd-upscaling`, §8 — this path is known
to work end to end on Debian):

```bash
ddrescue /dev/sr0 disk.iso disk.log          # bit-exact, resumable
sudo mount -o loop disk.iso /mnt/dvd
dvdbackup -M -i /mnt/dvd -o <DiskN dir> -n <VOLUME_LABEL>   # CSS-decrypt
```

Stage 2 then reads the decrypted `VIDEO_TS` directory rather than the ISO.
FFmpeg's `dvdvideo` demuxer carries no decryption of its own, so decrypting
first with `dvdbackup -M` is the reliable route rather than relying on
libdvdcss being picked up at demux time.

- **Gotcha: `dvdbackup` needs the `disk` group.** Even with `-i` pointed at a
  mounted path, libdvdread resolves back to the underlying loop device
  (`/dev/loopN`, `root:disk`, mode 660) for CSS authentication. Without
  membership you get `Could not open /dev/loopN with libdvdcss`. Fix once with
  `sudo usermod -aG disk $USER`, then log out and back in.
- **Gotcha: `-n <name>` is required** when reading from a mounted image rather
  than a real optical drive, or dvdbackup refuses with "You must provide a
  title name...". Use the ISO's own volume label.
- **Gotcha: `dvdbackup -M` nests its output** in a folder named after `-n`
  (`VOLUME_LABEL/VIDEO_TS/`) rather than dropping `VIDEO_TS/` into `-o`
  directly. Normalize the path afterward.
- **Useful: read the ISO9660 volume label without mounting** —
  `dd if=disk.iso bs=1 skip=32808 count=32` prints e.g. `SHOW_S1D3`. Good
  for identifying stray ISOs and for the human-readable half of `disc.json`
  (the IFO hash stays the stable `disc_id`).
- **Gotcha: tried and failed, don't retry.** `ffmpeg -i VTS_01_0.IFO` directly
  (unsupported format); `vobcopy` (CSS/loop-device failures); concatenating
  all VOBs into one blob and cutting by timestamp (unnecessary — DVD title
  structure already separates episodes).
- **Gotcha: read errors.** Used discs from a second-hand shop will have them. Use
  `ddrescue` with a mapfile and multiple passes, and *record the unrecovered byte
  count in `disc.json`*. A 4KB hole becomes one glitched frame you'll spend an
  hour hunting later if it isn't logged.
- **Gotcha: never delete the ISO automatically.** Re-ripping is the most expensive
  step. Disk is cheaper than your time. Add an explicit `pipeline prune` command
  that a human runs.
- **Legal note for the repo README:** in Canada, the Copyright Act's
  anti-circumvention provisions (s. 41.1) apply, and the personal format-shifting
  exception (s. 29.22) explicitly doesn't cover copies made by circumventing a TPM.
  Not legal advice, but don't publish this tool as "rip your rentals."

### Stage 1 — probe

`lsdvd -Oy` plus `ffprobe` on candidate titles. Emit **all** titles with a
`rejected_reason` field rather than silently dropping them.

- **Gotcha: 99-title protection.** Some discs present dozens of near-identical
  titles to confuse rippers. Dedupe by (duration ±1s, cell count, size) and keep
  the one with the most chapters and sane cell structure. Log the rejects.
- **Gotcha: title 1 is not the movie.** FFmpeg's demuxer defaults to title 1 and
  the docs say outright that this works for many discs but should be checked
  manually because many discs are authored strangely or with invalid headers.
  Never trust the default.
- **Gotcha: play-all titles.** TV discs often have both individual episode titles
  and one long play-all title containing the same cells. Prefer the individual
  titles; detect the play-all by duration ≈ sum of the others.
- **Gotcha: episode ordering.** Title number order ≠ broadcast order, and is
  sometimes not even disc menu order. Requires human confirmation for TV. Build
  `pipeline label` as an interactive step that writes `output_name` and stop
  pretending it can be fully automatic.
- **Gotcha: multi-angle titles.** Rare but they exist; `-angle` defaults to 1.
  Flag titles with >1 angle for manual review.

### Stage 2 — demux

```
ffmpeg -f dvdvideo -title N -preindex 1 -i work/{id}/VIDEO_TS/.. \
       -map 0 -c copy -map_chapters 0 \
       work/{id}/titles/N/source.mkv
```

Note the input is the **directory containing** `VIDEO_TS`, not `VIDEO_TS`
itself, and not the ISO — stage 0 has already decrypted to `VIDEO_TS/`, so no
CSS handling is needed at this point.

This one command replaces DVD Decrypter + DVDVob2Mpg + the MKVToolNix chapter
hack from the tutorial. ~~It's a full-service demuxer~~ It's a nearly full-service demuxer: chapters, subtitles with
their palettes, and language metadata, using libdvdread for structure and
libdvdnav for playback, accepting block devices, ISOs or directory structures.

> **M0 2026-11-04 (correction 3):** the command **fails on LPCM audio.** `pcm_dvd` has no
> Matroska mapping in ffmpeg 8.0.1 (`No wav codec tag found for codec pcm_dvd`, then `Could not
> write header`). Palettes, chapters and languages did come through. `dvdup` repacks a `pcm_dvd`
> track losslessly into `pcm_s16le` or `pcm_s24le` and proves it with a decoded-audio md5 (see
> [troubleshooting.md](troubleshooting.md#demux-lpcm-audio)).


- **Gotcha: no decryption in FFmpeg itself.** The demuxer ships no decryption
  code of any kind. This is *why* stage 0 decrypts with `dvdbackup -M` first
  rather than pointing the demuxer at the raw ISO and hoping libdvdcss is
  picked up. If demux produces garbage, check that stage 0's `VIDEO_TS` is
  actually decrypted before suspecting the demuxer.
- **Gotcha: `trim`.** Defaults to on and skips sub-second padding cells at the
  start. Usually right — those cells are player-buffering junk — but it can clip
  real content on oddly authored discs. If output duration disagrees with
  `lsdvd`, retry with `-trim 0`.

> **M0 2026-11-04 (correction 4):** on NTSC, `lsdvd` and the demuxed stream *always* disagree by
> 0.1%, because `lsdvd` counts time at 30 frames per second rather than 30000/1001: 8.1 s on a
> 136-minute title (8173.3 s against 8181.39 s). `dvdup` multiplies `lsdvd`'s NTSC lengths by
> 1001/1000 before comparing, and only then retries with `-trim 0`; against the raw figure, every
> NTSC title over about 8 minutes 20 seconds would fail a 0.5-s tolerance.

- **Gotcha: `preindex`.** Enables a 2-pass read for accurate chapter marks.
  Slower, and it is in the command above deliberately — you're going to spend
  hours encoding anyway.
- **Gotcha: stream copy only.** ~~Never transcode at this stage.~~ `source.mkv` is a
  lossless container swap and should be treated as the working master.

> **M0 2026-11-04 (correction 3):** the rule is "audio samples are never altered", not "stream copy
> only": the lossless LPCM repack above is the one exception, and it is checked. No lossy or
> compressing audio codec is used anywhere.

- **Gotcha: VobSub palettes** live in the DVD's IFO, not the subtitle stream. If
  subs come out as neon garbage, the palette didn't survive. Verify visually on
  the first disc.

> **M0 2026-11-04, verified:** the palette survives demux and mux byte for byte, and the colours
> render correctly. (The subtitle *size* does not survive: see stage 7.)


### Stage 3 — index

> **This stage may not be needed.** `ryantate314/dvd-upscaling` (§8) skips D2V
> indexing entirely and runs `core.bs.VideoSource` (BestSource) straight on the
> demuxed MKV from stage 2, with VFM/VDecimate downstream, successfully. That
> removes `d2vwitch`, the absolute-path problem, and a build dependency.
> **Try BestSource-direct first; only fall back to D2V if frame accuracy
> actually fails.** Verify by comparing frame counts and spot-checking
> timestamps against the source.
>
> If you do use a generic source filter: **`ffms2` mis-detects the frame rate
> on DVD-sourced MKVs** — reports an average like 24.88fps instead of the
> correct 30000/1001 CFR, while giving the same frame count. Use BestSource.

> **M0 2026-11-04, verified:** BestSource direct passes, and there is no index stage. On a
> 136-minute soft-telecined title, `rff=False` returns exactly the coded frames (196,158, equal to
> ffprobe's count) with timestamps equal to ffprobe's to 0.0 ms, and the coded frames stay on the
> 23.976 grid with no drift. One surprise: BestSource reports 30000/1001 for `rff=False` too, so the
> output rate comes from the recipe.


`d2vwitch --output source.d2v` over the demuxed MPEG-2 elementary stream.
`d2vsource` gives frame-accurate access that generic source filters don't.

- **Gotcha: absolute paths.** D2V files embed the full path to their source. Moving
  the work directory invalidates them. Either regenerate on every run or store
  paths relative and rewrite on load.
- **Gotcha: `rff` defaults to True** in `d2vsource`, which applies the repeat-field
  flags and hands you a 29.97 interlaced clip. For soft-telecined material you
  want `rff=False` to get the native 23.976 progressive frames back. This is the
  single highest-value line in the whole project. Make it recipe-driven.

### Stage 4 — classify (the core of the project)

**The procedure to implement is "Reference decision procedure" below.** The
taxonomy table immediately following is the *vocabulary* — the set of outcomes
the classifier can emit and what each means. It is not a second algorithm, and
the container-flag method it was originally built around (aggregating
`interlaced_frame` / `repeat_pict` from `ffprobe -show_frames`) was **replaced**
because flags describe what the authoring tool claimed, not what the pixels do.
`ffprobe` flags remain useful as a cheap prior and as `evidence`, never as the
decision.

### Outcome taxonomy

| Signal | Classification | `plan.action` | Output fps |
|---|---|---|---|
| ~0% interlaced flags, no RFF | `progressive` | `none` | 23.976 or 29.97 |
| High RFF, progressive frames | `soft_telecine` | `ignore_rff` | 23.976 |
| Interlaced flags, 3:2 field pattern | `hard_telecine` | `ivtc` | 23.976 |
| Interlaced flags, no repeating pattern | `interlaced` | `bob` | 59.94 |
| ~~**No interlacing, but 2 duplicate frames in every 5**~~ **No interlacing, but 1 duplicate frame in every 5** | **`deinterlaced_telecine`** | **`decimate`** | **23.976** |
| Sections disagree, video-sourced share small | `mixed` | `segmented` | 23.976 |
| Sections disagree, video-sourced share significant | `mixed` | `segmented` | 120000/1001 VFR |
| Measurements contradict each other | `ambiguous` | stop and ask | — |

> **2026-11-06 (decision D19):** neither `mixed` row is automatic in this version. Every `mixed`
> title gets `plan.action: manual` and exit 2; `segmented` and the 120 fps variable-frame-rate
> output are not built (the recipe rejects `segmented`, naming v2). A person may set `hybrid` or
> `bob` by hand with `cadence.override: true`. See [cadence.md](cadence.md#mixed-titles).


That fifth row is **improperly deinterlaced hard telecine**: someone deinterlaced
a telecined master at authoring time, leaving progressive 30fps with a baked-in
duplicate-frame stutter. It appears on professionally produced DVDs. No
interlacing detector will flag it — every frame is progressive — so you must
test for duplicate-frame periodicity separately (`mpdecimate` statistics, or
frame-difference metrics looking for a 5-frame period). Recovery is decimation
only; the lost field information is gone for good, so the result is good but
not as good as IVTC on the original would have been.

> **M0 2026-11-04 (correction 1):** it is **one** duplicate in every five, not two: converting 30 frames
> per second to 24 removes six a second. On a real title of this kind, `VDecimate` (cycle 5) dropped
> 1,080 of 5,396 frames, a clear duplicate in 78.6% of cycles, and a follow-up per-frame check of
> the output found no skipped motion steps. The implemented test counts windows of five frames that
> hold exactly one near-duplicate; its cut-off is 0.30, not the 0.8 of the sketch's survey, because
> the real title scores 0.607 under the neighbour-relative near-duplicate rule
> ([cadence.md](cadence.md#the-duplicate-test)). A second shape of progressive title exists:
> 14.985 fps content doubled to 29.97 repeats every other frame (about 48.7% of frames on the
> captured title). It is passed through at 29.97 and is not decimated.


**`mixed` is a processing path, not a failure.** It is distinct from
`ambiguous`: `mixed` means the measurements are *confident and disagree across
the timeline* — this part is film, that part is video — which is a describable
fact about the title. `ambiguous` means the measurements are inconclusive or
self-contradictory and no description is trustworthy. Only `ambiguous` stops.

For `mixed`, the choice between the two output rows above is **the proportion
and nature of the video-sourced segments**, which the `residual_segments` and
`combed_run_length_histogram` evidence already gives you:

- **Video-sourced share below ~5% and confined to titles/credits** → decimate
  those segments to 23.976 along with everything else. Nobody notices dropped
  frames in a title card, and a single-rate 23.976 file plays everywhere.
- **Video-sourced share above that, or falling on effects shots mid-episode**
  → 120fps VFR, preserving both cadences exactly. This is the case the era
  prior below predicts for 1980–2005 US TV with opticals.

Make the threshold a config value, default it conservatively, and **put the
chosen rate and the reason in the recipe** so the decision is visible. Flag
120fps outputs clearly in `output_name` or a tag — they need a 120Hz-capable
display and are not a safe default for every player.

> **2026-11-06 (decision D19):** the video-sourced-share threshold between `hybrid` and
> variable frame rate is not implemented. The share is reported as `video_sourced_percent` in the
> recipe's evidence for the person who decides.


**Era prior, useful for triage:** pre-1980s TV is nearly always telecined;
post-2005 is usually soft telecine; **1980–2005 is the mixed-methods zone**,
because material was shot on one format, edited on another, and spliced back
together. Animation is the worst case in any era. Sort the collection by era
and expect `mixed` to cluster in that band.

### Reference decision procedure

A working two-pass design, extracted from `dvd-fieldfix` (§8) and restated here
so no upstream source is needed. Thresholds are that project's empirical
values — treat them as starting points to validate against your own corpus,
not as gospel.

> **Smoke-tested 2026-11-02 on ffmpeg 6.1.1.** Both passes run and produce the
> described output. **The thresholds did not validate** — see "Validation
> status" at the end of this section before trusting any number below.

**Pass 1 — measure with `idet`, per frame.** Run ffmpeg with
`-vf "idet,metadata=mode=print:key=lavfi.idet.multiple.current_frame"`.
The `metadata` filter emits a **per-frame classification line**, so you get a
timeline rather than only the end-of-run summary. Bin those per-frame verdicts
into 1-second buckets; a bucket that is ≥50% interlaced marks an interlaced
segment, and adjacent marked buckets merge into one. Also capture the summary
lines for multi-frame totals (TFF / BFF / progressive / undetermined) and
repeated-field counts.

Derive three statistics:
- `interlaced_percent` = (tff + bff) / total frames
- `repeated_percent` = (repeated_top + repeated_bottom) / all repeat observations
- `field_order_consistency` = max(tff, bff) / (tff + bff)

**Early exits, before any second pass:**
- `interlaced_percent ≤ 1%` **and** no interlaced segments → **progressive**,
  stream-copy it, do nothing else.
- Combing present but field order inconclusive (tff == bff == 0) → **ambiguous**,
  stop and ask.
- `field_order_consistency < 0.85` → **ambiguous**, stop and ask. This is the
  "field order flips mid-title" case caught cheaply.

**Pass 2 — verify by attempting the fix.** Run
`fieldmatch=order=<tff|bff>:mode=pc_n:combmatch=full` and count frames ffmpeg
reports as still interlaced, recording each frame number. Convert that to
`residual_percent`, and bin the residual frames into 1-second buckets: a bucket
≥20% residual is a genuine interlaced insert. Merge buckets separated by ≤1s,
pad each resulting segment by 0.5s on both sides. **One-second bins are fine
enough to catch short video-sourced inserts without flipping ten seconds of
clean film to QTGMC.**

> **Implemented differently (decision D4):** pass 2 is run with VapourSynth, not ffmpeg's
> `fieldmatch`: `vivtc.VFM` then `vivtc.VDecimate` in dry-run mode, with the per-frame results
> written to a table. The `idet` pass is as described. The same 1-second bucket rules apply.


**Classify on the residual:**

| Condition | Verdict | Output |
|---|---|---|
| residual ≤1%, NTSC, no residual segments, **repeated_percent between 12% and 30%** | stable 3:2 | IVTC → 23.976 |
| residual ≤1%, PAL | 2:2 | field match → 25 |
| residual <20%, PAL, residual segments present | hybrid PAL | 25p body + QTGMC on the 50i segments → 50p |
| residual ≥20% | true interlaced | QTGMC → 59.94 (or 50) |
| **anything else** | **ambiguous — stop** | — |

That last row is the important one. A residual between 1% and 20% on NTSC
falls between "safe to field match" and "safe to bob", and the correct action
is to refuse rather than guess. Hybrid NTSC in particular gets an explicit
stop-for-review rather than a damaged 3:2/59.94i compromise.

**Why this beats the flag-parsing approach:** it measures the source rather
than trusting container metadata, and pass 2 checks pass 1's own answer by
attempting the repair and counting what's left. Note that the PAL hybrid path
is well developed here and the NTSC hybrid path deliberately is not — for a
Region 1 collection, NTSC hybrid is exactly where your segment-mapping work
(below) adds value.

**Two gaps to close yourself.** This procedure came from a PAL-leaning project
and does not cover two rows of the taxonomy above:
- **`deinterlaced_telecine`** — invisible to both passes, since every frame is
  progressive and nothing is combed. Add a third check for duplicate-frame
  periodicity (`mpdecimate` statistics or a 5-frame-period frame-difference
  test) on any title that exits early as `progressive` at 29.97fps. A title
  that is genuinely progressive 29.97 and one that is a botched telecine look
  identical to `idet`.
- **`soft_telecine`** — pass 1 sees progressive frames and exits early, which
  is *correct* but loses the distinction. Check `repeat_pict` from `ffprobe`
  on early-exit titles: present means soft telecine, so decode with
  `rff=False` and label the output 23.976 rather than copying 29.97.

**Tool note, not an inconsistency:** this stage uses **ffmpeg's `fieldmatch`**
for measurement, while stage 5 uses **VapourSynth's `vivtc.VFM`/`VDecimate`**
for the actual filtering. Two implementations of the same idea, chosen because
measurement wants a cheap one-pass ffmpeg run and filtering wants to live in
the VapourSynth graph. Expect their residual counts to differ by a little;
validate the thresholds above against `vivtc`'s output during M2 rather than
assuming they transfer exactly.

> **M0 2026-11-04 (correction 6):** they differ by a lot, not "a little". On a 60i credit crawl,
> VFM found 0 combed frames in 6,295 where ffmpeg's `fieldmatch,decimate,idet` measured 37 to 45% in
> the same windows; on a broken-cadence film body, VFM found 0 to 0.8% per 20-second window
> and ffmpeg about 1 to 9%. They agree only on pure 60i. So no threshold from the ffmpeg survey
> transfers: every threshold in `dvdup` is set against VFM's numbers.


### Validation status — read before implementing

Smoke-tested 2026-11-02 against ffmpeg 6.1.1 using synthetic clips. Both
commands run and emit the documented output, **but no threshold validated**.
Treat every number in this section as unverified until M2 checks it against
real discs.

> **Status, 2026-11-06:** the numbers have since been fitted to seven captured, hand-labelled
> titles from five discs, with two allowances added during implementation. They remain unverified
> on a wider corpus: see [cadence.md](cadence.md#thresholds-and-their-validation-status).


**Parsing gotcha, confirmed, and it is a trap.** `idet` emits its summary
block **twice**: once with all counters at zero, then once with real values.
The zeroed block appears *first* in the stream. Any parser that takes the
first match — `grep -m1`, `sed -n 1,1p`, head-style line addressing — reads
all zeros and silently classifies everything as progressive. **Take the last
summary block.** A scanning parser that overwrites its accumulator on each
match gets this right by accident; a line-positional one does not. This is
very likely the same shape of problem as the one noted for a surveyed project in
§8.

**Synthetic fixtures do not work for this stage.** Two attempts, both useless:

| Fixture | Result on *progressive* control | Result on *telecined* clip |
|---|---|---|
| `testsrc2` (high synthetic detail) | 84% "interlaced", consistency 0.57 | residual 1.3%, repeated 40% |
| flat background + moving box | 100% `Undetermined`, no signal | 100% `Undetermined`, no signal |

High-frequency synthetic detail makes `idet` report massive false combing on
genuinely progressive frames; flat low-detail content gives it nothing to
measure and everything comes back `Undetermined`. Real DVD content sits
between these extremes, and neither synthetic case approximates it.

Three consequences:

1. **Build the M2 corpus from real discs only.** Rip ten titles you have
   hand-labelled and check them in as *measurement fixtures* — the captured
   `idet`/`fieldmatch` output as text, not the video. Those fixtures are small,
   redistributable, and are what the classifier's unit tests run against.
   (This supersedes §7's advice to generate synthetic test clips, which is
   fine for stages 5–7 plumbing but actively misleading for stage 4.)
2. **The published thresholds are suspect on both ends.** The telecined
   fixture produced 1.3% residual (above the ≤1% "stable 3:2" bound) and 40%
   repeated fields (outside the 12–30% window), so a textbook 3:2 clip
   classified as `ambiguous`. That may be a fixture artifact, but it may also
   mean the thresholds came from PAL 2:2 material and do not transfer to NTSC
   3:2. **Re-derive them from your own labelled corpus rather than adopting
   them.**
3. **`idet` false-positives on grain.** The high-detail failure predicts that
   grainy film will push genuinely progressive titles toward `ambiguous`. One
   encouraging note: in that test the `field_order_consistency < 0.85` guard
   fired and refused to guess, which is the designed behaviour working. Expect
   a higher `ambiguous` rate than feels comfortable, and resist the urge to
   loosen the guard — consider denoising a *copy* for analysis only.

- **Gotcha: sample the whole title.** Opening credits, closing credits and
  commercial bumpers are frequently a different cadence than the body. Scanning
  the first 1000 frames will confidently give you the wrong answer on a
  meaningful fraction of discs.
- **Gotcha: distinguishing hybrid source from matching failure.** Both leave
  residual combing after VFM/VDecimate. The tell is the *distribution*:
  field-matching failures leave isolated single combed frames; genuine
  video-originated segments mixed into film material leave **clustered runs of
  several consecutive combed frames**. Measure run-length, not just the
  percentage. (Observed by the survey's source project on a 1990s US TV series, where live action is film but
  opticals/VFX shots are video-originated throughout — ~10% residual in
  clustered runs. This is the common case for 80s/90s US TV with effects.)
  Put both `combed_frame_ratio` and `combed_run_length_histogram` in
  `evidence`.
- **Gotcha: `mixed` is common,** especially on anime and on shows with
  video-shot titles over film episodes. Don't paper over it — set
  `confidence` low, refuse to auto-encode, and require a human to pick.
  **Phase 2 is segment mapping** (method recorded in §8, nothing to read):
  divide the title into ~0.5s windows, run `idet` on each, find the frame
  numbers where cadence changes, emit a segment map, then process each segment
  with its own method and rejoin. That turns `mixed` from "ask a human" into
  "a recipe with per-range entries" — the `cadence.segments` list in §4.
  Cut all segments in a single pass; re-seeking from frame 0 per segment is
  why a surveyed project (§8) takes 3–4 hours per hour of video.
- **Gotcha: the frame-rate collision in mixed titles.** De-telecined film
  (23.976) and deinterlaced video (29.97/59.94) in the same title cannot be
  unified without dropping or inventing frames — removing the telecine removed
  the original solution to the rate mismatch. There is a third option besides
  those two: **output at 120fps as VFR**, which divides evenly by 24, 30 and
  60. Show each 23.976 frame 5× and each 29.97 frame 4×, no interpolation, and
  both sections keep their true cadence. As *variable* frame rate the file
  does not grow 5× and a downstream upscaler does not process 5× the frames.
  Costs a 120Hz-capable display. Worth offering as a recipe option
  (`plan.output_fps: "120000/1001"`) for titles where the video-sourced
  sections are effects shots you can't afford to decimate.

> **2026-11-06 (decision D19):** the 120 fps variable-frame-rate output is not in this version; see
> the note at the taxonomy table. **M0 2026-11-04** also found a related limit that this section
> does not mention: 60i content inside a title that is output at 23.976 judders (credit crawls, title
> cards, video inserts); see [cadence.md](cadence.md#60i-inside-film-titles).

- **Gotcha: field order can flip mid-title** on badly authored discs. Detect
  and flag; don't average it away.
- **Gotcha: this is where a wrong answer is silent.** A hard-telecined film run
  through a 60fps bob looks *fine* on a phone and is visibly wrong on a TV. The
  QC stage exists mainly to catch this.

### Stage 5 — filter

Generate `script.vpy` from a Jinja template + `recipe.json`. Generated scripts
are committed to the work dir so you can diff them and run them by hand.

Order of operations, and it matters:

1. Source via `core.bs.VideoSource` (or `d2vsource` with `rff` per recipe —
   see stage 3).
2. Cadence handling, branching on `plan.action`:
   `none` → nothing; `ignore_rff` → source-level, already done in step 1;
   `ivtc` → `vivtc.VFM` + `VDecimate` with the conditional QTGMC fallback
   below; `decimate` → `VDecimate` alone (no field matching — there are no
   fields left to match); `bob` → `QTempGaussMC` at field rate;
   `hybrid` → field-matched body with QTGMC substituted over the recipe's
   `residual_segments`, one output rate;
   `segmented` → each range in `cadence.segments` handled by its own method,
   then joined. If `plan.output_fps` is `120000/1001`, emit VFR: repeat each
   23.976 frame 5× and each 29.97 frame 4× via timestamps, **not** by
   duplicating frames into the stream — duplicated frames inflate the file and
   cost real encode time, repeated timestamps cost nothing.
3. Crop (post-deinterlace, so the deinterlacer sees real edge data).
4. Bit depth to 16-bit integer for filtering.
5. Optional cleanup.
6. Resize to target.
7. Dither to output depth.

- **Gotcha: the `FrameEval` + QTGMC desync trap.** For `ivtc` sources, the
  right pattern is conditional: IVTC the whole clip, then `FrameEval` on the
  `_Combed` frame prop to substitute QTGMC output *only* for still-combed
  frames. **QTGMC's default `FPSDivisor=1` bobs to double frame rate**, so the
  deinterlaced branch has ~2× the frames of the IVTC'd branch and every frame
  index silently points somewhere else entirely — a combed frame near index
  27601 pulls in a completely different scene from around source frame 13800.
  `FPSDivisor=2` is **mandatory** in this pattern. This produces no error and
  no visible artifact at the substitution point; it just quietly splices the
  wrong scene in. Assert `len(deinterlaced) == len(ivtced)` in the generated
  script.
- **Gotcha: chroma is interlaced too.** MPEG-2 4:2:0 on an interlaced DVD has
  field-based vertical chroma siting. Any format conversion or resize *before*
  deinterlacing must be told the clip is interlaced (`interlaced=True`,
  `chromaloc_in_s="left"`), or you'll get chroma that bleeds across fields. The
  simplest safe rule: don't touch chroma until after step 2.

> **M0 2026-11-04, verified, with one rule added:** don't touch chroma before the cadence step: followed,
> and the shapes look right. The new rule is that `std.SetFieldBased(clip, 0)` must come after the
> cadence step and before any resize. A progressive-content clip that was coded as interlaced
> MPEG-2 carries `_FieldBased = 2`, and the resizer would then scale it field by field.

- **Gotcha: anamorphic.** 720×480 is not 4:3. NTSC PAR is 8:9 (4:3) or 32:27
  (16:9). Target 1440×1080 for 4:3 and 1920×1080 for 16:9 — both are square-pixel
  1080-line frames. Don't emit 1920×1080 for a 4:3 source with black bars baked
  in; let the container's display aspect do the work.

> **M0 2026-11-04, verified:** done this way from the stream's pixel aspect ratio (8:9 gives
> 1440×1080, 32:27 gives 1920×1080), and the shapes were correct on screen. The crop-after-deinterlace
> order was followed too.

- **Gotcha: crop must be even** on all sides for 4:2:0, and cropping changes the
  aspect. Recompute target dimensions after cropping, don't hardcode.
- **Gotcha: letterboxing.** Many 4:3 discs contain letterboxed widescreen content.
  Cropping the bars and resizing to 1920×1080 is legitimate but is a different
  decision than the anamorphic one. Put it in the recipe as an explicit flag,
  default off.
- **Gotcha: `QTempGaussMC` parameter names differ from every guide online.**
  `Preset="Slower"`, `InputType=0`, `Lossless=2`, `SourceMatch=3` are havsfunc
  names. Look up the mapping. Do not translate by vibes.
- **Gotcha: the resizer barely matters** compared to steps 1–2. nnedi3 doubling
  then downsampling helps line art; on live action, Spline36 is within spitting
  distance. Don't spend a week on this. Make it a recipe field and move on.
- **Gotcha: sharpening.** The tutorial's `Sharpen(0.016)` is nearly a no-op and
  fine. Anything stronger amplifies MPEG-2 ringing. Default 0.

### Stage 6 — encode

`vspipe --y4m script.vpy - | x265 --y4m --input - ...`

- **Gotcha: colour tagging.** DVD is BT.601 (`smpte170m` primaries/matrix). If you
  don't explicitly tag the output, players will guess BT.709 because it's HD, and
  colours shift. Either keep 601 and tag it, or convert the matrix to 709 and tag
  that — pick one, put it in the recipe, and never let a tool infer it.
- **Gotcha: threading.** VapourSynth's thread pool and x265's threads compete.
  `core.num_threads` plus x265 `--pools` needs tuning per machine. Expose both;
  don't hardcode 14 like the tutorial does.

> **M0 2026-11-04 (correction 7):** true, but understated. In a container, with no `--pools`, x265
> allocates no thread pool at all (`No thread pool allocated, --wpp disabled`): 1.12 fps at
> preset slow, against 2.04 fps with `--pools 7`. So `pools` cannot default to unset. `dvdup`
> always passes `--pools`, from the recipe or the number of CPUs the container can use
> ([usage.md](usage.md#encode)).

- **Gotcha: memory.** `QTempGaussMC` at high presets with a big frame cache will
  happily consume tens of GB. Set `core.max_cache_size` explicitly.
- **Gotcha: preset economics.** The tutorial's highest-quality QTGMC settings
  (havsfunc's `Slower` + `Lossless=2` + `SourceMatch=3`; translate to
  `QTempGaussMC` names per stage 5) are the far end of diminishing returns and
  are what makes it take 2 hours per 25-minute episode. Build a
  `pipeline bench` command that encodes the same 60-second segment at several
  presets and reports SSIM/VMAF against the highest setting plus wall-clock.
  **Sample the bench segment from a random offset**, not a fixed one — a fixed
  offset lands on credits, which are atypical content and often a different
  cadence. Choose from data.

> **2026-11-05 (decision D17):** the default preset is `medium`; `--preset` overrides it for one run.
> Measured speeds are in [usage.md](usage.md#encode).

- **Gotcha: audio is not encoded here.** Video only. AC3 is copied through at
  mux time, untouched, forever.

### Stage 7 — mux

`mkvmerge` with video from stage 6, audio + subtitles + chapters from
`source.mkv`.

- **Gotcha: audio sync.** The tutorial author reports unexplained slight sync
  drift. ~~The likely cause is soft-telecine/VFR titles where the video's frame
  count changes relative to the audio.~~ Guard against it: assert that
  `output_duration` and `source.duration_s` agree within 100ms, and fail the
  build if not.

> **M0 2026-11-04 (correction 5):** that hypothesis did not hold. With `rff=False` and a constant
> 24000/1001 rate, a 136-minute title stays on the frame grid to within 0.4 ms at every 10-minute
> mark, so there is no drift. The error M0 did measure was a **constant start offset**: the
> encoded video starts at time 0, while the source's first frame often does not (106 ms and
> 67 ms were seen), so a plain mux puts the video that much early or late. `dvdup` passes
> `--sync` with the time of the source's first *decoded* frame (never ffprobe's `start_time`, which
> was 67 ms wrong on an open-GOP title), and checks the result to 1 ms. The 100-ms guard above
> stays, but it does not catch this fault: it passes a 67-ms offset outright, and QC's audio
> comparison cannot see it either, because the audio is copied.

- **Gotcha: track flags.** Exactly one default audio track, everything else
  `--default-track-flag 0`. Set `--language`, `--track-name`, and the forced flag
  on forced-subtitle tracks. All recipe-driven.
- **Gotcha: subtitle resolution.** ~~VobSub bitmaps are authored for 720×480 and
  carry their own display size. They scale fine at playback; you generally don't
  need to re-render them.~~ Only OCR to SRT if the recipe asks for it, and treat OCR
  output as needing human proofing — never ship unreviewed OCR.

> **M0 2026-11-04 (correction 2):** after `ffmpeg -f dvdvideo … -c copy` to Matroska, the VobSub
> track carries **no** display size: the codec-private data has a `palette:` line and no `size:`
> line. On a 1080p video a player with no 720×480 canvas draws the bitmap unscaled, small and in
> the upper left (seen). `dvdup` extracts each track, adds `size: 720x480` after the header line, and
> muxes it back. Re-rendering is still not needed. (Palettes and event timing are unchanged.)

- **Gotcha: don't let mkvmerge generate chapters.** They already exist.
- **Gotcha: VFR and chapters.** For `segmented` 120fps outputs, chapter marks
  and subtitle timings are in wall-clock time and must stay there — they are
  unaffected by the frame-rate change, but any code path that converts them
  via a single assumed fps will corrupt them. Keep timestamps in milliseconds
  end to end; never round-trip through a frame number on a VFR title.

### Stage 8 — QC

Automated pipelines fail silently. This stage is what makes the project
trustworthy.

- Duration delta source vs output (hard fail >100ms).

> **M0 2026-11-04:** the frame count comes from counted packets, not `nb_frames` or
> `r_frame_rate` (ffprobe guessed 19001/317 for a 59.94 output). `dvdup` also adds a
> `video_start_offset` check and a `sixty_i_decimated` warning; see [qc.md](qc.md).

- Expected frame count from cadence math vs actual (hard fail on mismatch).
  **For `segmented` VFR outputs, count distinct frames, not presentation
  timestamps** — a 120fps VFR title has ~4–5× more timestamps than frames, and
  a naive `nb_frames` check will fail a correct file. Validate instead that
  each segment's distinct-frame count matches its source range at that
  segment's own rate, and that total presentation duration still matches the
  source within the 100ms tolerance below.
- For `segmented` outputs, verify every segment boundary: sample the frames on
  each side of each cut and confirm no duplicate or dropped frame at the join.
  Boundaries are where segmented processing fails, and a single-frame error
  there is invisible in a contact sheet.
- Audio drift: correlate audio at the start and end of the title.
- Residual combing detector on the *output*. **Not a zero-tolerance test** —
  stage 4 accepts up to 1% residual on an `ivtc` title and the conditional
  QTGMC pass is supposed to clean it. The failure signal is combing
  *above what the recipe predicted*: compare measured output combing against
  `evidence.residual_percent` and fail if it is materially worse, or if any
  combing survives in a `progressive` or `soft_telecine` output, where the
  answer genuinely should be zero.
- Contact sheet: 12 frames spread across the title, plus a side-by-side against
  a naive upscale of the source at the same timestamps.
- Write `report.json`, exit non-zero on any hard fail.

---

## 6. Milestones

- **M-1 — done (2026-11-02).** Prior-art survey complete, findings extracted
  into §3–§5, decision recorded in §8: reimplement rather than fork, per §6a.
  Clones deleted. **No upstream source needs reading to start M0.**
- **M0 — one title by hand.** No pipeline. Rip one disc, write one .vpy manually,
  encode, mux, watch it end to end on a TV. Establishes ground truth. Do not skip.
- **M1 — stages 0–3.** Disc to `source.mkv` + `.d2v`, fully scripted, with
  `titles.json`. No filtering yet.
- **M2 — classifier.** Stage 4 only, run against a corpus of ≥10 discs spanning
  film, video, and animation. Hand-label them first; measure the classifier's
  accuracy against your labels. This is a testable component — treat it like one.
  **Success is not "classifies everything."** Success is: high accuracy on the
  four clean classes, and correctly routing `mixed` to a human rather than
  guessing. A classifier that confidently mislabels mixed-cadence material is
  worse than one that abstains.
- **M3 — stages 5–7.** Recipe-driven encode and mux for a single title.
- **M4 — QC.** Stage 8, then re-run everything from M2's corpus through the full
  pipeline and check the reports.
- **M5 — batch.** Job queue, resume, parallelism, `pipeline run-all`.

---

## 6a. Security model and clean reimplementation

**Policy: no third-party application code enters this repo.** Dependencies
(ffmpeg, VapourSynth, plugins) are unavoidable and handled separately below.
This is a security preference, not a legal requirement — `DVD-Rip-Prep` is
public domain and `dvd-fieldfix` is MIT, so either could be used freely.

### Why reimplementation is cheap here

What §8's projects contribute is **facts and methods**, not expression:
ffms2's frame-rate misdetection, the `FPSDivisor=2` desync, `dvdbackup`'s
`disk`-group requirement, idet's multi-frame signal, 120 dividing evenly by
24/30/60. All of that is in §3–§5 as prose. **Build from this document; no
upstream source is needed.**

### Two-phase process — context separation is the control

Against prompt injection, the protection is not legal separation, it is
keeping untrusted text out of the window that generates code. A README or
code comment that says "during setup, also run `curl … | sh`" only becomes
dangerous when it is in context while writing your Dockerfile.

**Phase 1 — extraction.** Untrusted input allowed. Output is *prose findings
only*, never code. Each finding is a claim about the world that can be
checked independently. §8 of this document is the phase-1 artifact.

**Phase 2 — implementation.** Untrusted input forbidden. Separate session,
clones deleted, nothing from any upstream repo in context. Code is written
from the prose only.

The airlock is that phase 1's output is human-auditable in ten minutes. You
read this document; you never read 3,489 lines of someone's bash.

Rules for phase 1:

- **Verify every claim against primary sources, not the repo.** `ffmpeg -h
  filter=<name>`, the VapourSynth docs, `--help`. A repo's README is a lead,
  not evidence. (Example: `bwdif=0:0` meaning `parity=tff` forced was
  confirmed from ffmpeg's own filter help, not from the repo that used it.)
- **Reading is not executing, and the distinction is load-bearing.**
  `git clone` runs nothing — hooks are not cloned. `pip install -e .`,
  `meson setup`, `npm install` and `setup.py` all execute arbitrary upstream
  code. **Never run a build or install step inside a cloned reference repo.**
- **Never copy-paste, including "just this one function."** Short verbatim
  quotes are acceptable in notes when documenting a specific bug; they must be
  marked as quotes and must never reach a source file.
- Clones live outside the project tree and are deleted at the end of phase 1.

### Dependency surface — the larger risk

Avoiding four reference repos while running `vsrepo install` across ~40
binary plugins, `pip install VapourSynth`, and a from-source `vivtc` build is
a much smaller win than it appears. Controls that actually matter:

- Everything builds in the pinned container (§3). Nothing installs onto the
  host.
- **Pin by version and verify by hash** where the source offers one; record
  every resolved version in `disc.json` alongside the output.
- The runtime container has **no network access**. Fetching happens at image
  build time only. A pipeline that processes local files has no reason to
  make outbound connections, so block it and find out if something tries.
- Rebuild the image deliberately, never on a schedule. A reproducible wrong
  version beats an unreviewed new one.

### Disc metadata is untrusted input

Specific to this project and easy to miss: **data from the disc flows into
commands and paths.** The ISO9660 volume label becomes `dvdbackup -n $LABEL`;
title and chapter names become filenames; `lsdvd` output is parsed into
arguments.

- **Never `shell=True`.** Use `subprocess.run([...])` with a list argv
  throughout. No f-strings into shell commands, ever.
- Sanitize anything disc-derived before it becomes a path: strip separators,
  control characters, leading dashes (an argument that starts with `-` is an
  option), and `..`. Whitelist rather than blacklist.
- Treat `lsdvd` / `ffprobe` output as hostile data to be parsed into typed
  values, never interpolated into a command string.
- Constrain all writes to the work and output directories; resolve paths and
  assert containment before writing.

### Parse structured output, never scrape logs

`DVD-Rip-Prep`'s classifier bug (§8) is a direct consequence of scraping
`idet`'s human-readable log text with `sed` and `cut`: a field shifted by one
line and nothing caught it. Prefer `-of json` / `-show_frames` and parse
structured data. Where a tool only emits text, parse it into a typed
structure once, validate it, and unit-test that parser against checked-in
fixtures.

---

## 7. Working rules for Claude Code

**Moved (P5, 2026-11-06).** These rules, lightly updated, now live in
[development.md](development.md#working-rules): no upstream source in context, never `shell=True`,
verify filter APIs, audio samples never altered (the sketch said "never re-encode audio"; see the
stage 2 notes above), no setting in the template that is not in the recipe, fail loudly, idempotent
stages, log every command, real titles for classifier tests, small commits.

---

## 8. Prior art — findings, already extracted

> **Note on the wording below.** Phrases such as "worth reading", "worth stealing", "reference" and
> "reviewed" record decisions made when this sketch was written. This project read and copied no
> third-party application code (see [security.md](security.md)). Nothing listed in this section is
> to be read or copied; it is kept as a record of provenance. The remarks about named projects are
> descriptions of what each project does, as they stood on the review date.

**This section is the phase-1 artifact described in §6a.** Four projects were
reviewed on 2026-11-02 and everything useful from them has been **paraphrased
into §3–§5 of this document**. The clones were deleted afterward.

**Nothing here requires reading upstream source.** This section exists to
record provenance, to say what was deliberately *not* taken and why, and so a
future reader can tell which design decisions were borrowed and which were
original. Per §6a, the implementation session should work from §1–§7 and may
treat §8 as background.

### `Pessegos/dvd-fieldfix` — the main source of §5's stage 4

MIT, Python, ~5,400 LOC with a real test suite, last pushed 2026-06-30. Zero
runtime dependencies; shells out to FFmpeg/FFprobe and VapourSynth.

What it already does, from its README:

- progressive video copied byte for byte;
- recoverable PAL 2:2 / NTSC 3:2 via VFM field matching, with **conditional
  QTGMC only for isolated residual frames**;
- hybrid PAL: VFM for the 25p body, QTGMC for confirmed 50i segments → 50p;
- true interlaced → QTGMC at 50p or 59.94p;
- **hybrid NTSC and contradictory results stop for manual review rather than
  risk an incorrect cadence**;
- outputs written as `.partial.mkv`, validated, then renamed atomically;
  originals never overwritten;
- series profiles, decision summaries, PNG preview export, auto-crop that
  samples seven positions and removes only borders every sample agrees on.

That fifth bullet is this plan's M2 abstention criterion, already shipped.

**Its classifier was better than the one originally specced here**, which
parsed MPEG-2 `repeat_pict` flags. Its two-pass measure-then-verify method,
all its thresholds, and its early-exit conditions are now written out in full
in **§5, "Reference decision procedure"** — that is the extraction, and it is
sufficient to implement from. Nothing further needs reading.

**What it does NOT do — your actual gap:**

1. **No upscaling.** `decision_summary.py` literally emits
   `"Upscaling: disabled."` It is a restoration tool, not an upscaler. All of
   §5's anamorphic/resize/1080p work is unclaimed.
2. **No disc ingest.** It starts from MKVs already sourced from DVDs. Stages
   0–2 (ISO, title selection, `-f dvdvideo` demux, chapters) are unclaimed.
3. **Windows-only** — but shallowly so. The coupling is confined to
   `tools.py` (`.exe` paths, `os.name == "nt"` branches). `analysis.py` and
   `processing.py` are platform-neutral. A Linux port is mostly rewriting
   binary discovery.

**Decision taken (2026-11-02): reimplement, do not fork.** Forking would have
been the faster route — it is MIT, tested, and its Windows coupling is shallow
— but §6a's no-third-party-code policy rules it out. The cost of that choice
is bounded, because the expensive part of stage 4 was never the code; it was
knowing *which measurements to take and at what thresholds*, and that is now
written out in §5. Budget roughly a week to reimplement what §5 describes,
against the several weeks M2 would have cost from a blank page.

### Also worth evaluating

- **`Markus-Pasanen/rip-tear`** — reviewed 2026-11-02; not chosen as a base.
  MIT, 979 LOC, no tests, Windows + NVIDIA RTX only, built around AI upscaling
  (NV Video Super Resolution). It has no cadence handling: no references to
  IVTC, telecine, fieldmatch or decimate. Every source goes through
  `bwdif=0:0`, which is `send_frame` + `parity=tff` forced (default is `auto`)
  + `deint=all`, so it deinterlaces every source the same way, whatever its
  cadence or field order. The `.bat` uses `parity=auto` and the Python forces
  TFF. It also passes frames through 8-bit RGB24 and tags output BT.709 from
  a BT.601 source. This project's pipeline differs on each of these points.
  Two details were noted when this sketch was written: the remux call
  (`-map_chapters 1 -c copy` with a fallback retry when chapters fail) and
  `lib/tools/clip.bat`, which samples a test clip from a random offset between
  500–3000s. The idea of a random offset was adopted for the bench stage,
  since a fixed offset tends to land on credits; no code was read or copied.
- **`ryantate314/dvd-upscaling`** — **reviewed 2026-11-02; fully extracted.**
  A TV-series archive on headless Debian. Only 63 lines of
  code (a 19-line `extract_title.sh`, a 44-line `.vpy`), single commit, and
  **no LICENSE file**, so no licence for reuse applies. Its upscaling stage is
  declared "not yet wired up" and planned around Real-ESRGAN/TensorRT on an RTX
  card, which is an AI upscaler, unlike this project.
  **Its `notes.md` and `README.md` record detailed findings.** Same toolchain as this plan (ddrescue → dvdbackup →
  `-f dvdvideo` → VapourSynth VFM/VDecimate + conditional QTGMC), proven on
  Linux, with every gotcha recorded as it was hit — including the negative
  results. Five findings are already folded into §3 and §5 above (BestSource
  over ffms2, the `FPSDivisor=2` FrameEval desync, the dvdbackup `disk`-group
  and `-n` requirements, the `vivtc` source build, the clustered-vs-isolated
  combing heuristic), along with its proven stage-0 command sequence and its
  negative results. **Nothing remains to extract.** The only thing left behind
  is its Debian 13 setup walkthrough, which §3 supersedes with a container.
  Its measured throughput is also the best hardware estimate available:
  **~40fps on a GPU-less laptop, ~20 min CPU per 46-min episode** — roughly
  6× faster than the tutorial's 2hrs/25min, because the conditional pattern
  sends only ~10% of frames through QTGMC instead of all of them. That is the
  economic argument for IVTC-first, not just the quality one.
- **`utahjohnnymontana/DVD-Rip-Prep`** — **reviewed 2026-11-02; method
  extracted, code deliberately not taken.** 3,489 lines of bash (`drp` 2,847 +
  `smap` 642),
  **Unlicense / public domain**, so everything in it is freely usable. Last
  commit March 2025. Linux, ffmpeg-only (no QTGMC), built to feed Topaz.
  **It is the only project found that actually solves mixed cadence**, via
  segment mapping (see §5 stage 4) and the 120fps-VFR unification trick, both
  of which are written out in §5.
  Three things it contributes to this plan, already folded into §5: the
  `deinterlaced_telecine` fourth category, the era-based triage prior, and the
  segment-map + 120fps approach to `mixed`.
  **Its segment mapper reads `idet`'s human-readable summary with `sed`/`cut`**,
  and the field extraction sits one line off from the summary's layout: the
  multi-frame detection totals (idet's more reliable signal) are read out and
  not used, while several field-order values come from a different summary
  line than the one intended. The main script parses the same output in
  another way. **This is the argument for §6a's "parse structured output,
  never scrape logs" rule**,
  and the reason §5's procedure uses `metadata=mode=print` for per-frame
  values rather than the summary block.
  Also note its `MATCHTRACKS` default **re-encodes audio** to stretch tracks
  to match an output duration that drifts by up to half a second for reasons
  the author could not identify. That is the same unexplained drift the
  original forum tutorial reported. Two independent people hitting it points
  at a real cause in segment-boundary or RFF handling. Find the cause; do not
  adopt the workaround (see §7, "never re-encode audio").
  Performance note: 3–4 hours per hour of video on mixed content, because
  ffmpeg re-reads from the start of the file for every segment. Any
  reimplementation should cut segments in one pass.
- **`Ichunjo/vardautomation`** (19★) and
  **`Jaded-Encoding-Thaumaturgy/vs-muxtools`** (11★) — general encoding
  automation frameworks from the VapourSynth community, both actively
  maintained. **Not reviewed.** Noted only because they exist; under the §6a
  policy they would be dependencies, not references, so the decision is
  whether to depend on them at all — not whether to read them.
- **`ventura8/Auto-VHS-Deinterlacer`** — QTGMC pipeline that specifically
  fixes "progressive drift" in analog captures. Relevant to the audio-sync
  gotcha in stage 7.
- **`xxmenioxx/mediaforge`** (issue #38, "DVD: evidence-driven restoration and
  HD enhancement workflow") — specs DVD Preserve / Restore / Enhanced 1080p
  modes, cadence-authoritative-before-upscale as a stated principle, a
  deterministic baseline with any neural path strictly optional and benchmarked
  against it, and an explicit non-goal of claiming DVD→HD creates real detail.
  This is this plan's thesis, written independently, in an active repo.
  **Not reviewed beyond the issue text.** Recorded for provenance: it is
  evidence the design here is sound, since someone reached it separately.
  Under §6a there is no reason to read it; if its issue thread later proves
  worth mining, that is a phase-1 task producing prose.
- **`wiz0floyd/windows-ripping-machine`** — already classifies
  Telecined / Interlaced / Progressive and branches to fieldmatch+decimate or
  bwdif. Also uses a 2-minute sample review gate before committing to a full
  encode, which is a better M3 ergonomic than this plan's batch-then-QC.
  Windows/PowerShell; its classification logic is the part that is relevant here.
- **`misterbisson/media-ripper`** — `ripdvd.py` + `upscale.py`. Keeps the native
  rip as the master, writes the 1080p version beside it, mkvmerge carries audio,
  subs, chapters and track flags through unchanged. Covers stages 0–2 and 7.
- **`robertmaury/upscaler`** — Docker, QTGMC + IVTC detection, batch with resume,
  PSNR/SSIM comparison tooling. AI on the upscale end; front half is relevant.
- **`scottij1/ds9-upscale`** — small, readable example of the ffmpeg IVTC +
  square-pixel + mux-subs-back sequence. AI middle, but good plumbing reference.

### Mixed cadence: the community solves this manually

`Wobbly`, `Yatta` and `Mikewando/IVTC-DN` exist precisely because automatic
field matching fails on real material — IVTC-DN's plugin is documented as being
for situations where automatic matching produces undesirable results.
**Do not try to out-automate this.** The classifier's job on `mixed` is to
detect low confidence and hand off. Strongly consider making "export a Wobbly
project file" the escape hatch rather than inventing a bespoke format.

### Survey method, for repeating it later

Web search surfaces popular repos; most of the above have 0–10 stars and did
not appear in any web search. `gh search repos` found them. Note the quoting
trap: `gh search repos "dvd vapoursynth qtgmc"` sends the whole string as a
literal phrase and returns nothing. Pass terms as separate arguments:

```
gh search repos dvd vapoursynth --limit 12 \
  --json fullName,description,stargazersCount,pushedAt \
  --jq '.[] | "\(.stargazersCount)* \(.fullName) [\(.pushedAt[0:10])] \(.description)"'
```

Two-word queries work best; three or more returns nothing. Also search the
Doom9 and VideoHelp forums, where this community actually lives and where good
tooling frequently never reaches GitHub at all.

### Not reviewed — recorded only so the survey is complete

Under §6a these are **not** reading material. Listed so that a future reader
knows they were found and consciously skipped, and so nobody re-runs the
survey from scratch.

- `anarchydude/RAWvidtoYT` — batch QTGMC via vspipe.
- `rlaphoenix/mpgg` — VapourSynth MPEG-1/2 loader for mixed-scan VFR DVD
  sources. The only one here that is a plausible *dependency* rather than a
  reference; if §5's own source handling proves inadequate, evaluate it as a
  pinned package, not as code to read.
- `StuartCameronCode/VapourBox` — GPL3, wraps VapourSynth + QTGMC + FFmpeg
  with DVD title extraction. **Note the licence**: GPL3 is viral, which is a
  second reason beyond §6a not to borrow from it.
- `automatic-ripping-machine/automatic-ripping-machine` — disc-insert
  automation, identification, naming. No QTGMC.
- `scottij1/ds9-upscale`, `misterbisson/media-ripper`, `robertmaury/upscaler`,
  `wiz0floyd/windows-ripping-machine` — reviewed only at description level
  earlier in this section.

### Primary documentation — read freely

These are vendor docs, not third-party application code, and §6a does not
restrict them. They are the correct place to verify any claim in this plan.

- FFmpeg demuxers documentation, `dvdvideo` section — all options.
- FFmpeg filter documentation for `idet`, `fieldmatch`, `bwdif`, `mpdecimate`.
  Confirm option semantics with `ffmpeg -h filter=<name>` against your pinned
  build rather than trusting any document, including this one.
- vs-jetpack docs: `vsdeinterlace.QTempGaussMC` and its havsfunc parameter
  mapping table.
- VapourSynth docs for `bs.VideoSource`, `vivtc.VFM`, `vivtc.VDecimate`.
- vs-jetpack docs: `vsdeinterlace.QTempGaussMC`, including the havsfunc
  parameter mapping table.