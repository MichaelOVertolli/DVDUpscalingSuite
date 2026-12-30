# Troubleshooting

Problems are grouped by the stage where you notice them. Each entry says what you see, why it
happens, and what to do. For the vocabulary (telecine, IVTC, combing, 60i), see
[cadence.md](cadence.md). Every stage's log is in `<work>/<disc-id>/titles/<n>/logs/`, and
`<work>/<disc-id>/pipeline.log` has one line per external command, with its argument list, the
tool's version, the exit code and the last lines of its error output.

## Stage 0: ingest

### Ingest: the ISO is "short" or has non-zero bytes past the volume

`ingest` compares the file's size with the volume size in the image's own header. A short image is
an incomplete copy: it fails, with no tolerance. A longer image passes only if everything past the
volume is zero (some drives report a few extra sectors and return zeros). A non-zero byte past the
volume means the file is not a clean image. Make the image again; on Windows, `rip_disc.ps1` runs
the same gate and tells you which one failed.

`rip_disc.ps1` also checks that the volume's last sector holds data (gate `last_sector`); an
all-zero last sector usually means the end of the disc was not read. Some discs declare their volume
a sector or so longer than the UDF partition that holds the files, and leave that slack blank. A
blank last sector passes when the UDF partition ends before it, the partition's own last sector
holds data, and every sector after it is zero; `.rip.json` then records `udf_partition_end` and
`volume_slack_sectors`.

### Ingest: "CSS-scrambled sectors remain"

`dvdbackup` can finish with exit status 0 and still leave scrambled data. `ingest` scans every VOB
and fails if any sector is still scrambled. The usual cause is a decryption that did not get the
keys. Give `--css-keys` a key cache made while the drive was authenticated
([install.md](install.md#windows-making-an-iso)). If the disc is protected in a way libdvdcss cannot
follow (dozens of titles, or unreadable stretches inside the VOBs), use the MakeMKV fallback in the
same page.

### Ingest: CSS authentication fails on a disc that looks fine

If keys cannot be read from a disc that plays without trouble, look at the disc. A smudge once gave
CRC read errors over about 1,000 sectors, and the authentication failed along with them. Wipe the
disc with a soft cloth, from the centre out, and try again. The Windows script resumes from its
mapfile ([install.md](install.md#rip-a-disc)).

### Ingest: CSS authentication fails on one VOB with a read error

If `rip_disc.ps1` stops at gate `css-auth` after libdvdcss reports `read error at block N` and
`fatal error in VTS CSS key` for one VOB, while the other VOBs' keys read, the sector where that
VOB starts cannot be read. When cleaning does not help, and the failures do not move, the damage
is likely inside the disc: often a whole band of sectors in one layer never reads. If the failed
VOB is a later part of a title set (`VTS_nn_2.VOB` or after) and the set's first part gave its key,
the script says so: rerun it with `-AllowBadSectors` to image the rest of the disc and get an
incomplete image ([install.md](install.md#a-damaged-disc-with-an-unreadable-band)). The titles
that touch the unread band are lost unless another drive or a replacement disc reads them.

### Ingest: an incomplete Windows rip ("N bytes were never rescued")

`rip_disc.ps1 -AllowBadSectors` leaves an image whose `.rip.json` says `status: incomplete` and
whose mapfile lists the unread band. Plain `ingest` refuses it with `error: <mapfile>: N bytes were
never rescued`. Pass `--allow-unrescued` (to `ingest` or `run`): it warns with the unread sector
ranges, finds the holes in the title VOBs, and `probe` refuses each title that touches one
(`rejected_reason: unrescued`); the other titles go through as normal
([usage.md](usage.md#a-partial-image---allow-unrescued)). A later full-effort rip from another drive
can fill the band from the same mapfile; ingest that image again with `--force`, then `probe`
with `--force`.

### Ingest: "Error cracking" in the log

libdvdcss could not work out a title key, and `ingest` refuses to continue. Use a key cache from
the drive (`--css-keys`), or another source for the disc.

### Ingest: read errors on a second-hand disc

Used discs often have them. `ddrescue` keeps a mapfile and makes several passes. The number of bytes
it could not recover is recorded in `disc.json`. A 4 KB hole becomes one glitched frame that you
will spend an hour finding later if nothing logged it. If an ISO has a mapfile next to it, `ingest`
reads the mapfile and fails with `error: <mapfile>: N bytes were never rescued`. The mapfile it
looks for is named like the ISO with `.map` in place of `.iso`; for an ISO named `X.raw.iso`, which
is what `rip_disc.ps1` writes, it also looks for `X.map`.

### Ingest: "disc ... is already ingested"

`ingest` found this disc's id in the work directory and stopped before copying anything. That is
the normal answer when you run it again on a disc you have already done. To copy it again, pass
`--force`.

### Ingest: the ISO disappeared

`dvdup` never deletes an ISO. Only `dvdup prune --iso --yes` does. An ISO you ingested was never
copied into the work directory: it is where you put it.

### Ingest: things that were tried and do not work

Do not spend time on these: `ffmpeg -i VTS_01_0.IFO` directly (an unsupported format); `vobcopy`
(CSS and loop-device failures); joining all VOBs into one file and cutting by timestamp (a DVD
already separates its episodes by title).

### Ingest: running `dvdbackup` yourself

`dvdup` already handles these. If you run `dvdbackup` by hand on a mounted image:

- It may need membership of the `disk` group, because libdvdread resolves back to the loop device
  for authentication (`Could not open /dev/loopN with libdvdcss`). `dvdup` points it at the ISO
  file directly and needs no mount.
- It refuses with "You must provide a title name" without `-n`; `dvdup` always passes one.
- `dvdbackup -M` writes into a folder named after `-n` (`<label>/VIDEO_TS/`). `dvdup` moves
  `VIDEO_TS` into place.
- To read an image's volume label without mounting it:
  `dd if=disc.iso bs=1 skip=32808 count=32`.

## Stage 1: probe and label

### Probe: a disc lists dozens of near-identical titles

Some discs do this to confuse copying tools. `probe` rejects the duplicates (the same length to
within a second, the same number of cells and the same size) and keeps one, the one with the most
chapters, and the lowest title number on a tie. Every title is in `titles.json` with its
`rejected_reason`. **Check that the kept one is the real one.** On one disc with this protection, the
tool keeps a title with 99 chapters and rejects the one with the real 38, which is probably wrong; if
the kept title looks wrong, edit `kept` in `titles.json` by hand (and avoid `probe --force`, which
makes the choice again).

### Probe: title 1 is not the movie

ffmpeg's demuxer defaults to title 1, which on many discs is a menu or a logo. `dvdup` never uses
the default: it uses the titles `probe` kept.

### Probe: a play-all title

TV discs often have one title per episode and one long "play all". `probe` rejects the long one
(`play_all`) when its length is about the sum of two or more other titles whose content it
contains. If a title you wanted is rejected as `play_all`, edit `kept` in `titles.json`.

### Probe: the episodes are in the wrong order

Title number order is not always broadcast order, and is sometimes not even the menu order. A
person has to say which is which: `dvdup label` shows each kept title's length and chapters and
asks for its name.

### Probe: two titles with the same length but different content

Length alone is not a duplicate test. `probe` also needs the same cell count and size, so two
different titles of exactly the same length are both kept.

### Probe: a multi-angle title

Rare, but they exist, and only angle 1 is read. These titles are kept and marked `needs_review`.

## Stage 2: demux

### Demux: garbled picture or no picture

ffmpeg's demuxer does not decrypt. If the output is garbage, check that stage 0 decrypted the disc
(its scrambled-sector check should have caught it) before blaming the demuxer.

### Demux: duration does not match, or `demux_trim_mismatch`

The demuxer skips short padding cells at the start of a title by default (`trim`). Usually
that is right; on oddly authored discs it can cut real content. `demux` compares the length with
the probe's, and retries with `-trim 0` when they differ by more than 0.5 s. The probe's lengths are
scaled by 1001/1000 on NTSC, because `lsdvd` counts 30 frames per second: without that, every NTSC
title longer than about 8 minutes 20 seconds would look wrong. If a mismatch remains after the
retry, `titles.json` has `demux_trim_mismatch: true` and `dvdup` prints a warning.

### Demux: LPCM audio

**Symptom:** a plain `ffmpeg ... -c copy` fails on some discs with `No wav codec tag found for
codec pcm_dvd` and `Could not write header`. **Cause:** LPCM (`pcm_dvd`) has no mapping in
Matroska, so it cannot be copied as it is. **What `dvdup` does:** it repacks that track losslessly
into `pcm_s16le` (16-bit) or `pcm_s24le` (20- or 24-bit), and proves it: both the input and the
repacked track are decoded to 32-bit PCM and hashed, and the hashes must match. The record is
`audio_repack` in `titles.json`.

- **"decoded md5 ... differs":** the repack did not preserve the samples. `dvdup` has deleted
  `source.mkv` and stopped. Do not use that title as it is. Try `demux --force` once; if it
  repeats, the disc's LPCM is something the repack does not handle, and that is a bug to report with
  the title's `ffprobe -show_streams` output.
- **"only 16, 20 and 24 bits can be repacked":** the disc has LPCM at another depth. It is refused
  rather than altered.

### Demux: the subtitle colours are neon garbage

The VobSub colour table lives in the disc's IFO, not in the subtitle stream. In testing it came
through the demux and the mux unchanged, and the colours rendered correctly. If yours are wrong,
check on the first disc by eye, and compare with the same disc in a player.

### Demux: two copies of the same subtitle track

The track list comes from the demuxed file, not from `lsdvd`'s count, and a disc can expose one
subpicture stream twice (probably the widescreen and letterbox variants). Both are kept; set
`copy: false` on the one you do not want in the recipe's `tracks.subtitles`.

### Demux: cutting a clip with `-ss` lands in the wrong place

Seeking in the `dvdvideo` demuxer is imprecise: windows started 0.3 s early and 7.8 s late in
testing (ffmpeg warns "Seeking is inherently unreliable"). `dvdup` never seeks there. Cut clips from
`source.mkv`, as `bench` does.

## Stage 4: classify

### "My TV episode stopped with exit 2"

If `classify` or `run` says `Mixed: film with N video-sourced segments ...`, the title is film
with stretches of video, such as visual effects, title cards or a credit sequence made on video. In
this version every mixed title stops, whatever the proportions: it is not an error, and the file
is not broken. The recipe is written with `plan.action: manual`.

To continue, edit `recipe.json`: set `cadence.override` to `true` and `plan.action` to `hybrid`
(one rate, 23.976, the video stretches deinterlaced and juddering slightly, with a QC warning) or
`bob` (the whole title at 59.94, the film body showing repeated frames). Set `plan.output_fps` to
match, then run `filter`, `encode`, `mux` and `qc`. The steps, with an example, are in
[recipe.md](recipe.md#worked-example-a-mixed-title). Other routes are in
[cadence.md](cadence.md#the-manual-routes). A title that stops as `ambiguous` is handled the same
way once you know what it is.

### Classify says `mixed` with "repeat_pict" in the reason

The reason reads `Mixed: N% of coded frames carry repeat_pict (between 1% and 45%): partly
soft-telecined film, partly video`. A pure soft-telecined film flags about 50% of its frames. A
title with some flagged frames but far fewer is part film and part video made differently, so
ignoring the flags would stretch the video sections and keeping them would comb the film sections.
It stops with exit 2 and `plan.action: manual`. Watch the title, then set the action by hand with
`cadence.override: true` ([recipe.md](recipe.md#overriding-the-classifier)); version 2's per-range
frame rates are the intended route.

### Classify says `ambiguous`

The measurements contradict each other, or the field order flips, or the figures fit no class. One
case is new: the reason says that a share of 5-frame windows hold exactly one near-duplicate, but
the near-duplicates do not keep one phase. The title scored like a one-in-five pattern, but its
duplicates do not sit at a steady position in the cycle, so it is more likely noisy or still
29.97p content than a deinterlaced telecine; decimating would drop real frames. See
[the duplicate test and its phase test](cadence.md#the-duplicate-test). Read `cadence.reason` and `cadence.evidence` in
`recipe.json`. If you can tell what the title is by watching it, set the action by hand with
`override: true`. Resist the urge to loosen the thresholds to make it go away: a classifier that
confidently mislabels is worse than one that stops. A grainy film pushes `idet` toward combing
that is not there, so expect more `ambiguous` titles than feels comfortable.

### Classify takes a long time

It reads the whole title more than once: the opening flags, a decode for `idet`, and a VapourSynth
pass. It samples the whole title because the opening credits, the closing credits and the
commercial bumpers are often a different cadence from the body, and the first thousand frames
would give a confidently wrong answer. That makes it slow on a feature-length title, which is
expected. The measurements are saved in `analysis/`, so changing a threshold and running
`classify --verify-only` is fast.

### The classification looks wrong

A hard-telecined film bobbed to 59.94 looks fine on a phone and visibly wrong on a television, so
look at `sheet_side_by_side.png` and watch some moving shots on a big screen. `cadence.reason` names
the rule that fired, and `evidence` has its numbers. If you disagree, set the answer by hand
([recipe.md](recipe.md#overriding-the-classifier)); if the classifier is wrong on a common kind
of disc, see [development.md](development.md#capture-a-classifier-fixture-from-a-disc-you-own).

### A soft-telecined title plays with combing in some players

Soft telecine stores clean film frames and flags that tell the player to repeat fields. A player
that applies the flags without deinterlacing shows combing. `dvdup` ignores the flags and outputs the
clean 23.976 frames, so its output does not show this.

## Stage 5: filter

### Filter exits 2: "plan.action is manual"

The recipe is `manual` (an `ambiguous` or `mixed` title). Set the action
([recipe.md](recipe.md#overriding-the-classifier)).

### Filter or classify refuses a recipe

The recipe is checked when it is read, and the message names the field: an odd crop, a non-empty
`cleanup`, `segmented`, a non-zero `sharpen` or `letterbox_crop: true` (both reserved for version
2), `field_order: progressive` with an action that deinterlaces, an unknown QTempGaussMC setting,
`ocr: true`, or a `plan.output_fps` that does not fit the action (for example `bob` at
`30000/1001`, or `ivtc` at `30000/1001` on an NTSC stream). The error is one line starting
`error: `, with the field name and, for the rate, the value to use. See [recipe.md](recipe.md#rules-the-recipe-must-follow).

### The credit crawl judders

**Symptom:** a film's rolling credits, or a video-made title card, stutters, while the film itself
is smooth. **Cause:** the crawl is 60i content (sixty distinct moments a second) and the title is
output at 23.976, which keeps less than half of them. This is expected in this version. **Why
there is no warning:** the crawl often field-matches cleanly, so the classifier sees nothing wrong
and writes no residual segment. The `sixty_i_decimated` QC warning exists only for a hand-set
`hybrid` recipe. **What to do:** accept it (the film body is right), or set `plan.action` to `bob`
for the whole title with `cadence.override: true`: the credits are then smooth and the film body
shows repeated frames. See [cadence.md](cadence.md#60i-inside-film-titles).

### The output is soft and blocky

**Symptom:** a title looks very soft, almost pixelated, at 1080p. **Cause:** a low-bitrate source
(a TV episode at about 4.8 megabits per second was measured). A comparison of a source frame and the
output frame at the same moment shows the same detail and the same MPEG-2 blocking: the 2.25
times upscale only makes the disc's limits visible, and `spline36` adds no detail. This is a limit of
a design without AI. Sharpening and deblocking filters are planned for a later version (the recipe's
`cleanup` field, which must be empty for now). Do not raise `plan.sharpen`: it amplifies MPEG-2
ringing, and the default of 0 is deliberate.

### Motion looks slightly choppy in a slow shot

Check whether the source does it too. On one title, the source repeated one frame in five through a
slow-motion shot, the output had no repeats and no skipped steps, and the choppiness was in the shot
itself. Compare `source.mkv` and the output at the same time.

### Motion looks as if frames are missing on a progressive title

Some progressive titles are 14.985 fps content doubled to 29.97, with every other frame a repeat.
`dvdup` passes them through at 29.97 and reproduces the source exactly. The stutter is authored
into the disc. See [cadence.md](cadence.md#the-kinds-of-title).

## Stage 6: encode

### Slow encodes in Docker

**Symptom:** `encode` runs at about 1 frame per second at 1080p. **Cause:** in a container, x265 finds
no NUMA node and so allocates no thread pool unless it is given `--pools`. `dvdup` therefore always
passes `--pools`, taking the number from the recipe's `encode.pools` or else the number of CPUs the
container can see. If you limit the container with `docker run --cpus N`, Docker limits CPU time and
the container still sees every CPU, so pass `--pools N` to `encode`. The log line to look for is
`No thread pool allocated, --wpp disabled`; with a pool it reads `Thread pool created using N
threads`.

The other cost is the preset. The default is `medium`; `slow` measured about 2 frames per second
on a 7-CPU machine, which is more than a day for a feature. See [usage.md](usage.md#encode) for
the measured speeds, and use `dvdup bench` to time your own disc.

### The machine runs out of memory

QTempGaussMC (the deinterlacer used for `ivtc`, `bob` and `hybrid`) with a large frame cache can
use tens of gigabytes. The recipe's `encode.max_cache_mb` (default 4096) sets VapourSynth's
cache. Lower it, or lower `--threads`.

### The colours look wrong in a player

DVD video is BT.601. If an output is not tagged, a player will assume BT.709 because it is HD, and
the colours shift. `dvdup` tags every output as BT.601 (`smpte170m`) and the recipe's `encode.color` is
`keep_601`. Check what the file says with `ffprobe` or `mediainfo`; if the tags are right and the
colours are not, the player is ignoring them.

### Encode says a tool is missing

`dvdup versions` lists every tool it needs and exits 1 if one is missing. In the image they are all
present; outside the image, install them or use the image.

## Stage 7: mux

### Lip sync is off by a constant amount

**Symptom:** the audio is early or late by the same amount from beginning to end (tens of
milliseconds to about a tenth of a second). **Cause:** the encoded video starts at time zero, but
the source's first video frame often does not (106 ms and 67 ms were measured). A plain mux puts
the video that much early or late. This is a constant offset, not drift: no drift was found over a
136-minute title. **What `dvdup` does:** `mux` shifts the video by the time of the source's first
decoded frame, taken from the recipe's `source.first_pts_ms`, and then checks that the output's first
frame lands within 1 ms of the source's. It never uses the container's `start_time`, which is wrong for
a title that starts with frames that are decoded before the first displayed one. If you see an
offset anyway, the output was probably made by another tool, or from an older version. Remux with
`dvdup mux --force`, and see `video_start_offset` in [qc.md](qc.md#video_start_offset). The
100 ms duration check does not catch this fault, which is why the start-offset check exists.

### Subtitles are small and in the upper left corner

**Symptom:** the subtitles are drawn small and in the top-left of a 1080p picture. **Cause:** the
demuxer writes the VobSub track without a `size:` line, so a player that has no 720×480 canvas draws
the bitmap unscaled. **What `dvdup` does:** `mux` inserts `size: 720x480` (the source's frame size)
into each VobSub track. If you see the problem, the file came from an older `dvdup` or from another
tool that did the same plain mux. Remux with `dvdup mux --force`. To check a file by hand: `mkvextract
file.mkv tracks <id>:sub.idx` and look for a `size:` line after the first line. Whether a given TV
player needs it is not known; the fix does no harm.

### Several audio tracks and the wrong one plays first

Exactly one audio track is flagged default, and which one comes from the recipe's `tracks.audio`
(the first track, unless you change it). The demuxer's own flags are not trusted: some titles have a
default audio track and some none. Set `default: true` on the track you want, and on no other.

### Mux says "video.mkv was encoded from another script or other x265 settings"

The full message is `title N: video.mkv was encoded from another script or other x265 settings
than recipe.json gives now; run `dvdup filter` and `dvdup encode` again`. You edited the recipe
(crop, action, rates, `crf` and the like) after the encode, or the encode is from an older version
that did not record `video_sha256` in `manifest.json`. Run `filter` and `encode`, then `mux`.
Editing only a track's language, name or default flag, `copy: false` or `output_name` does not
cause this: those need only `mux`.

### Label refuses a name

`title N: the name '...' is already used by title M of disc <id>; output names must differ`. Two
kept titles of one disc would write the same output file (upper and lower case count as the same on
Windows). Give one of them another name.

### Mux fails with a duration or start-offset error

Both guards delete the partial `<name>.partial.mkv` and stop. See [qc.md](qc.md#duration)
and [qc.md](qc.md#video_start_offset).

## Stage 8: QC

See [qc.md](qc.md) for each check and what to do about a fail. Two quick ones: a `frame_count`
mismatch on a hand-edited recipe usually means `plan.output_fps` does not match `plan.action`; an
`output_combing` fail means the title probably got the wrong treatment.

## Other

### `run` fails on a disc made with `dvdup import`

`run` starts with `ingest` and `probe`, which need the disc's `VIDEO_TS` folder. An imported file has
none. Run `classify`, `filter`, `encode`, `mux` and `qc` one at a time ([usage.md](usage.md#import)).

### Files in the work and output directories belong to root (Linux)

The container runs as root and the wrapper does not set a user. Change the owner afterwards, or run
the image yourself with `--user`.

### The wrapper cannot find a file

The container sees only the work and output directories. A path you give `dvdup` must be a path
inside the container: put the file under `./work` and name it `/work/...`
([install.md](install.md#run-it)).
