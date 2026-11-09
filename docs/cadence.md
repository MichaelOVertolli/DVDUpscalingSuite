# Cadence: what the classifier decides, and how

This page explains why `dvdup` measures each title before it filters it, what it measures, and how
to read and override the result. It assumes you have never heard of telecine.

## Background: why DVDs need this

A **film** is shot at 24 frames per second (in practice 23.976). A **video camera** in North America
records 59.94 *fields* per second: a field is every second line of a picture, and each field is a
separate moment in time. An NTSC DVD stores 29.97 frames per second, each frame being two fields
woven together. Getting film onto that format, and getting back out of it, is the whole problem.

**Telecine** is how film becomes 29.97 frames per second. Four film frames (call them A B C D) are
spread across ten fields, so that some film frames are shown for two fields and some for three: the
"3:2 pattern". The result is five video frames for every four film frames. Of those five, two mix
the lines of two different film frames. That mix is called **combing**: on anything that moves, the
edges grow thin horizontal teeth where the two sets of lines disagree.

There are two ways a disc carries a telecined film:

- **Soft telecine.** The disc stores the 24 clean frames per second, plus a flag on some of them
  (`repeat_first_field`, "RFF") that tells the player to repeat a field when it plays the disc. The
  stored pictures are clean; only the playback adds the pattern. To recover the film, ignore the
  flags.
- **Hard telecine.** The pattern is baked into the stored frames. Two of every five are combed. To
  recover the film, **IVTC** (inverse telecine) is needed: *field matching* re-pairs the fields that
  belong together, which rebuilds the original film frames, and *decimation* then drops the one
  frame in five that is left over as a duplicate, which gives 23.976 frames per second again.

Video-shot material (live events, many TV shows, music videos) is **interlaced**, often called **60i**: sixty fields per second, each a different moment,
stored two to a frame. There is no film underneath. The right treatment is to **deinterlace** it to
59.94 frames per second, which is called *bobbing*: every field becomes a frame, and the missing
lines are filled in by interpolation. `dvdup` uses QTempGaussMC for this.

The two treatments are not interchangeable. IVTC on video throws away half the motion. Bobbing a
film gives 59.94 frames per second made of 3:2-repeated film frames, and a deinterlacer that blends
fields on a hard-telecined film makes ghosts. A wrong answer is also hard to see: a film run
through a 60 fps bob looks fine on a phone and wrong on a television. So `dvdup` does not guess from
the container's flags. It **measures the pictures**, and then checks its own answer by attempting
the fix and counting what is left.

## The kinds of title

`cadence.kind` in the recipe says which one a title is. `plan.action` is what will be done about it.

| `kind` | What the title is | `plan.action` | Output rate |
|---|---|---|---|
| `progressive` | No fields to fix. Two shapes: true 29.97 progressive video, or 14.985 progressive content doubled to 29.97 | `none` | the stream's own rate, 29.97 |
| `soft_telecine` | Clean film frames with repeat-field flags | `ignore_rff` | 23.976 |
| `hard_telecine` | Film with the 3:2 pattern baked in | `ivtc` | 23.976 |
| `interlaced` | True 60i video | `bob` | 59.94 |
| `deinterlaced_telecine` | Hard telecine that was deinterlaced when the disc was made: progressive frames with one duplicate in every five | `decimate` | 23.976 |
| `mixed` | Film and video in the same title, confidently measured | `manual` | (you choose) |
| `ambiguous` | The measurements are inconclusive or contradict each other | `manual` | (you choose) |

Notes on the less obvious ones:

- **`progressive`, two shapes.** Most progressive titles are true 29.97 progressive video. But some
  are 14.985 frames-per-second content stored with every frame repeated, which makes 29.97 and
  gives the picture a stutter that was authored in. In that shape, about half the frames repeat their predecessor. `dvdup`
  passes both through at 29.97 and never decimates the second to 14.985: dropping the repeats
  would change the title's rate. When it sees the doubled shape, the recipe's `reason` says so.
- **`deinterlaced_telecine`, one duplicate in five.** Someone deinterlaced a telecined master at
  authoring time, leaving 29.97 progressive frames with a baked-in stutter: converting 30 frames
  per second back to 24 means removing six a second, one in every five. No combing detector sees it,
  since every frame is progressive, so it needs its own test. Recovery is decimation only. The
  fields that were lost cannot be restored, so the result is good, though not as good as IVTC on
  the original would have been.
- **`mixed` is not a failure.** It means the measurements are confident, and they disagree across
  the timeline: this stretch is film, that stretch is video. `ambiguous` means no description
  is trustworthy. In this version both stop and wait for you. [Mixed titles](#mixed-titles) says what
  to do.

## The procedure

The decision uses three sources, in order, and every number it compares against lives in one file,
`src/dvdup/thresholds.py` ([below](#thresholds-and-their-validation-status)).

### 1. The prior (cheap, evidence only)

`ffprobe` reads three flags from every frame of the demuxed MKV: `interlaced_frame`,
`top_field_first` and `repeat_pict`. Their shares are stored as `flag_interlaced_percent`,
`flag_tff_percent` and `flag_rff_percent`. The flags describe what the authoring tool *claimed*,
not what the pixels do, so they are never the decision. The one use is the soft-telecine test
(below): a high share of repeat-field flags on a title with no combing.

### 2. Pass 1: measure with `idet`

ffmpeg's `idet` filter examines every frame and reports, per frame, whether it looks like two
fields woven from different moments (and which field comes first), and whether a field repeats the
previous frame's. `dvdup` records the per-frame lines in `analysis/idet.csv.gz`. It does not use
`idet`'s end-of-run summary for any decision, because that summary is printed twice, with the first
block all zeros. (It keeps the summary as evidence in `analysis/idet_summary.txt`.)

From the per-frame lines it derives:

- `interlaced_percent`: the share of frames judged combed over several frames (top-field-first or
  bottom-field-first);
- `repeated_percent`: the share of frames where `idet` sees a repeated field;
- `field_order_consistency`: the larger of the top-field-first and bottom-field-first counts as a
  share of both. A title whose field order flips partway through scores low;
- `interlaced_segments`: every second of the title is a bucket, and a bucket with at least half its
  frames combed is "interlaced"; adjacent buckets are merged.

### 3. The early exits

If `interlaced_percent` is at most 1% **and** the interlaced segments add up to at most 5 seconds,
the title has no combing, and `dvdup` does not need the field-matching pass. It then asks, in
order:

1. **Soft telecine?** If at least 45% of frames carry the repeat-field flag (`flag_rff_percent`,
   `rff_soft_min`), the title is `soft_telecine`: `ignore_rff`, 23.976. No pass 2 is run. (Pure
   3:2 soft telecine flags 50% of frames.)
2. **Partly soft telecine?** From 1% (`rff_partial_min`) up to, but not including, 45%, the title is
   partly soft-telecined film and partly video. `ignore_rff` would stretch the video sections and
   `none` would leave the film sections combed, so the title is `mixed`, `manual`, exit 2, with
   `detected_pattern` `partial rff` and a `reason` that names version 2's per-range variable
   frame rate. No pass 2 is run.
3. **Deinterlaced telecine?** Otherwise it runs a quick version of pass 2 with no field matching
   and applies the duplicate test (below). A score of at least 0.30 that also passes the phase
   test is `deinterlaced_telecine`: `decimate`, 23.976. A score of at least 0.30 that fails the
   phase test is `ambiguous`, `manual`, exit 2.
4. **Otherwise `progressive`**: `none`, at the stream's rate. If at least 40% of frames repeat their
   predecessor, the reason names the doubled-rate shape.

### 4. The guards

A title that did not exit early has combing. If `field_order_consistency` is below 0.85, the field
order flips and the title is `ambiguous` straight away: it needs a person. (Combing with no field
order at all cannot come from a real `idet` table, since the combed frames are by definition
top-field-first or bottom-field-first; if the table says so, `classify` fails with an error about
an inconsistent table rather than choosing a class.)

### 5. Pass 2: verify by attempting the fix

For a combed title, `dvdup` runs the repair and counts what is left. The pass-2 script (a
VapourSynth script, run by `classify`) opens the source with the repeat-field flags applied, tells
VapourSynth which field comes first (the dominant order from pass 1), runs the field matcher
(`vivtc.VFM`), and runs the decimator in dry-run mode (`vivtc.VDecimate`). For every frame it
records whether the matcher still found it combed, plus the decimator's difference numbers. The
table is `analysis/match.csv.gz`. From it:

- `residual_percent`: the share of frames still combed after field matching;
- `residual_segments`: seconds with at least 20% of frames still combed, joined when less than a
  second apart, and padded by half a second each side, measured on the 30000/1001 frame grid of
  the repeat-flag-applied clip;
- `combed_run_length_histogram`: how many runs of 1, 2, 3, ... consecutive combed frames there were;
- `video_sourced_percent`: frames inside the residual segments, as a share of all frames;
- `duplicate_period_score` and `near_duplicate_percent`, below.

**The thresholds come from VFM's numbers, not from ffmpeg's `fieldmatch` filter.** The two
measures disagree by a lot on real material. On the burned-in 60i credit crawl of one film,
VFM found 0 combed frames in 6,295 where ffmpeg's measure found 37 to 45% in the same windows; on a
TV episode's broken-cadence film body, VFM found 0 to 0.8% per 20-second window and ffmpeg about 1
to 9%. Both agree on pure 60i (85 to 100%). Every threshold is therefore set against VFM's numbers,
and a figure measured with ffmpeg's filter cannot be compared with them.

### 6. The decision after pass 2

Let "quiet" mean `residual_percent` is at most 1% and the residual segments add up to at most 10
seconds. For NTSC:

| Condition | Verdict |
|---|---|
| quiet, and `repeated_percent` between 12% and 30% | `hard_telecine`, `ivtc`, 23.976 |
| `residual_percent` at least 20% | `interlaced`, `bob`, 59.94 |
| residual at most 1% but more than 10 s of residual segments, **or** residual between 1% and 20% with the combed frames clustered (at least half of them in runs of 3 or more) | `mixed`, `manual` |
| anything else | `ambiguous`, `manual` |

For PAL, a quiet title is `hard_telecine`, `ivtc`, at 25 frames per second ("2:2": two fields to a
film frame, with no decimation), and a title of at least 20% residual is `interlaced` at 50. **The
PAL rows are implemented but have never been run on a real disc.**

The last row matters most. A residual between 1% and 20% that is not clustered falls between "safe
to field-match" and "safe to bob", and the correct action is to refuse rather than guess.

`confidence` is a number from 0 to 1: the smallest margin by which any measured value clears the edge of the
rule that fired, as a fraction of that edge. It is 0 for `mixed` and `ambiguous`. A confidence
near 0 on a decided title means a value is close to a threshold.

**The decision is deterministic.** The same `analysis/` tables always produce a byte-identical
recipe. `dvdup classify --verify-only` re-runs the decision from those tables without measuring,
which is how you try a threshold change quickly.

### The duplicate test

For a progressive title, a 5-frame period shows up as one frame that nearly equals its predecessor.
The decimator reports a total pixel difference between each frame and its neighbour. Frame *n* counts
as a **near-duplicate** when its difference from its predecessor is at most 0.3 times the larger of
the differences recorded for its two neighbours (`near_dup_ratio`, 0.3). The test is relative to
the neighbours because duplicate frames on a DVD are not identical after compression, so a fixed
"nearly zero" bound fails. The first and last frames never qualify.

The title is cut into non-overlapping windows of 5 frames from frame 0 (full windows only), and
`duplicate_period_score` is the share of windows that hold **exactly one** near-duplicate.

- A deinterlaced telecine has one duplicate in every 5 frames, so a high share of its windows
  hold exactly one: the score is high.
- 14.985 fps content doubled to 29.97 repeats every second frame, so a 5-frame window holds two or
  three near-duplicates, never one. The score stays near zero while `near_duplicate_percent` is
  near 50%.
- A truly progressive title has few near-duplicates at all.

**The phase test.** A score alone does not prove a 1-in-5 pattern: random near-duplicates (static
shots, noisy compression) also put exactly one near-duplicate in many windows, and a density of
about 9 to 36% reaches a score of 0.30 or more by chance. A real pattern puts its duplicates at one
position in the cycle of five. `duplicate_phase_share` measures that: the title is cut into blocks
of 100 frames (`phase_block_frames`, about 3.3 seconds, short enough to follow an edit that moves
the phase); in each block the near-duplicates that sit on the block's most common position (frame
number modulo 5) are counted; the share is that count over all near-duplicates in all blocks. A
title that passes the score needs a share of at least 0.55 (`phase_share_min`). Otherwise it is
`ambiguous`, `manual`, exit 2, and the `reason` gives both numbers. If the evidence has no phase
share (a recipe from before this version), the phase test is skipped.

Calibration, on the captured fixtures and on constructed series (every value is still unverified
on a wider corpus):

- `deinterlaced_telecine-a` is the only fixture that reaches the phase test: score 0.607, phase
  share 0.861, which clears 0.55 by 0.311.
- A constructed aperiodic series at 20% near-duplicate density (18,000 frames) scores 0.42, which
  passes the score, and has a phase share of 0.313: 0.237 below the cut-off, so `ambiguous`. Across
  20 seeds per density, the worst share among series that pass the score was 0.386 at 9% density
  (0.164 below), and 0.318 at 20%.
- A true 1-in-5 series whose phase moves every 60 frames scores 0.75 and has a share of 0.694
  in the test (0.675 in calibration, 0.125 above), and decimates.
- The other fixtures never reach the phase test: `progressive-a` scores 0.013, and the combed
  fixtures take the field-matching route.

## How to read `evidence`

`cadence.evidence` in the recipe holds every number the decision used, so you can check it. Fields
are `null` when that measurement was not made (for example, there is no `residual_percent` when
pass 2 ran without field matching).

| Field | Meaning |
|---|---|
| `flag_interlaced_percent`, `flag_rff_percent`, `flag_tff_percent` | The prior: shares of frames with ffprobe's `interlaced_frame`, `repeat_pict` and `top_field_first` flags. |
| `interlaced_percent` | Pass 1: share of frames `idet` judges combed. Near 0 for soft-telecined or progressive titles; high for 60i, and 99.97% on the `hard_telecine-a` fixture. |
| `repeated_percent` | Pass 1: share of frames with a repeated field. Both hard-telecine fixtures measure about 23%. |
| `field_order_consistency` | Pass 1: 1.0 means the field order never changes. Below 0.85, `ambiguous`. |
| `interlaced_segments` | Pass 1: stretches that are mostly combed, with start and end in seconds and frames. |
| `residual_percent` | Pass 2: share of frames still combed after field matching. Near 0 means field matching worked. |
| `residual_segments` | Pass 2: stretches where combing survived. On a `mixed` title, this is where the video is. |
| `combed_run_length_histogram` | Pass 2: run length of consecutive combed frames, mapped to how often it occurs. Isolated single frames suggest field-matching misses; runs of several suggest real video-made content. |
| `duplicate_period_score` | The share of 5-frame windows holding exactly one near-duplicate. |
| `duplicate_phase_share` | The phase test: the share of near-duplicates that sit on one position modulo 5 within 100-frame blocks. `null` when there are no near-duplicates. |
| `near_duplicate_percent` | The share of all frames that are near-duplicates. |
| `video_sourced_percent` | Frames inside `residual_segments`, as a share of all frames. |
| `detected_pattern` | A short label for what was found: `rff 3:2 (soft)`, `partial rff`, `3:2`, `60i`, `1-in-5 duplicates`, `1-in-2 repeats (doubled rate)`, `film + video segments`, `none`; null for `ambiguous`. |
| `thresholds_version` | Which set of numbers produced this recipe. |

`cadence.reason` is one sentence saying which rule fired, with the numbers. Read it first.

## Thresholds and their validation status

**Every value below is unverified on a wider corpus.** They were set from the original design, from
hand measurements on a few discs, and from fitting seven captured, hand-labelled titles from five
discs. On those seven, the classifier agrees with the labels: that shows the rules fit that data,
not that they hold on your collection. Testing them on a corpus of at least ten more titles is
the next step. Treat a verdict as a strong hint, and read the evidence when it matters. When you
change a value, the recipe's `thresholds_version` should change with it.

The fixtures are named by class: `soft_telecine-a`, `hard_telecine-a`, `hard_telecine-b`,
`deinterlaced_telecine-a`, `progressive-a`, `interlaced-a`, `mixed-a`. The current version string
is `2026-11-09.u6`.

### Stage 4: the early exits

| Value | Setting | What it does | Status |
|---|---|---|---|
| `early_exit_interlaced_max` | 1.0 % | `interlaced_percent` at or below this: no combing | From the original design. The early-exit fixtures measure 0.03% (`soft_telecine-a`) and 0.5% (`progressive-a`). |
| `early_exit_interlaced_segment_s_max` | 5.0 s | Total seconds of interlaced segments an early-exit title may carry | **An allowance added during implementation.** The design said none. See below. |
| `rff_soft_min` | 45 % | `flag_rff_percent` at or above this: soft telecine | Replaces the design's 30%, which let a partly soft-telecined title through as soft. `soft_telecine-a` measures 49.999%. |
| `rff_partial_min` | 1 % | `flag_rff_percent` from this up to `rff_soft_min`: `mixed`, `manual` | Added with the 45% change. Every non-soft fixture measures 0. |
| `near_dup_ratio` | 0.3 | The near-duplicate rule (above) | Fitted on two fixtures; equal to the fixtures' summaries. |
| `duplicate_period_min` | 0.30 | `duplicate_period_score` at or above this: deinterlaced telecine | Fitted on two fixtures: `deinterlaced_telecine-a` scores 0.607 and `progressive-a` 0.013. Replaces the design's 0.8. |
| `phase_block_frames`, `phase_share_min` | 100 frames, 0.55 | The phase test (above): a title that passes the duplicate score needs this share of near-duplicates on one phase per block | Calibrated on one fixture and constructed series: see the phase test. |
| `doubled_rate_min` | 40 % | `near_duplicate_percent` at or above this: the reason names the doubled-rate shape | Wording only; it never changes the kind. `progressive-a` measures 50.0%. |

### Stage 4: the guards and pass 2

| Value | Setting | What it does | Status |
|---|---|---|---|
| `field_order_consistency_min` | 0.85 | Below this: `ambiguous` | From the design. The fixtures that reach it measure 0.9993 to 1.0. |
| `hard_telecine_residual_max` | 1.0 % | At or below this, field matching fixed the title | From the design. `hard_telecine-a` measures 0.000%, `hard_telecine-b` 0.144%. |
| `residual_segment_s_ignore` | 10.0 s | Seconds of residual segments a title may carry and still be `hard_telecine` | **An allowance added during implementation.** The design said none. See below. |
| `hard_telecine_repeated_min`, `hard_telecine_repeated_max` | 12 %, 30 % | The `repeated_percent` band for 3:2 | From the design. The two hard-telecine fixtures measure 23.1% and 23.0%. |
| `interlaced_residual_min` | 20 % | At or above this: true interlaced | From the design. `interlaced-a` measures 96.9%. |
| `clustered_run_min`, `clustered_mass_min` | 3 frames, 0.5 | A residual between 1% and 20% is `mixed` when this share of combed frames sit in runs of at least this length | From the design's clustered-versus-isolated rule. `mixed-a` measures 7.9% residual with 73% of its combed frames in runs of 3 or more. |
| `interlaced_bucket_min` | 0.50 | A 1-second bucket with this share of combed frames is an interlaced segment | From the design. |
| `residual_bucket_min` | 0.20 | The same for residual segments | From the design. |
| `residual_gap_s`, `residual_pad_s` | 1 s, 0.5 s | Residual segments closer than this merge; each is padded by this | From the design. |

### Other stages: probe, demux, mux and QC

| Value | Setting | What it does | Status |
|---|---|---|---|
| `too_short_s` | 60 s | `probe` rejects titles shorter than this | A convenience value, fixed in the code. |
| `demux_duration_tolerance_s` | 0.5 s | `demux` retries with `-trim 0` beyond this difference | Moved from the design into the file. |
| `qc_duration_tolerance_ms` | 100 ms | The `duration` check, and the mux guard | From the design. |
| `output_comb_tolerance` | 0.5 % | Combing allowed in a clean output | From the design. ffmpeg `idet` found 0 combed frames in three hand-run outputs. |
| `output_comb_margin_points` | 1.0 points | Allowed combing above `residual_percent` for `ivtc` and `hybrid` | From the design. |
| `audio_lag_max_ms`, `audio_drift_max_ms` | 20 ms, 10 ms | The `audio_alignment` check | From the design. |
| `video_start_offset_max_ms` | 1 ms | The `video_start_offset` check, and the mux guard | A structural check on the first frame's time; not calibrated on a corpus. |

### Why the two allowances exist

Every captured early-exit title has a few isolated one-second stretches where `idet` guesses wrong:
2 seconds on `progressive-a`, 3 on `deinterlaced_telecine-a` and 3 on `soft_telecine-a`. A rule of
"no interlaced segments at all" would have pushed all three out of the early exit and into `mixed`
or `ambiguous`. So up to 5 seconds are tolerated. In the same way, `hard_telecine-b` has three
isolated stretches of 2 seconds each (6 seconds) where field matching misses; `mixed-a`, a real
mixed title, has 374 seconds. So up to 10 seconds of residual segments are tolerated before a
title with almost no residual stops being `hard_telecine`.

Both were accepted for this version as "not ideal, but good enough". They are the first things to
check against a larger corpus.

### One known gap in the duplicate test

The fixtures' duplicate scores come from the field-matched pass-2 graph. In real use, a title that
exits early runs the decimator with no field matching, so the live score for a title may differ
from the fixture's. Both fixtures have wide margins (0.607 and 0.013 against a cut-off of 0.30),
but the equivalence has not been measured on the real discs.

## The era prior

When you decide which discs to try first, the year helps. It is a hint, not a rule, and the
classifier does not use it.

- Television before the 1980s is nearly always telecined.
- Material from about 2005 on is usually soft-telecined film or true progressive.
- **About 1980 to 2005 is the mixed-methods zone**: material was shot on one format, edited on
  another and spliced back together, and live-action film often has video-made visual effects and
  titles. Expect `mixed` to cluster here.
- Animation is the worst case in any era.

## 60i inside film titles

This version outputs a telecined title (`hard_telecine`, `soft_telecine` and
`deinterlaced_telecine`) at 23.976 frames per second **throughout**. The film body is right. But a
credit crawl, a title card made on video, or a video insert inside a film is 60i: sixty distinct
moments a second. Output at 23.976 keeps less than half of them, and motion in those stretches
**judders**. This is the main known limit.

It reaches the output by two routes:

1. **Field-matched crawls.** A slow vertical credit scroll of thin text can be field-matched
   cleanly: the field matcher finds nothing combed. The title is classified `hard_telecine`, with
   **no residual segment**, and the crawl is IVTC'd like film and judders. Nothing in the
   classifier detects this, so no warning appears. In a hand-run test, the credit crawl of one film
   juddered this way.
2. **Video stretches that do comb.** These produce residual segments. If they are short enough
   to stay under the allowance ([above](#why-the-two-allowances-exist)), the title is still
   `hard_telecine`; the IVTC graph deinterlaces any frame that is still combed, but at 23.976.
   Longer ones make the title `mixed`, which stops.

**The per-title escape** is to set `plan.action` to `bob` (with `cadence.override: true`, so that
`classify` leaves it alone): the whole title at 59.94 frames per second, so the credits move
smoothly. The film body then carries the 3:2 pattern's repeated frames. Neither is perfect; they
trade one flaw for the other. See [recipe.md](recipe.md#overriding-the-classifier).

A hand-set `hybrid` recipe gets a QC warning, `sixty_i_decimated`, that reports how many seconds of
60i content were output at 23.976 ([qc.md](qc.md#sixty_i_decimated)). It does not appear for the
field-matched crawl of route 1, because that title has no residual segments to count. Giving each
section its own rate (a variable-frame-rate output) is planned for a later version.

## Mixed titles

A `mixed` title is, for example, a TV episode that is film in the body and video in the title card,
the visual effects and the credits. `dvdup` finds it from the pass-2 evidence: a residual that is
small overall, but made of runs of several combed frames. (Field-matching misses leave isolated single
frames; video content leaves runs.)

**In this version every `mixed` title stops.** `classify` writes the recipe with `plan.action:
manual`, the residual segments and the video-sourced share in `evidence`, and a `reason` saying so,
and exits 2. It never writes `hybrid` or `bob` for a mixed title. The reason is that choosing
between them depends on how much video there is and where, and no cut-off for that has been
validated yet. The intended answer, giving each stretch the rate it
was shot at, is planned for a later version.

To continue, edit `recipe.json` by hand: set `cadence.override` to `true`, and set `plan.action` to:

- `hybrid`: one rate, 23.976. The film is IVTC'd, and the stretches in `residual_segments` are
  deinterlaced with QTempGaussMC. The video-made stretches lose one frame in five and judder, and QC
  gives the `sixty_i_decimated` warning. Good when the body is film and the video part is short.
- `bob`: the whole title at 59.94. Good when most of the title is video. A film body then shows
  3:2-repeated frames.

[recipe.md](recipe.md#worked-example-a-mixed-title) has a worked example.

On the captured mixed episode (`mixed-a`) the classifier measured 7.9% residual, with 76
video-sourced segments holding 14.0% of the frames. A hand-set `hybrid` on a hand-run clip from the
same episode produced no combed frames in the output (0 of 4,894), and its 60i credit tail
juddered.

## The manual routes

The classifier is a measuring tool, and for a hard title a person with a viewer does better. In
order of how much you are taking over:

1. **Set the action in the recipe** (`cadence.override: true`). `hybrid` and `bob` for mixed titles
   are above. You can also correct a wrong class: for an `ambiguous` title you have identified as
   hard telecine, set `plan.action: ivtc`, `plan.rff: true` and the right `cadence.field_order`
   ([recipe.md](recipe.md)).
2. **Run the title through a manual IVTC editor.** Wobbly and Yatta are VapourSynth-community
   tools for exactly this: they exist because automatic field matching fails on real material.
   You mark the cadence by eye, the tool applies it, and you export the result. `dvdup` does not
   export to Wobbly and does not read its projects, so this route runs outside the pipeline:
   take `titles/<n>/source.mkv`, make a clean 23.976 or 59.94 file with the editor, then bring it
   back with `dvdup import`. An imported file should classify as progressive, and the stages after
   that proceed as usual. This hand-off has not been exercised.
3. **Use `dvdup` for everything around the hard part.** Rip, probe, demux and mux are separate
   commands, and the recipe is the only input to `filter`, so any stage can be done by something
   else and put back.

## What the classifier cannot see

- **Field-matchable 60i inside a film** (route 1 above).
- **Anything per range.** A single kind and a single rate are decided per title.
- **PAL.** Implemented, untested.
