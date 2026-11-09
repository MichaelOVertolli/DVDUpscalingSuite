# The recipe file

`titles/<n>/recipe.json` is the decision record for one title. `classify` writes it, and it is the
**only** input to `filter`: the generated VapourSynth script carries no setting that is not in the
recipe. It is plain JSON, written to be read and edited by a person. Reading it first is the best
way to see what `dvdup` is about to do, and why.

A recipe holds:

| Section | What it holds |
|---|---|
| `source` | Facts about `source.mkv`: size, pixel aspect ratio, frame rate, frame counts, the time of the first frame. |
| `cadence` | What the title is (`kind`), the evidence, `confidence` and `reason`, and the `override` switch. [cadence.md](cadence.md) explains them. |
| `plan` | What will be done: the action, the output frame rate, whether to apply the repeat-field flags, crop, resize and the QTempGaussMC settings. |
| `encode` | x265 settings: CRF, preset, bit depth, threads. |
| `tracks` | Which audio and subtitle tracks to carry, their names, languages and flags. |
| `output_name` | The output file's name (from `label`). |

The JSON schema is in [`docs/recipe.schema.json`](recipe.schema.json). A recipe is checked against
it every time it is read, and a bad one is refused with a message naming the field. Unknown fields
are errors too, so a misspelt key does not silently do nothing.

## Fields

The table below is generated from the schema by `scripts/gen_recipe_docs.py`. Do not edit it by
hand: change the model's descriptions and run the script again. Fields written in the form
`list of X` are lists, and `[]` in a name stands for one item of the list.

<!-- BEGIN GENERATED FIELD TABLE (scripts/gen_recipe_docs.py) -->
| field | type | default | description |
|---|---|---|---|
| `cadence` | Cadence | required |  |
| `cadence.confidence` | number | required |  |
| `cadence.evidence` | Evidence |  |  |
| `cadence.evidence.combed_run_length_histogram` | map of integer |  |  |
| `cadence.evidence.detected_pattern` | string \| null | null |  |
| `cadence.evidence.duplicate_period_score` | number \| null | null |  |
| `cadence.evidence.duplicate_phase_share` | number \| null | null | Share of near-duplicates on their block's most common position mod 5 (the phase test, D21); null when not measured. |
| `cadence.evidence.field_order_consistency` | number \| null | null |  |
| `cadence.evidence.flag_interlaced_percent` | number \| null | null |  |
| `cadence.evidence.flag_rff_percent` | number \| null | null |  |
| `cadence.evidence.flag_tff_percent` | number \| null | null |  |
| `cadence.evidence.interlaced_percent` | number \| null | null |  |
| `cadence.evidence.interlaced_segments` | list of Segment |  |  |
| `cadence.evidence.interlaced_segments[].end_frame` | integer | required |  |
| `cadence.evidence.interlaced_segments[].end_s` | number | required |  |
| `cadence.evidence.interlaced_segments[].start_frame` | integer | required |  |
| `cadence.evidence.interlaced_segments[].start_s` | number | required |  |
| `cadence.evidence.near_duplicate_percent` | number \| null | null |  |
| `cadence.evidence.repeated_percent` | number \| null | null |  |
| `cadence.evidence.residual_percent` | number \| null | null |  |
| `cadence.evidence.residual_segments` | list of Segment |  |  |
| `cadence.evidence.residual_segments[].end_frame` | integer | required |  |
| `cadence.evidence.residual_segments[].end_s` | number | required |  |
| `cadence.evidence.residual_segments[].start_frame` | integer | required |  |
| `cadence.evidence.residual_segments[].start_s` | number | required |  |
| `cadence.evidence.thresholds_version` | string \| null | null |  |
| `cadence.evidence.video_sourced_percent` | number \| null | null | Frames inside residual_segments / all pass-2 frames, % (the video-sourced share of a mixed title, D19). |
| `cadence.field_order` | "tff" \| "bff" \| "progressive" | required | Dominant pass-1 order; `progressive` only for the early-exit classes. std.SetFieldBased comes from here (tff -> 2, bff -> 1). |
| `cadence.kind` | "progressive" \| "soft_telecine" \| "hard_telecine" \| "interlaced" \| "deinterlaced_telecine" \| "mixed" \| "ambiguous" | required |  |
| `cadence.override` | boolean | false | true = a human set this; the classifier never touches it. |
| `cadence.reason` | string | required | One sentence: which rule fired. |
| `cadence.segments` | list of map of any \| null | null | Reserved for v2 per-range cadences (D6); unused in v1. |
| `disc_id` | string | required |  |
| `encode` | Encode |  |  |
| `encode.codec` | "x265" | "x265" |  |
| `encode.color` | "keep_601" \| "convert_709" | "keep_601" | convert_709 is reserved (D8) and rejected in v1. |
| `encode.crf` | number | 18 |  |
| `encode.depth` | 8 \| 10 | 10 |  |
| `encode.extra_args` | list of string |  | Appended last to the x265 argv. |
| `encode.frame_threads` | integer \| null | null |  |
| `encode.max_cache_mb` | integer | 4096 |  |
| `encode.pools` | integer \| null | null | x265 --pools; null = the CPU affinity count. |
| `encode.preset` | "ultrafast" \| "superfast" \| "veryfast" \| "faster" \| "fast" \| "medium" \| "slow" \| "slower" \| "veryslow" \| "placebo" | "medium" |  |
| `encode.threads` | integer \| null | null | VapourSynth core.num_threads. |
| `output_name` | string \| null | null |  |
| `plan` | Plan | required |  |
| `plan.action` | "none" \| "ignore_rff" \| "ivtc" \| "decimate" \| "bob" \| "hybrid" \| "segmented" \| "manual" | required |  |
| `plan.cleanup` | list of string |  | v2 (dering, dehalo, chroma_fix, dedot); must be empty. |
| `plan.crop` | [integer, integer, integer, integer] | [0, 0, 0, 0] | left, right, top, bottom; all even. |
| `plan.deinterlace` | map of map of boolean \| integer \| number \| string \| list of integer \| number \| map of map of boolean \| integer \| number |  | QTempGaussMC stage settings: {stage: {kwarg: value}}; enum values by name; a bobber as {"NNEDI3": {kwarg: value}}. |
| `plan.letterbox_crop` | boolean | false | v2 (automatic letterbox detection); must be false. |
| `plan.output_fps` | string | required |  |
| `plan.resizer` | "spline36" \| "lanczos" | "spline36" |  |
| `plan.rff` | boolean | required | bs.VideoSource rff: false for soft_telecine, true otherwise. |
| `plan.sharpen` | number | 0.0 | v2; must be 0. |
| `plan.target` | [integer, integer] \| null | null | Recomputed from crop + PAR; must equal that value if given. |
| `schema` | 1 | 1 |  |
| `source` | Source | required |  |
| `source.dar` | string | required |  |
| `source.duration_s` | number | required | ffprobe duration of source.mkv. |
| `source.first_pts_ms` | number \| null | null | pts of the first decoded frame (BestSource frame 0, the first line of its timecodes); the mux --sync value. |
| `source.frames_coded` | integer \| null | null | BestSource frame count with rff=False. |
| `source.frames_rff` | integer \| null | null | BestSource frame count with rff=True. |
| `source.par` | string | required | Pixel aspect ratio, e.g. 8:9 (NTSC 4:3) or 32:27 (NTSC 16:9). |
| `source.path` | string | "source.mkv" |  |
| `source.resolution` | [integer, integer] | required |  |
| `source.standard` | "ntsc" \| "pal" | required |  |
| `source.stream_fps` | string | required |  |
| `title` | integer | required |  |
| `tracks` | Tracks |  |  |
| `tracks.audio` | list of AudioTrack |  |  |
| `tracks.audio[].codec` | string | "" |  |
| `tracks.audio[].copy` | boolean | true |  |
| `tracks.audio[].default` | boolean | false |  |
| `tracks.audio[].id` | integer | required | mkvmerge track id in source.mkv. |
| `tracks.audio[].lang` | string | "und" |  |
| `tracks.audio[].name` | string | "" |  |
| `tracks.chapters` | boolean | true |  |
| `tracks.subtitles` | list of SubtitleTrack |  |  |
| `tracks.subtitles[].copy` | boolean | true |  |
| `tracks.subtitles[].default` | boolean | false |  |
| `tracks.subtitles[].forced` | boolean | false |  |
| `tracks.subtitles[].format` | "vobsub" | "vobsub" |  |
| `tracks.subtitles[].id` | integer | required | mkvmerge track id in source.mkv. |
| `tracks.subtitles[].lang` | string | "und" |  |
| `tracks.subtitles[].name` | string | "" |  |
| `tracks.subtitles[].ocr` | boolean | false |  |
<!-- END GENERATED FIELD TABLE -->

## Rules the recipe must follow

The checks run when the recipe is read, so a mistake fails early:

- `plan.crop` is four numbers (left, right, top, bottom), all even.
- `plan.target` is worked out from the source size, the crop and the pixel aspect ratio (4:3 gives
  1440×1080, 16:9 gives 1920×1080). Leave it out, or make it match.
- `plan.cleanup` must be empty. The cleanup filters belong to a later version.
- `plan.sharpen` must be `0` and `plan.letterbox_crop` must be `false`: nothing reads either in
  this version, so a value that would do nothing is refused, with a message naming version 2. To
  remove letterbox bars, set `plan.crop` by hand.
- `plan.action` of `segmented` is rejected for the same reason.
- `plan.output_fps` must fit `plan.action` and the stream rate (`source.stream_fps`). The rule is
  in [the table below](#planaction). An output rate that does not fit is refused when the recipe
  is read, instead of failing at the mux after hours of encoding. The message names the action, the
  stream and the reason, and gives the rate to use: for example, `plan.output_fps 30000/1001 does
  not fit plan.action 'bob' on a 30000/1001 stream: bob doubles the rate (one frame per field); use
  60000/1001`.
- An action that runs QTempGaussMC (`ivtc`, `bob` or `hybrid`) needs `cadence.field_order` to be
  `tff` or `bff`. `progressive` is refused: QTempGaussMC cannot work on a clip tagged progressive.
- `plan.deinterlace` takes only the known QTempGaussMC stages and settings; the output rate is not
  among them. It comes from `plan.action`, so `motion_blur.fps_divisor` is refused.
- `tracks.audio` needs exactly one default track among the copied ones. `ocr` on a subtitle
  track must be `false`.
- `encode.color` is `keep_601`. `convert_709` is in the schema but `encode` refuses it in this
  version.

## Overriding the classifier

The classifier is only a proposal. Edit the recipe whenever you know better, with three knobs.

### `cadence.override`

Set it to `true` when you have edited the recipe and want it kept. A recipe with
`cadence.override: true` is **never** touched by `classify`: it prints that it is leaving it alone
and returns the recipe as it is, even with `--force`. Without the flag, a re-run of `classify` can
write a different recipe over yours. It first saves the old one as `recipe.json.bak-<timestamp>`,
so nothing is lost, but your edit is no longer the current recipe.

### `plan.action`

This is the decision itself. The values you can set by hand are `none`, `ignore_rff`, `ivtc`,
`decimate`, `bob`, `hybrid` and `manual` (which makes `filter` and `encode` stop with exit 2). When
you change the action, also check the fields that go with it:

| `plan.action` | `plan.output_fps` | `plan.rff` | `cadence.field_order` |
|---|---|---|---|
| `none` | the stream rate (`30000/1001` on NTSC) | `true` | any |
| `ignore_rff` | `24000/1001` on an NTSC stream (`30000/1001`); the stream rate otherwise | `false` | any |
| `ivtc` | `24000/1001` on NTSC; on PAL (2:2, no decimation) the stream rate, `25/1`, which is not checked | `true` | `tff` or `bff` (the title's real field order) |
| `decimate` | four fifths of the stream rate (`24000/1001` on NTSC) | `true` | any |
| `bob` | twice the stream rate (`60000/1001` on NTSC) | `true` | `tff` or `bff` |
| `hybrid` | `24000/1001` on NTSC; on PAL the rate is not checked | `true` | `tff` or `bff` |
| `manual` | any (not checked) | any | any |

The old rule let an NTSC `ivtc` or `hybrid` recipe keep the stream rate `30000/1001`. That is now
refused: IVTC recovers the film frames at `24000/1001`, and the stream rate would keep the
repeated fields. The stream rate comes from `source.stream_fps`, which `classify` measures from
`source.mkv`; "NTSC" here means a `30000/1001` stream.

`plan.output_fps` is what the encoder and the file's frame durations use, and it decides whether
the 1-in-5 decimation step runs, so it must agree with the action. `plan.rff` says whether the
source's repeat-field flags are applied when the video is opened: `false` for a soft-telecined
title (they are ignored, which gives the clean film frames), `true` for the rest.

### `encode.preset`

The x265 preset for this title. The default is `medium`. A slower preset gives a smaller file and
takes longer; `dvdup encode --preset NAME` overrides it for a single run without editing the
recipe ([usage.md](usage.md#encode)). Other `encode` fields work the same way: `crf`,
`depth`, `threads`, `pools`, `frame_threads`, `max_cache_mb` and `extra_args`, which is appended
last to the x265 command. The thread fields are per machine, and do not change the filtered video.

### After you edit

Run the stages that follow, in order: `filter`, `encode`, `mux`, `qc`. Each notices that the recipe
changed and redoes its work, except that `encode` redoes its work only when the recipe change
reaches the video: it re-runs when the generated `script.vpy` changes (crop, action, output rate
and the other fields that go into the script) or when the x265 settings change (`encode.crf`,
`depth`, `extra_args`, `preset`, and so on). A change to a track's language, name or default flag,
to `copy: false`, or to `output_name` does not re-encode; `mux` runs again and picks the change
up. `mux` also refuses a `video.mkv` that was encoded from another script or other x265 settings
than the recipe gives now (the message says to run `dvdup filter` and `dvdup encode` again), so a
stale video cannot be paired with a new recipe. `classify` does not, because it is stamped on the source rather than
the recipe, and with `override: true` it would not touch the recipe anyway.

If you only change a title's name, use `dvdup label` instead. It updates both `titles.json` and
the recipe.

## Worked example: a mixed title

Suppose `classify` stops on a TV episode. Its recipe looks like this (shortened, and the numbers
are illustrative):

```jsonc
{
  "schema": 1,
  "title": 2,
  "source": { "stream_fps": "30000/1001", "duration_s": 1320.0, "par": "8:9", "dar": "4:3", ... },
  "cadence": {
    "kind": "mixed",
    "field_order": "tff",
    "confidence": 0.0,
    "reason": "Mixed: film with 2 video-sourced segments (11 s, 0.8% of frames, 0.84% residual combing); v1 stops here: v2's per-range VFR is the intended route, or a human may set plan.action hybrid or bob with cadence.override true.",
    "evidence": {
      "residual_percent": 0.84,
      "residual_segments": [
        { "start_s": 41.5,  "end_s": 47.0,  "start_frame": 1244,  "end_frame": 1409 },
        { "start_s": 612.5, "end_s": 618.0, "start_frame": 18357, "end_frame": 18522 }
      ],
      "video_sourced_percent": 0.8,
      "combed_run_length_histogram": { "1": 12, "3": 40, "6": 33 },
      ...
    },
    "override": false
  },
  "plan": { "action": "manual", "output_fps": "30000/1001", "rff": true, ... }
}
```

It was classified `mixed`, not `ambiguous`: the residual is under 1%, but it adds up to more than
10 seconds of segments and the combed frames come in runs (3 and 6 frames long), which means
video-made content rather than field-matching misses. The two segments are where the video is, in seconds from the start. You watch those
stretches in `titles/<n>/source.mkv` and choose.

**If the video is a short insert** (a title card, an effects shot), choose `hybrid`. The film is
IVTC'd to 23.976 and the segments are deinterlaced instead, at the same rate. Edit three fields:

```jsonc
"cadence": { ..., "override": true },
"plan": { "action": "hybrid", "output_fps": "24000/1001", "rff": true, ... }
```

Leave `field_order` (`tff` here) alone. The segments are read from `cadence.evidence`, so keep
`residual_segments`, and edit it if you want the deinterlaced stretches to be longer or shorter: a
segment is the range `[start_s, end_s)` in seconds (only those two numbers are used) on the 29.97
frame grid of the repeat-flag-applied clip. In the
result, those stretches lose one frame in five, and any 60i motion inside them judders. `qc` will
warn about it (`sixty_i_decimated`, [qc.md](qc.md#sixty_i_decimated)) and say how many seconds are
affected.

**If most of the title is video**, choose `bob` instead:

```jsonc
"cadence": { ..., "override": true },
"plan": { "action": "bob", "output_fps": "60000/1001", "rff": true, ... }
```

The whole title is deinterlaced to 59.94 frames per second, which is the video's true rate. The film
parts then show each film frame repeated in the 3:2 pattern, as they would on a television.

Then continue:

```sh
scripts/dvdup.sh filter <disc-id> --title 2
scripts/dvdup.sh encode <disc-id> --title 2
scripts/dvdup.sh mux <disc-id> --title 2
scripts/dvdup.sh qc <disc-id> --title 2
```

(or `scripts/dvdup.sh run <disc-id>`, which does these for every title and skips the ones that are
already done). The header of `script.vpy` shows which recipe it came from, by hash.
