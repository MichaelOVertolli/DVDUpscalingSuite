# Quality checks (stage 8)

The terms used here (telecine, IVTC, combing, 60i) are explained in [cadence.md](cadence.md).

An automated pipeline can fail without any sign: a wrong cadence still produces a file that plays.
`dvdup qc` is the stage that looks for that. It runs on the finished file in `out/` and on the
title's `source.mkv`, runs the checks below, writes `titles/<n>/qc/report.json` and three contact
sheets, and exits 2 if any check **fails**. A **warn** is reported but never changes the exit code.
`run` does this stage last for every title.

`qc` needs the output file (`out/<name>.mkv`, from `mux`), `source.mkv` and the recipe. Use
`dvdup label` first if the title has no name.

## The report

`report.json` has `disc_id`, `title`, `output`, and a list of `checks`. Each check has a `name`, a
`status` (`pass`, `fail` or `warn`), and where they apply `measured`, `expected`, `tolerance` and
a `message`.

The contact sheets are in the same folder:

- `sheet_output.png`: 12 frames at evenly spaced times through the output, in a grid of 4 by 3;
- `sheet_source.png`: the same 12 times from the source, scaled naively (the pixel shape fixed and
  nothing else);
- `sheet_side_by_side.png`: the two sheets next to each other, source on the left.

Look at them. The checks catch a measurable fault; the sheets catch the rest (wrong crop, a colour
shift, a stretched picture).

## The checks

| Check | Passes when | Fails when | Warns when |
|---|---|---|---|
| [`duration`](#duration) | output and source lengths differ by 100 ms or less | more than 100 ms | never |
| [`frame_count`](#frame_count) | the output has exactly the expected number of frames | any other number | never |
| [`output_combing`](#output_combing) | combing is within the limit for the action | combing is over the limit, for `none`, `ignore_rff`, `decimate`, `ivtc` and `hybrid` | over the limit, for `bob` |
| [`audio_alignment`](#audio_alignment) | the audio starts and ends within 20 ms of the source's, and the two differ by 10 ms or less | otherwise | never |
| [`video_start_offset`](#video_start_offset) | the first video frame is within 1 ms of the source's | more than 1 ms | never |
| [`sixty_i_decimated`](#sixty_i_decimated) | no 60i content was output at 23.976 | never | a `hybrid` recipe with residual segments |

The audio check is left out when the recipe has no default audio track that is being copied.

### `duration`

**Rule:** the length of the output against `source.duration_s` in the recipe (the length of
`source.mkv`). Fail if they differ by more than 100 ms.

**On a fail.** The output is probably truncated, or the video and the audio ended at different
times. Look at `titles/<n>/logs/` for the `encode` and `mux` logs. Re-run `mux --force`; if it
fails again, `encode --force` to rebuild the video. Check `titles.json` for `demux_trim_mismatch:
true`, which would mean the source itself is short against the disc.

### `frame_count`

**Rule:** the output's frame count (counted from its packets, never from the header fields, which
can be wrong for a 59.94 fps file) against the count worked out from the cadence:

| `plan.action` | Expected frames |
|---|---|
| `ignore_rff` | the source's coded frames (`source.frames_coded`) |
| `bob` | twice the frames of the repeat-flag-applied source (`2 × source.frames_rff`) |
| `decimate`, and `ivtc` or `hybrid` when the output rate is below the stream rate | the repeat-flag-applied source's frames, minus one in every full group of five |
| anything else (`none`, and `ivtc` or `hybrid` at the stream rate, which only a PAL title can have: an NTSC recipe is refused, see [recipe.md](recipe.md#planaction)) | the repeat-flag-applied source's frames (`source.frames_rff`) |

It fails if the numbers differ at all. A recipe from an older `classify` that has no
`source.frames_*` makes `qc` stop with an error telling you to run `classify` again.

**On a fail.** The action does not match what the script did, or the filter graph changed the frame
count. Read `manifest.json`'s `frames` (the number the filter produced) and `plan.output_fps`. If you
edited the recipe by hand, check that `plan.output_fps` fits the action
([recipe.md](recipe.md#planaction)). Otherwise the title may have been classified wrongly: look at
the sheets, and see [troubleshooting.md](troubleshooting.md).

### `output_combing`

**Rule:** `qc` runs ffmpeg's `idet` filter over the output and measures the share of frames it
judges combed. The limit depends on the action:

- `none`, `ignore_rff`, `decimate`: at most **0.5%**. Anything over is a **fail**: these outputs
  should have none.
- `ivtc`, `hybrid`: at most `cadence.evidence.residual_percent` plus **1.0** percentage points. Over
  that is a **fail**. A hard-telecine title may leave up to about 1% that the repair is allowed
  to clean.
- `bob`: at most 0.5%, but over it is a **warn**, not a fail.

**On a fail.** Combing in the output means the title was probably given the wrong treatment: a
film treated as progressive, or an interlaced title missed. Look at `sheet_output.png` for the
teeth on moving edges. Check `cadence.reason` and the `evidence` in the recipe
([cadence.md](cadence.md#how-to-read-evidence)). If the classifier was wrong, set `plan.action` by
hand with `cadence.override: true`, and run `filter`, `encode`, `mux` and `qc` again.

### `audio_alignment`

**Rule:** `qc` decodes the first 10 seconds and the last 10 seconds of the default audio track of
both the source and the output, and finds how far the output's audio is shifted from the source's
by cross-correlation. The check fails if either shift is more than 20 ms, or if the two shifts
differ by more than 10 ms (which would mean the audio drifts).

Audio is copied, not re-encoded, so a healthy output shows a shift of 0.0 ms at both ends. This
check cannot see a *video* shift (see the next check). It catches the wrong audio track being used,
or a damaged or truncated one.

**On a fail.** Check the track list in `recipe.json` (`tracks.audio`): the default track, and the
track ids, which are `mkvmerge` ids in `source.mkv` (run `mkvmerge -J source.mkv` to see them).
Then `mux --force`. A constant shift of the same size at both ends points to the mux; a growing
difference points to the source's audio, which should be looked at in `source.mkv` directly.

### `video_start_offset`

**Rule:** the time of the output's first video frame against the time of `source.mkv`'s first
decoded frame, both read by ffprobe. Fail if they differ by more than 1 ms.

This is the check for a constant lip-sync offset. The encoded video begins at time zero, but the
source's first frame often does not (106 ms and 67 ms were seen), so `mux` shifts the video to
match. The audio check cannot see this, and the 100 ms duration check misses most of it. The
check is structural: it compares the first frames' times, not the pictures.

`mux` runs the same comparison on the partial output before it renames it, so a bad offset normally
fails there with exit 1. `qc` repeats it so that an output that was changed after muxing is still
caught.

**On a fail.** Look at `source.first_pts_ms` in the recipe: it should be the time of the first
decoded frame of `source.mkv`, not the container's start time. Run `classify --force` to measure it
again (a hand-edited recipe is backed up), then `mux --force`.

### `sixty_i_decimated`

**Rule:** a **warn**, never a fail. It applies only to `hybrid` recipes, where video-made stretches
(the recipe's `residual_segments`) are output at 23.976 frames per second. It reports how many
seconds that is: "*N* s of 60i content output at 23.976 (judder expected)". With no segments, or any
other action, it passes.

The classifier never writes `hybrid`, so in this version the warn appears only on a recipe you
set by hand, which is how a [mixed title](usage.md#mixed-titles-and-exit-2) is continued. It does
**not** fire for a credit crawl that field-matching cleaned up: such a title has no residual
segments to count, so judder there stays unreported ([cadence.md](cadence.md#60i-inside-film-titles)).

**On a warn.** Nothing is broken. Decide whether the judder in those stretches matters. If it
does, `bob` for the whole title is the other choice ([recipe.md](recipe.md#worked-example-a-mixed-title)).

## What QC does not check

- It does not compare the *content* of the output with the source: a filter fault that keeps the
  timing and the frame count right (none was seen in testing) would pass.
- It cannot see judder from 60i content inside a film that was IVTC'd.
- It does not check subtitles or chapters; `mux` keeps them as they are.
- The thresholds are design values that have not been tested on a corpus
  ([cadence.md](cadence.md#thresholds-and-their-validation-status)).
