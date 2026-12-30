# Using dvdup

This page covers every command, its options, the exit codes, and how re-running works. Examples
use `scripts/dvdup.sh` (see [install.md](install.md#run-it)); inside the container the command is
`dvdup`. If a word here is new (telecine, IVTC, combing, 60i), [cadence.md](cadence.md) explains it.

## The normal run

```sh
scripts/dvdup.sh run /work/isos/disc.iso    # ingest, probe; stops: the titles need names
scripts/dvdup.sh label <disc-id>            # name each kept title
scripts/dvdup.sh run <disc-id>              # everything else, for every kept title
```

`run` stops on its own at three kinds of problem, each with exit code 2: titles with no names yet,
a title the classifier cannot decide on, and a failed QC check. Everything else it carries on
through. [Exit codes](#exit-codes) and [`run`](#run) say how.

## Global options

These go **before** the command name.

| Option | Meaning | Default |
|---|---|---|
| `--work DIR` | Work directory. Environment variable `DVDUP_WORK`. | `work` |
| `--out DIR` | Output directory for finished MKVs. Environment variable `DVDUP_OUT`. | `out` |
| `--verbose`, `-v` | Verbose output. | off |
| `--help` | Show help and exit. | |

In the container, `DVDUP_WORK` is `/work` and `DVDUP_OUT` is `/out`, so you do not set them.

Most commands take a **disc id**: the 16 hexadecimal digits that `ingest` prints. It is a hash of
the disc's IFO files, so it is the same for every rip of the same disc. Everything for one disc
lives in `<work>/<disc-id>/`.

Per-title commands (`demux`, `classify`, `filter`, `encode`, `mux`, `qc`) take `--title N` (short:
`-t N`), repeatable. With no `--title`, they run on every **kept** title of the disc.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Everything finished. |
| 1 | An error: a tool failed, a file is missing, a check on the input failed. The message is one line starting `error: `, never a traceback. |
| 2 | **Needs a human.** The tool stopped on purpose and says why on stderr. |

Exit 2 happens for:

- titles that have no output name yet (`run` stops before touching any of them);
- a title classified `ambiguous` or `mixed`, whose recipe carries `plan.action: manual`
  (`classify` and `run` stop on it; `filter` and `encode` refuse it);
- a QC check that failed.

When a command works on several titles, a failure in one does not stop the others. The exit code is
the worst result: 1 if any title had an error, otherwise 2 if any needed a human.

Every failure you can cause by a wrong input is an `error:` line and exit 1, not a traceback:

- a `recipe.json` that fails its checks: `error: N validation error(s) in Recipe: <field>: <message>`;
- a stage run before the one it needs: `error: <path>/recipe.json does not exist; run `dvdup
  classify` first`;
- a `--title` that the disc does not have: `error: title N is not in titles.json of disc <id>`;
- a name with no usable character left (`label`, `import`), a title too short for `bench`
  (`title too short`), and an unknown preset (`unknown x265 preset(s) ...`);
- `lsdvd` or `mkvmerge -J` output that lacks a field `dvdup` needs.

## Resuming and `--force`

Every stage writes its results to disk and records a **stamp** in
`<work>/<disc-id>/titles/<n>/.stamps/<stage>.json`: the fingerprints of its inputs, plus the recipe
hash and tool settings where those matter. When you run a stage again, it is skipped if the stamp
still matches and its outputs still exist. A crash in the encode therefore does not mean ripping
the disc again.

A fingerprint is the file's SHA-256 for files up to 256 MiB. For bigger files it is the size, the
modification time and a SHA-256 of the first and last 4 MiB.

| Stage | Skipped when |
|---|---|
| `ingest` | the disc is already in the work directory: it is recognised from the disc's own IFO files before anything is copied, and it says so |
| `probe` | `titles.json` exists |
| `demux` | the disc's IFO files are unchanged and `source.mkv` exists |
| `classify` | `source.mkv` is unchanged and `recipe.json` exists |
| `filter` | `recipe.json` is unchanged and `script.vpy` exists |
| `encode` | the generated script, minus its header, and the x265 settings (preset, pools, frame threads, threads, command lines) are unchanged, and `video.mkv` and `manifest.json` exist. A recipe edit that does not change the script or the settings (a track's language, name or default flag, `copy: false`, `output_name`) does not re-encode |
| `mux` | the recipe, `source.mkv`, `video.mkv` and `manifest.json` are unchanged and the output exists |
| `qc` | never: it always runs |

`--force` (on `ingest`, `probe`, `demux`, `classify`, `filter`, `encode`, `mux` and `run`) ignores
the stamps and redoes the stage. Three things are worth knowing:

- Editing `recipe.json` by hand makes `filter` and `mux` run again, and `encode` too when the edit
  reaches the video (crop, action, rates, `crf`, `depth`, `extra_args`, `preset`; see the table).
  It does **not** make `classify` run again, because `classify` is stamped on the source, not the
  recipe.
- `classify --force` may replace your edits. Before it writes a recipe that differs from the one on
  disk, it copies the old one to `recipe.json.bak-<timestamp>`. To keep a hand-edited recipe safe
  from the classifier, set `cadence.override` to `true` ([recipe.md](recipe.md#overriding-the-classifier)).
- Nothing deletes your files except `prune`, and only when you pass `--yes`.

## `ingest`

```
dvdup ingest [OPTIONS] SOURCE
```

Stage 0. Takes a disc into the work directory and prints its disc id. `SOURCE` is a block device
(Linux only), an ISO file, or a directory containing `VIDEO_TS` that is already decrypted.

| Option | Meaning |
|---|---|
| `--css-keys PATH` | A libdvdcss key-cache directory, named `<LABEL>-<serial>-0000000000`, for an encrypted ISO ([install.md](install.md#ingest-the-image-into-the-container)). |
| `--name STR` | The label passed to `dvdbackup -n`. Default: the volume label. It is cleaned to safe characters either way. |
| `--allow-unrescued` | Ingest an ISO whose mapfile still has unread bytes (an incomplete rip from `rip_disc.ps1 -AllowBadSectors`): warn instead of failing, and record where the holes are. Titles whose cells overlap them are refused at `probe`. See [A partial image](#a-partial-image---allow-unrescued). No effect on a device or a directory. |
| `--force` | Ignore stamps and redo the stage. |
| `--help` | Show help and exit. |

**Re-ingesting a disc is quick.** After the size and mapfile checks, `ingest` reads the disc id
from the image's own `VIDEO_TS` IFO files (they are never scrambled, so this needs no decryption)
and, if that disc is already in the work directory, stops there: `disc <id> is already ingested;
--force re-copies it`. The SHA-256, `dvdbackup` and the scrambled-sector scan do not run. A
directory input is recognised the same way. An image whose `VIDEO_TS` cannot be read this way falls
back to the full run, which makes the same check after `dvdbackup`.

What it does, and what it refuses:

1. **Device:** `ddrescue` in two passes into a new image and mapfile. The count of unrecovered bytes
   goes in `disc.json`.
2. **ISO (or the image from step 1):**
   - It reads the volume size from the image's primary volume descriptor and compares it with the file size. A
     **short** image fails. A longer one passes only if every byte past the volume is zero (some
     drives report extra sectors and return zeros there); any non-zero byte past the volume fails.
   - If a ddrescue mapfile sits next to it, any byte that was not rescued fails the stage
     (`error: <mapfile>: N bytes were never rescued`), unless you pass `--allow-unrescued`. The
     mapfile is named like the ISO with `.map` in place of `.iso`; for an ISO named `X.raw.iso`,
     the name `scripts/windows/rip_disc.ps1` writes, `X.map`, is checked too.
   - `dvdbackup -M` decrypts the image into a `VIDEO_TS` folder, with the key cache if you gave
     one. libdvdcss's log is read: any `Error cracking` fails the stage, and `disc.json` records
     where the keys came from (`cache`, `cracked` or `unscrambled`).
3. **The scrambled-sector check** runs on every output VOB, whatever the input. A sector counts as
   scrambled when it starts with a pack header, carries a video or audio stream id, and has
   non-zero scrambling bits. Any scrambled sector fails the stage, because `dvdbackup` can exit 0
   with scrambled output.
4. The disc id is computed from the IFO files, and the `VIDEO_TS` folder lands in
   `<work>/<disc-id>/VIDEO_TS/`. An ISO you give it stays where it is: only a ripped drive's image
   is moved into the work directory (as `disc.iso`).

`disc.json` records the label, the ISO's SHA-256 and sizes, the ddrescue totals, the key source,
the scrambled-sector count, the date and the `dvdup` version.

### A partial image: `--allow-unrescued`

A disc with a band of sectors that no drive reads can still give an image of everything else
(`rip_disc.ps1 -AllowBadSectors`, [install.md](install.md#a-damaged-disc-with-an-unreadable-band)).
The image is zero where the band was, and its mapfile lists the unread blocks. `ingest` refuses
such an image unless you pass `--allow-unrescued`. With it, for an ISO whose mapfile has unread
bytes:

- it prints a warning with the number of bytes and the unread sector ranges of the image
  (inclusive, 2048-byte sectors), and carries on;
- `disc.json` records `allow_unrescued: true`, `ddrescue_unrecovered_bytes` and
  `unrescued_sector_ranges`;
- **the hole scan.** The scrambled-sector check reads every sector of every VOB anyway; in the same
  pass it notes each **all-zero** sector of each title VOB set (`VTS_nn_1.VOB` to `VTS_nn_9.VOB`,
  read as one sequence). Every sector of a DVD-Video VOB starts with a pack header, so an all-zero
  one can only be a hole left by the unread band. `disc.json` records them as `vob_zero_runs`:
  `{"nn": [[first, last], ...]}`, inclusive runs counted from the title set's first sector, the
  same numbering `lsdvd` uses for cells. Menu VOBs (`VIDEO_TS.VOB`, `VTS_nn_0.VOB`) are not
  scanned for holes.

`probe` then refuses every title that touches a hole ([`probe`](#probe)). A title is refused whole;
`dvdup` never repairs or skips over the missing part. With a clean mapfile, the option does
nothing, and a device or a directory input ignores it.

## `probe`

```
dvdup probe [OPTIONS] DISC_ID
```

Stage 1. Runs `lsdvd` on the disc and writes `titles.json`, which lists **every** title, kept or
not, with the reason when it is rejected. It prints one line per title.

| Option | Meaning |
|---|---|
| `--force` | Ignore stamps and redo the stage (names already in `titles.json` are kept). |
| `--help` | Show help and exit. |

A title is not kept when it is:

- `unrescued`: one of its cells overlaps a hole of a partial image (`vob_zero_runs` in `disc.json`,
  from [`ingest --allow-unrescued`](#a-partial-image---allow-unrescued)) in the same title set.
  `probe` prints one line for each:
  `title N: refused, its cells overlap unread sectors <first>–<last> of VTS_nn (ingested with
  --allow-unrescued)`. This rule comes first, so a duplicate of a refused title is judged against
  the kept titles only, and a play-all title that crosses a hole is refused too. Labels cannot
  bring a refused title back;
- `too_short`: under 60 seconds;
- `duplicate_of N`: the same length (within 1 s), cell count and size as title N, which has at least
  as many chapters. Some discs list dozens of near-identical titles to confuse copying tools;
- `play_all`: its length is within 2% of the sum of two or more other titles whose content it
  contains. Many TV discs have one title per episode and one that plays them all.

A title with more than one camera angle is kept and marked `needs_review`.

NTSC lengths are multiplied by 1001/1000: `lsdvd` counts time at 30 frames per second rather than
29.97, so its lengths run 0.1% short.

## `label`

```
dvdup label [OPTIONS] DISC_ID
```

Gives the kept titles their names. A name becomes the output file name (`out/<name>.mkv`).
Title order on a disc is not always broadcast order, so a person decides.

| Option | Meaning |
|---|---|
| `--set N NAME` | Set title N's name without prompting. It takes two values: the number and the name. Give one title per call. |
| `--help` | Show help and exit. |

With no `--set`, it lists each kept title (number, duration, chapters, angles, current name) and
asks for a name; a blank answer keeps the current one.

```sh
scripts/dvdup.sh label <disc-id> --set 3 "Some Show - S01E03 - Episode Title"
```

Names are cleaned to the characters `A-Z a-z 0-9 space . _ ' ( ) & , -`; anything else becomes a
space, leading dashes and dots are dropped, and the name is cut to 200 characters. A name with
nothing usable left is an error. A name that another kept title of the disc already uses (compared
without regard to upper or lower case, since both would be one file on Windows) is refused, with the
other title's number: `title N: the name '...' is already used by title M of disc <id>; output
names must differ`. Nothing is written when any name is refused. If a title already has a
`recipe.json`, its name is updated too.

## `demux`

```
dvdup demux [OPTIONS] DISC_ID
```

Stage 2. Copies one title into `titles/<n>/source.mkv` with its audio, subtitles and chapters,
without re-encoding.

| Option | Meaning |
|---|---|
| `--title N`, `-t N` | Title number; repeatable. Default: every kept title. |
| `--force` | Ignore stamps and redo the stage. |
| `--help` | Show help and exit. |

- **Audio is never altered.** Every audio stream is copied as it is, with one exception: LPCM
  (`pcm_dvd`), which Matroska cannot hold. It is repacked losslessly into `pcm_s16le` (16-bit) or
  `pcm_s24le` (20- or 24-bit). Each repacked track is hashed as decoded audio on both sides, and a
  mismatch fails the stage and deletes `source.mkv`. Any other bit depth fails, naming it. The
  repack is recorded in `titles.json`. See [troubleshooting.md](troubleshooting.md#demux-lpcm-audio).
- **The duration guard** compares `source.mkv`'s length with the probe's corrected length. If they
  differ by more than 0.5 s it retries once with `-trim 0`; if they still differ it keeps the longer
  one and records `demux_trim_mismatch` in `titles.json` and prints a warning.
- The track list comes from the demuxed file, not from `lsdvd`'s stream counts. A disc may expose
  one subtitle stream twice; both copies are kept.
- It never seeks: the `dvdvideo` demuxer's seeking is imprecise.
- A failed `ffmpeg` run, or a failed length check, leaves no `source.partial.mkv` behind.

## `classify`

```
dvdup classify [OPTIONS] DISC_ID
```

Stage 4, the core of the tool. Measures the title and writes `recipe.json`: what kind of title it
is (`cadence.kind`), the evidence, and the plan. It prints one line per title: kind, action, output
frame rate and the reason. [cadence.md](cadence.md) describes the whole procedure.

| Option | Meaning |
|---|---|
| `--title N`, `-t N` | Title number; repeatable. Default: every kept title. |
| `--force` | Ignore stamps and redo the stage. |
| `--verify-only` | Re-decide from the existing `analysis/` tables; no measuring. Fast; use it after changing a threshold. |
| `--capture-fixture SLUG` | Also write this title's classifier inputs as the test fixture `SLUG`. Needs exactly one `--title`. See [development.md](development.md#capture-a-classifier-fixture-from-a-disc-you-own). |
| `--fixtures PATH` | Fixture root for `--capture-fixture`. Default: `tests/fixtures`. |
| `--fixture-disc STR` | Slug of the disc fixture for `--capture-fixture`. Default: `SLUG`. |
| `--disc-label STR` | Volume label to replace in `lsdvd.yaml` for `--capture-fixture`. Default: from `disc.json`. |
| `--help` | Show help and exit. |

Measuring reads the whole title more than once (a quick look at the stream's flags, then a full
decode for `idet`, then a VapourSynth pass), so it is slow on a feature-length title. Results go in
`titles/<n>/analysis/`.

**Mixed and ambiguous titles stop here.** For those two kinds, `classify` still writes the recipe,
with `plan.action: manual`, prints the reason, and exits 2.
[Mixed titles](#mixed-titles-and-exit-2) explains what to do. A recipe whose
`cadence.override` is `true` is left untouched.

## `filter`

```
dvdup filter [OPTIONS] DISC_ID
```

Stage 5. Writes `titles/<n>/script.vpy`, the VapourSynth script, from `recipe.json` alone. The
script is plain text you can read and run by hand. A `manual` recipe exits 2.

| Option | Meaning |
|---|---|
| `--title N`, `-t N` | Title number; repeatable. Default: every kept title. |
| `--force` | Ignore stamps and redo the stage. |
| `--help` | Show help and exit. |

## `encode`

```
dvdup encode [OPTIONS] DISC_ID
```

Stage 6. Runs the script through `vspipe`, hashes the filtered video stream on its way to x265 (the
restoration hash; see [reproducibility.md](reproducibility.md)), encodes it, and wraps the raw
stream in `video.mkv`. It writes `manifest.json` next to it.

| Option | Meaning |
|---|---|
| `--title N`, `-t N` | Title number; repeatable. Default: every kept title. |
| `--force` | Ignore stamps and redo the stage. |
| `--preset STR` | x265 preset for this run only; `recipe.json` is not edited. |
| `--threads INT` | VapourSynth `core.num_threads` for this run. |
| `--pools INT` | x265 `--pools` for this run. Default: the recipe's value, else the number of CPUs the container may use (the CPU affinity count, or the CPU count where affinity is unavailable). |
| `--frame-threads INT` | x265 `--frame-threads` for this run. |
| `--dry-run` | Print the `vspipe`, `x265` and `mkvmerge` command lines and exit. |
| `--help` | Show help and exit. |

**Output and re-runs.** The encode writes `video.partial.hevc` and `video.partial.mkv` and renames
them when it succeeds. If it fails, it deletes the partial files and any `video.hevc` and
`video.mkv` from an earlier run, so a failed encode never leaves a video that `mux` could take.
`manifest.json` records `video_sha256`, a hash of the script (without its header) and the x265
settings; the stage re-runs only when that hash changes.

**Presets.** The default is `medium`. A title gets another preset by editing `encode.preset` in its
recipe, or for one run with `--preset`. A slower preset makes a smaller file at the same quality
and takes longer. The preset changes the file's size and the encode time, not the restoration hash.
The preset actually used is recorded in `manifest.json`.

**Measured speeds.** These are from the hand-run clips on one machine: Docker Desktop with 7 CPUs,
1080p, 10-bit, CRF 18, `--pools 7`.

| Preset | Speed | A 136-minute feature (196,158 frames) |
|---|---|---|
| `slow` | 2.04 frames per second | about 27 hours |
| `fast` | 6.8 to 23.7 frames per second, depending on the clip | about 4 to 5.5 hours at the 10 to 13 frames per second that most clips reached; 8 hours at the slowest |
| `medium` | not yet measured | not yet measured |

The last column is arithmetic: 196,158 frames (a 136-minute title measured in testing) divided by the
speed. Speed varies with the content and the filtering. The two clips that run QTempGaussMC, the 59.94 fps
(`bob`) clip and the `hybrid` clip, were the two slowest, at 6.8 and 6.9 frames per second.
`dvdup bench` ([below](#bench)) times your own disc at the presets you choose, and will give the
figure for `medium`.

**Threads.** `--pools` matters. Without it, x265 in a container finds no thread pool and runs at
about half the speed (1.12 frames per second against 2.04 at `slow`, on the same clip). `dvdup`
therefore always passes `--pools`, using the recipe's `encode.pools` or else the number of CPUs
the container can use. If you limit the container with `docker run --cpus N`, Docker restricts CPU
time, not the CPUs the container can see, so pass `--pools N` yourself.

## `mux`

```
dvdup mux [OPTIONS] DISC_ID
```

Stage 7. Joins the new video with the original audio, subtitles and chapters into
`<out>/<name>.mkv`, and copies the manifest to `<out>/<name>.manifest.json` (it is also attached
inside the MKV).

| Option | Meaning |
|---|---|
| `--title N`, `-t N` | Title number; repeatable. Default: every kept title. |
| `--force` | Ignore stamps and redo the stage. |
| `--help` | Show help and exit. |

- **It refuses a stale video.** `mux` works out the hash of the script the recipe gives now and
  compares it with `video_sha256` in `manifest.json`. If they differ, it stops: `error: title N:
  video.mkv was encoded from another script or other x265 settings than recipe.json gives now; run
  `dvdup filter` and `dvdup encode` again`. This holds even if `filter` was not run since the edit.
  A `manifest.json` written by an older version has no hash, so `mux` refuses it until the title is
  encoded again.
- Exactly one audio track is flagged default; the flags come from the recipe, never from the
  demuxer.
- The output file must stay inside the output directory, including the manifest copy.
- The encoded video is shifted so that it starts when the source's first decoded frame did. Without
  this, the video can be a constant 67 to 106 ms early or late against the audio.
- Each VobSub subtitle track gets the `size: 720x480` line that the demuxer leaves out, so players
  draw it at the right size on a 1080p picture.
- Two guards run on the partial file `<name>.partial.mkv`: the first video frame must start within
  1 ms of the source's, and the length must be within 100 ms of the source's. If either fails, the
  partial file is deleted and the stage fails. A good file is renamed into place.

## `qc`

```
dvdup qc [OPTIONS] DISC_ID
```

Stage 8. Checks the finished file and writes `titles/<n>/qc/report.json` and three contact sheets.
It exits 2 if any check fails; a `warn` does not change the exit code. Each check, its rule and
what to do about a failure are in [qc.md](qc.md).

| Option | Meaning |
|---|---|
| `--title N`, `-t N` | Title number; repeatable. Default: every kept title. |
| `--help` | Show help and exit. |

## `run`

```
dvdup run [OPTIONS] TARGET
```

Every stage for one disc. `TARGET` is a device, an ISO, a directory containing `VIDEO_TS`, or the
id of a disc already in the work directory.

| Option | Meaning |
|---|---|
| `--preset STR` | x265 preset for this run only (`recipe.json` is not edited). |
| `--css-keys PATH` | libdvdcss key-cache directory for an encrypted ISO. |
| `--allow-unrescued` | Passed to `ingest`: take a partial image and refuse the titles that touch its holes ([A partial image](#a-partial-image---allow-unrescued)). |
| `--force` | Ignore stamps and redo the stage. |
| `--help` | Show help and exit. |

`run` does `ingest` and `probe` (skipping what is already done), then, for each kept title in
order, `demux`, `classify`, `filter`, `encode`, `mux` and `qc`.

- If any kept title has no name, it stops before touching any title, prints which ones, and exits
  2. Run `label`, then run again.
- It processes every title it can. A title that needs a human, or fails, is recorded and the run
  moves on to the next. That includes a title whose `recipe.json` is invalid or missing: it is
  `failed` in the summary, with the message as its detail, and the other titles still run.
- At the end it prints a summary table and exits 1 if any title failed, otherwise 2 if any title
  stopped, otherwise 0.

```
title    status   name                                     detail
title 1  done     Some Show - S01E01 - Pilot
title 2  stopped  Some Show - S01E02 - Second              title 2: Mixed: film with 12 video-sourced segments (...)
title 3  failed   Some Show - S01E03 - Third               ffmpeg exited 1 ...
```

`status` is `done`, `stopped` (needs a human: exit 2) or `failed` (an error: exit 1). `detail`
says why. A title that `probe` refused as `unrescued` is listed as `refused`, with the reason as
its detail; it does not change the exit code.

`run` needs the disc's `VIDEO_TS` folder, so it does not work on a disc made with `dvdup import`;
use the individual stages for those.

## `import`

```
dvdup import [OPTIONS] FILE
```

Copies an existing MPEG-2 file (MKV, VOB or MPG) into a title directory, so you can classify and
encode something that was ripped elsewhere. This is how to use `dvdup` from Windows without an ISO
([install.md](install.md#docker-desktop-and-optical-drives)). It prints `<disc-id> title <n>`.

| Option | Meaning |
|---|---|
| `--disc-id STR` | The disc id to file it under. Default: a hash of the file. |
| `--title INT` | The title number to give it. Default: 1. |
| `--help` | Show help and exit. |

It keeps the video, audio and subtitle streams and the chapters (not DVD navigation data, which
Matroska cannot hold), copying them as `demux` does, including the guarded LPCM repack. The output
name defaults to the file's name without its extension. Then:

```sh
scripts/dvdup.sh import /work/rip/episode.mkv        # prints <disc-id> title 1
scripts/dvdup.sh classify <disc-id>
scripts/dvdup.sh filter <disc-id>
scripts/dvdup.sh encode <disc-id>
scripts/dvdup.sh mux <disc-id>
scripts/dvdup.sh qc <disc-id>
```

## `versions`

```
dvdup versions [OPTIONS]
```

Prints every tool's resolved version and path, and the `dvdup` version. Exit 1 if a required tool
is missing. `ddrescue` and `dvdbackup` are marked "ingest only": a missing one does not fail the
check. The same versions are recorded in each title's `manifest.json`.

| Option | Meaning |
|---|---|
| `--help` | Show help and exit. |

## `prune`

```
dvdup prune [OPTIONS] DISC_ID
```

Deletes large files you no longer need. It deletes only what you name, and only with `--yes`.

| Option | Meaning |
|---|---|
| `--iso` | Delete `disc.iso` and its mapfile. |
| `--intermediates` | Delete `source.mkv`, `video.hevc` and `video.mkv` for every title (and the `vobsub` and `bench` scratch folders). |
| `--yes` | Confirm the deletion. |
| `--help` | Show help and exit. |

It never deletes `out/`, recipes, manifests, analysis tables, logs or the `VIDEO_TS` folder. Only a
drive rip leaves a `disc.iso` in the work directory; an ISO you ingested stays where you put it.
After `--intermediates`, `qc` cannot run again (it needs `source.mkv`), so run it first.

## `bench`

```
dvdup bench [OPTIONS] DISC_ID
```

Times the encoder on a short piece of your own title at several presets, so you can choose a preset
from data. It cuts a segment from `source.mkv` at a seeded random point between 10% and 90% of the
title (never the credits), encodes it at each preset with the title's recipe, and prints a table of
wall-clock time, file size, SSIM against the slowest preset, and VMAF if ffmpeg has `libvmaf`. The
title needs a recipe first, so run `classify`; a `manual` recipe cannot be benchmarked.

| Option | Meaning |
|---|---|
| `--title INT` | Title number. Required. |
| `--presets STR` | Comma-separated x265 presets. Default: `fast,medium,slow`. |
| `--seconds FLOAT` | Length of the cut. Default: 60.0. |
| `--seed INT` | Seed for the cut's position. Default: 1. |
| `--help` | Show help and exit. |

The preset names are x265's: `ultrafast`, `superfast`, `veryfast`, `faster`, `fast`, `medium`,
`slow`, `slower`, `veryslow`, `placebo`.

## Mixed titles and exit 2

A title that mixes film and video (see [cadence.md](cadence.md#mixed-titles)) cannot be handled
automatically in this version. **Every `mixed` title stops**, whatever the proportions: its recipe
is written with `plan.action: manual`, `classify` prints the reason and exits 2, and `run` records
the title as `stopped`, goes on to the next title, and exits 2 at the end.

This is not a failure of the tool. It means the measurements are clear and they disagree across
the timeline, and the two ways to continue give different results. You choose:

1. **Treat it as film** (`hybrid`): one frame rate, 23.976, with the video-made sections
   deinterlaced. Those sections lose one frame in five, so they judder.
2. **Treat it all as video** (`bob`): the whole title at 59.94, with the film body carrying the
   repeated frames a film has when shown at 59.94.
3. **Cut it by hand** with a tool made for this ([cadence.md](cadence.md#the-manual-routes)).

For 1 and 2, edit `recipe.json` and set `cadence.override` to `true` and `plan.action` to `hybrid`
or `bob`, then run `filter`, `encode`, `mux` and `qc`. [recipe.md](recipe.md#worked-example-a-mixed-title)
has a worked example, with the field order and output rate to set. A title that is `ambiguous`
stops the same way, and the same edit applies once you know what the title is.
