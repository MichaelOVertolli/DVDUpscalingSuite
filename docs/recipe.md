# The recipe file

`titles/<n>/recipe.json` is the per-title decision record. The table below is generated from the
schema (`docs/recipe.schema.json`).

<!-- BEGIN GENERATED FIELD TABLE (scripts/gen_recipe_docs.py) -->
| field | type | default | description |
|---|---|---|---|
| `cadence` | Cadence | required |  |
| `cadence.confidence` | number | required |  |
| `cadence.evidence` | Evidence |  |  |
| `cadence.evidence.combed_run_length_histogram` | map of integer |  |  |
| `cadence.evidence.detected_pattern` | string \| null | null |  |
| `cadence.evidence.duplicate_period_score` | number \| null | null |  |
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
| `plan.letterbox_crop` | boolean | false |  |
| `plan.output_fps` | string | required |  |
| `plan.resizer` | "spline36" \| "lanczos" | "spline36" |  |
| `plan.rff` | boolean | required | bs.VideoSource rff: false for soft_telecine, true otherwise. |
| `plan.sharpen` | number | 0.0 |  |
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
