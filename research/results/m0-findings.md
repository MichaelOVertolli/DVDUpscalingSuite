# M0 findings: the DVD → 1080p chain run by hand on real titles

- **Plan:** `dvd-pipeline_3f9c2e71`, Unit 1 step 3. **Date:** 2026-11-04.
- **Image:** `dvdup:dev` (sha256:de76d83fa132), run with `--network none` on Docker Desktop (WSL2, 8 vCPUs). The ISOs were mounted read-only.
- **Decrypt:** the `scripts/survey_iso.sh` recipe (the archived key cache, then `dvdbackup -M` on the raw ISO, then the Stage 0 scrambled-sector check). All five discs: 0 cracked, 0 `Error cracking`, scrambled = 0.
- **Clips:** clips are named by class slug only. The disc and window map is private (`research/results/_private/m0-clips.md`).
- **Viewing:** the user watches every clip on a TV. The orchestrator appends those notes in §9.

| slug | class / plan action | source | clip | output |
|---|---|---|---|---|
| `soft-a` | soft_telecine / `ignore_rff` | 16:9 film, start of the feature | 180 s | 1920×1080, 23.976 |
| `soft-b` | soft_telecine / `ignore_rff` | the same title, in the last 10 min before the credits | 180 s | 1920×1080, 23.976 |
| `hard-a` | hard_telecine / `ivtc` | 16:9 film, TFF, field-shifted 3:2, ending in a 60i credit crawl | 210 s | 1920×1080, 23.976 |
| `hard-b` | hard_telecine / `ivtc` | 16:9 TV, BFF, clean 3:2 | 180 s | 1920×1080, 23.976 |
| `dtel` | deinterlaced_telecine / `decimate` | 16:9 TV, progressive 29.97 with one duplicate in five | 180 s | 1920×1080, 23.976 |
| `prog` | progressive / `none` | 4:3 native 29.97p video, LPCM audio | 180 s | 1440×1080, 29.97 |
| `intl` | interlaced / `bob` | 4:3 TFF 60i video, LPCM audio | 123.6 s (whole title) | 1440×1080, 59.94 |
| `mixed` | mixed / `hybrid` (D6 = A) | 4:3 TV episode tail: broken-cadence telecine, then a pure-60i credit tail, then film | 204 s | 1440×1080, 23.976 |

## 1. Headline results

1. **D7 passes: BestSource-direct stays, and no D2V stage is needed.** On the 2 h 16 min soft-telecined title, `bs.VideoSource(rff=False)` returns exactly the coded frames: 196,158 frames, identical to ffprobe's count. Its `timecodes` file equals ffprobe's frame pts to 0.0 ms on every frame. `rff=True` returns 245,197 frames, which is the coded frames plus half the `repeat_pict` count (196,158 + 98,077 / 2 = 245,196.5). The coded frames sit on a 23.976 grid: frame *k*'s pts is within ±25 ms of *k* × 1001/24000 across the whole title. So `rff=False` plus a constant 24000/1001 rate **does not drift**. Details are in §2.
2. **A/V sync: the chain as specified in Design → Stage 7 shifts video against audio.** `mkvmerge … video.mkv --no-video source.mkv` puts the encoded video at t = 0, but the source's first video frame is often later than the container's t = 0. On `soft-a` it was at 106 ms, so the first mux had video **106 ms early** against audio. The fix used for every output here is `--sync 0:<pts of the source's first decoded video frame, ms>` on the encoded video track. After it, the median video offset against the source is within ±9 ms on every clip, which is the 1-ms-rounded 3:2 timestamp jitter. The exception is `dtel`, at −25 ms, which is where decimated 24p frames fall in time (§5). The audio lag is 0.0 ms at both ends of every clip. The design's 100-ms duration guard does not catch this class of error (§5).
3. **VobSub: the colours survive, but the size does not.** The palette survives demux and mux byte-identically. But the VobSub CodecPrivate that ffmpeg's `dvdvideo` demuxer and Matroska muxer write has a `palette:` line and **no `size:` line**. On a 1080p video, a renderer with no 720×480 canvas draws the 720×480 bitmap unscaled: small, and off to the upper left. Re-muxing each track from an `.idx` with `size: 720x480` added fixes it (§3). Every output has the fix. One unfixed copy of `soft-a` is provided so the TV can be tested both ways.
4. **LPCM audio breaks the Stage 2 demux command.** `ffmpeg -f dvdvideo … -map 0 -c copy … x.mkv` fails with `No wav codec tag found for codec pcm_dvd` / `Could not write header`. Both LPCM titles needed `-c:a pcm_s16le`, a lossless repack of the 16-bit samples (§6).
5. **lsdvd lengths run 0.1% short of real time on NTSC.** lsdvd reports 2:16:13.300 (8173.300 s); the demuxed title is 8181.39 s. That is 8173.3 × 1001/1000 = 8181.47 s. A 0.5-s tolerance against lsdvd therefore fails every NTSC title longer than about 8 min 20 s (§6).
6. **x265 in the container allocates no thread pool unless `--pools` is given.** The log reads `No thread pool allocated, --wpp disabled`, and the encode ran at 1.1 fps at preset slow. With `--pools 7` it ran at 2.0 fps (slow) and 10–24 fps (fast). The recipe's `pools: null` default is therefore not usable on Docker Desktop (§7).
7. **VFM's residual combing is far lower than the survey's ffmpeg `fieldmatch,decimate,idet` residual on the same frames** (§4). On the 60i credit crawl of `hard-a`, VFM flagged 0 of 6,295 frames, where the survey's windows measured 37–45%. On `mixed`'s telecine body, VFM measured 0–0.8% per 20-s window, where the survey measured 1.3–8.8%. Both agree on pure 60i (85–100%). Thresholds from the ffmpeg survey do not transfer to the D4 = C backend.

## 2. D7: BestSource frame counts, rates and timestamps

Measured with `D:\ISOs\_m0\work\d7.py` against `ffprobe -select_streams v:0 -show_entries frame=pts_time,interlaced_frame,top_field_first,repeat_pict`. Each row is one file:
- the clip is `soft-a` (a stream copy of a 180-s window);
- "full" is the whole-title stream copy (Stage 2's command, no seek).

| | `soft-a` | full title |
|---|---|---|
| ffprobe coded frames | 4,317 | 196,158 |
| `repeat_pict = 1` frames | 2,158 | 98,077 |
| `interlaced_frame = 1` frames | 0 | 3 |
| `bs.VideoSource(rff=False)` `num_frames` / `fps` | 4,317 / 30000/1001 | 196,158 / 30000/1001 |
| `bs.VideoSource(rff=True)` `num_frames` / `fps` | 5,396 / 30000/1001 | 245,197 / 30000/1001 |
| expected `rff=True` (coded + RFF/2) | 5,396.0 | 245,196.5 |
| `rff=False` `timecodes` vs ffprobe pts, max abs | 0.0 ms | 0.0 ms |
| ffprobe pts vs *k* × 1001/24000, max abs | 41 ms (only the cut-end frame; ±25 otherwise) | 25.4 ms |
| the same deviation at every 10-min mark | – | −0.3 … +0.4 ms |

Findings:
- **The reported `fps` is the stream's 30000/1001 for `rff=False` too**, as on the synthetic clip in `vs-props.txt`. The output rate must come from the recipe. The `soft_telecine` script uses `std.AssumeFPS(fpsnum=24000, fpsden=1001)` and x265 `--fps 24000/1001`. Output: 4,317 frames in, 4,317 out, mean interval 41.708 ms.
- **Frame props on real DVD MKVs vary by disc.**
  - The soft-telecine title has **no `_FieldBased` and no `_DurationNum/_DurationDen`**, with `_Matrix/_Primaries/_Transfer = 2` (unspecified).
  - The BFF hard-telecine title has `_FieldBased = 1` and `_Matrix = 6`.
  - The TFF interlaced title has `_FieldBased = 2` and `_Matrix = 2`.

  The plan's "SetFieldBased from the recipe, always" and D8's "tag, never infer" are both necessary.
- **The pts step pattern** (rounded to the 1-ms MKV timebase) is 50/33/34/51 ms. 56 places in the title have a 67/16 or 66/17 pair, which is a local 3:2 phase swap with zero net effect. Some of these sit at chapter (cell) boundaries.
- **`timecodes=` ignores `rff`.** With `rff=True` the file still lists the 4,317 coded-frame times, for a 5,396-frame clip. It is not a timestamp source for `rff=True` clips.
- **D7 verdict:** pass. BestSource-direct is frame-accurate on this soft-telecined DVD in both modes, and `rff=False` + 23.976 CFR keeps sync across a 136-minute title. `vapoursynth-d2vsource` is not needed.

## 3. VobSub tracks and colours

- **Tracks present.**
  - `soft-a` and `soft-b`: two English VobSub tracks, although lsdvd reports one subpicture stream. They are the same subpicture exposed twice (identical palette and event times), probably the widescreen and letterbox variants.
  - `hard-a`: English and Spanish, with no events in the clip window.
  - `hard-b` and `dtel`: none (no subpicture stream in either title).
  - `mixed`: one English track, not flagged default by the demuxer, with 12 events in the first 90 s. Its palette is fully coloured (`fd0000, fefe00, 000000, fdfdfd, d50ec9, …`), yet it renders as white text with a dark outline, identical to the source render.
  - `prog` and `intl`: none.
- **Palette.** The palette `000000, 818181 ×6, fefefe, 818181, b9b9b9, 818181 ×6` is identical in the source clip, in mkvmerge's output, and in mkvextract's `.idx`. On screen the text is white with a grey outline at the bottom of the picture: correct, with no neon colours.
- **Size.** The CodecPrivate has no `size:` line (`mkvmerge -J` → `codec_private_data` decodes to the `palette:` line only). Rendered by ffmpeg over the 1920×1080 output, a line of dialogue sits at x ≈ 85–275 and y ≈ 180–210 of a 960-wide preview, instead of centred at the bottom. Re-muxing from an `.idx` with `size: 720x480` makes the same render correct. M0 applies that fix to every output (`D:\ISOs\_m0\work\fixsubs.sh`):
  - extract each track with `mkvextract tracks <id>:<n>.idx`;
  - insert `size: 720x480` before `palette:`;
  - `mkvmerge -o out.mkv --no-subtitles <muxed> --language 0:<lang> --default-track-flag 0:<d> --forced-display-flag 0:<f> <n>.idx …`.

  Tracks with no events in the window are kept as they were. The `.idx` header must stay first (`# VobSub index file, v7`): inserting `size:` as line 1 makes mkvmerge refuse the file ("type of file could not be recognized").
- **Event timing** is unchanged by the fix (first packet pts 23.212, 27.383 and 29.385 s before and after).

## 4. Residual combing: VFM vs the survey's ffmpeg measure

`D:\ISOs\_m0\work\analyze_vfm.py` is the D4 = C pass 2: `bs.VideoSource(rff=True)` → `SetFieldBased` → `vivtc.VFM(order, field=2)` → `VDecimate(dryrun=True)`, writing the per-frame props. Residual segments use the plan's rule: 1-s buckets ≥ 20% `_Combed`, gaps ≤ 1 s merged, ±0.5 s padding.

| clip | frames | VFM `_Combed` | residual % | segments (clip s) | VDecimate drops |
|---|---|---|---|---|---|
| `hard-a` | 6,295 | 0 | 0.00 | none | 1,259 (exactly 1 in 5) |
| `hard-b` | 5,396 | 7 | 0.13 | none | 1,080 |
| `mixed` | 6,117 | 1,573 | 25.7 | 130.5–135.5, 142.5–191.5, 193.5–195.5, 200.5–202.5 (28.4% of frames inside) | 1,224 |

**`mixed`, per 20-s window:**

| clip window | VFM `_Combed` | survey resid (ffmpeg) |
|---|---|---|
| 0–20 s | 0.8% | 1.9% |
| 20–40 s | 0.2% | 1.2% |
| 40–60 s | 0.0% | 2.9% |
| 60–80 s | 0.3% | 8.8% |
| 80–100 s | 0.0% | 4.0% |
| 100–120 s | 0.0% | 7.1% |
| 120–140 s | 16.2% | 7.9% |
| 140–160 s | 85.5% | 87.1% |
| 160–180 s | 100.0% | 100.0% |
| 180–200 s | 58.2% | 65.2% |
| 200–204 s | 5.7% | 0.0% |

- **Both detectors agree on pure 60i** (the 140–200 s windows).
- **On the broken-cadence film body they do not.** The survey's idet-after-`fieldmatch` reports 1.3–8.8% where VFM reports 0–0.8%.
- **On `hard-a`'s credit crawl, VFM reports 0** against the survey's 37–45%. A source frame of the crawl shows no visible combing at 100% (slow vertical scroll, thin text), so the survey's figure is likely idet over-reporting on text edges. VFM simply field-matches the crawl.
- **Consequence:** the survey's `resid%` values and its `survey_class` labels are not interchangeable with stage-4 numbers. Thresholds must be validated on VFM output, which D4 = C already intends.

## 5. Audio and video sync

`D:\ISOs\_m0\work\measure.py` measures each output against its source clip:
- **video offset:** sampled source frames with motion are matched to the best output frame within ±0.5 s on 64×36 luma; the result is the median of (output pts − source pts).
- **audio lag:** cross-correlation of the default track (mono, 8 kHz) over 10 s at the start and 10 s ending 2 s before the end, at the same absolute container times in both files.

`clipsync.py` checks the cut itself: a seeked clip against the un-seeked full-title copy.

| clip | src → out frames | expected | out rate (mean interval) | duration src / out (s) | video offset median (IQR) | audio lag start / end |
|---|---|---|---|---|---|---|
| `soft-a` | 4,317 → 4,317 | 4,317 (= coded) | 23.976 (41.708 ms) | 180.236 / 180.161 | +8 ms (+0…+8), n=169 | 0.0 / 0.0 ms |
| `soft-b` | 4,317 → 4,317 | 4,317 (= coded) | 23.976 (41.708 ms) | 180.130 / 180.055 | -8 ms (-8…+0), n=183 | 0.0 / 0.0 ms |
| `hard-a` | 6,295 → 5,036 | 5,036 (× 4/5) | 23.976 (41.708 ms) | 210.219 / 210.219 | -9 ms (-17…-8), n=32 | 0.0 / 0.0 ms |
| `hard-b` | 5,396 → 4,317 | 4,316.8 (× 4/5) | 23.976 (41.708 ms) | 180.257 / 180.199 | +8 ms (+0…+16), n=135 | 0.0 / 0.0 ms |
| `dtel` | 5,396 → 4,317 | 4,316.8 (× 4/5) | 23.976 (41.708 ms) | 180.245 / 180.187 | -25 ms (-29…-16), n=183 | 0.0 / 0.0 ms |
| `prog` | 5,398 → 5,398 | 5,398 | 29.97 (33.367 ms) | 180.180 / 180.113 | +0 ms (-1…+0), n=43 | 0.0 / 0.0 ms |
| `intl` | 3,704 → 7,408 | 7,408 (× 2) | 59.94 (16.683 ms) | 123.590 / 123.590 | +0 ms (-0…+4), n=4 | 0.0 / 0.0 ms |
| `mixed` | 6,117 → 4,894 | 4,893.6 (× 4/5) | 23.976 (41.708 ms) | 204.104 / 204.128 | +4 ms (-8…+17), n=164 | 0.0 / 0.0 ms |

- **What the offsets mean.** A ±8-ms median on 23.976 outputs is the source's 33/50-ms 3:2 pts pattern against a CFR output, not a sync error. `dtel`'s −25 ms is the mean position of four kept frames out of five 30p frames. `intl` has only n = 4 unambiguous matches, because its content is mostly near-static; all 4 are within 4 ms.
- **Before the `--sync` fix**, `soft-a`'s video offset was **−106 ms**: the first half of the samples −98 ms and the second half −106 ms, so a constant offset, not drift. Its duration delta was 108 ms.
- **The open-GOP case.** `prog`'s source clip begins with two decodable B-frames (pts 0.000 and 0.034) ahead of the I-frame at 0.067. ffprobe's stream `start_time` is 0.067, but BestSource's frame 0 is the B-frame at 0.000. Syncing to `start_time` put the video **67 ms (2 frames) late**. The sync value must be the earliest decoded frame pts, not `start_time`.
- **The duration guard does not catch these errors.** Design → Stage 7's guard ("output duration vs `source.duration_s` within 100 ms") passes a 67-ms constant offset, and catches the 106-ms one only by 8 ms.
- **Seeking in the `dvdvideo` demuxer is imprecise but keeps sync.** ffmpeg warns "Seeking is inherently unreliable and will result in imprecise timecodes". The seeked windows started 0.293 s early (`soft-a`) and 7.834 s late (`soft-b`) against the requested times. But video and audio moved together: `clipsync.py`'s A/V error was 0.0 ms at both the start and the end of both clips against the full-title copy. Stage 2 never seeks, so only clip-cutting tools (`bench`) are affected.
- **The authored A/V relationship is preserved.** In the full-title copy, the audio starts 27 ms after the video (stream `start_time` 0.027 vs 0.000). M0's outputs keep whatever the source had; nothing is re-timed.
- **Drift across a whole title** is covered by §2: the 23.976 grid holds within 0.4 ms at every 10-min mark of the 136-min title. Design → Stage 7's suspected cause ("soft-telecine/VFR titles where the video's frame count changes relative to the audio") does not occur with `rff=False` + 24000/1001 on this disc. The measured sync error came from the start offset.

## 6. Chapters, demux and title metadata

- **Chapters.**
  - The full-title copy (`-preindex 1 -map_chapters 0`) has 38 chapters, matching lsdvd's 38.
  - Chapter 2 starts at 206.339 s. lsdvd's chapter 1 length is 3:26.132 = 206.132 s, and 206.132 × 1.001 = 206.338 s, so the two agree after the 1001/1000 correction.
  - Each clip carries the chapters that overlap its window, rebased to the clip; for example, `soft-a` has its chapter 2 at 26.339 s = 206.339 − 180.
  - Chapters **survive the mux** (`mkvmerge -J` shows them on every output) and the VobSub re-mux.
- **lsdvd vs real time.** lsdvd's length is 8173.300 s, while the demuxed stream lasts 8181.39 s and its 196,158 frames × 1001/24000 = 8181.42 s. The ratio is 1.00099, i.e. lsdvd (and ffprobe's title duration, the survey's 8173.30) counts NTSC time at 30 rather than 30000/1001.
- **LPCM.** `pcm_dvd` (16-bit, 48 kHz, stereo on both titles) cannot be stream-copied into Matroska by ffmpeg 8.0.1. The error is `[matroska] No wav codec tag found for codec pcm_dvd`, then `Could not write header (incorrect codec parameters ?)`, exit 234. M0 used `-c copy -c:a pcm_s16le`, which repacks the same samples without loss. The decoded PCM md5 of the source clip and of the muxed output are equal (`9c660030…`). 20- and 24-bit LPCM would need `pcm_s24le`; not seen here.
- **Default flags.** ffmpeg sets the default flag on the first audio track for some titles and on none for others (`hard-a`: none). M0's mux sets exactly one default audio track, the first, explicitly.

## 7. Encode

- **x265 thread pool.**
  - In this image under Docker Desktop, `x265 4.1` with no `--pools` logs `No thread pool allocated, --wpp disabled`, `… --lookahead-slices disabled` and `frame threads / pool features : 3 / none`. `/sys/devices/system/node/` does not exist in the container, so x265 finds no NUMA node to size a pool for.
  - Throughput was 1.12 fps at preset slow, 1080p 10-bit. `--pools 7` gives `Thread pool created using 7 threads … wpp(17 rows)` and 2.04 fps at preset slow.
- **Preset.** **All M0 outputs use `--preset fast`, not the recipe's `slow`**, because preset slow at 2 fps would have taken about 5 h for these clips. Everything else is the recipe's: `--crf 18 --profile main10 --output-depth 10 --colorprim smpte170m --transfer smpte170m --colormatrix smpte170m --range limited --chromaloc 0 --sar 1:1 --fps <rate> --pools 7`. The VapourSynth side ran at `core.num_threads` 6–7 and `max_cache_size` 4096. The container had `--cpus 7`.

| clip | frames | wall (s) | fps | kb/s | avg QP |
|---|---|---|---|---|---|
| `soft-a` | 4,317 | 343 | 12.60 | 4067 | 21.84 |
| `soft-b` | 4,317 | 422 | 10.23 | 4975 | 21.96 |
| `hard-a` | 5,036 | 212 | 23.74 | 1689 | 23.07 |
| `hard-b` | 4,317 | 398 | 10.85 | 5349 | 21.60 |
| `dtel` | 4,317 | 428 | 10.09 | 7813 | 21.87 |
| `prog` | 5,398 | 415 | 13.02 | 8291 | 23.43 |
| `intl` | 7,408 | 1096 | 6.76 | 6173 | 25.23 |
| `mixed` | 4,894 | 709 | 6.90 | 3764 | 21.56 |

- **mkvmerge and raw HEVC.** `mkvmerge -o video.mkv --default-duration 0:<rate>p video.hevc` was used. The resulting default durations are 41708333 ns (23.976), 33366666 ns (29.97) and 16683333 ns (59.94).
- **Container check (ffprobe, every output).** Every output is `yuv420p10le`, SAR 1:1, with DAR 16:9 or 4:3 and `color_range=tv`, `colorspace/primaries/transfer=smpte170m`, `chroma_location=left`. ffprobe shows `r_frame_rate` 24000/1001 and 30000/1001, and 19001/317 for the 59.94 output, which is its guess from 1-ms Matroska timestamps; the stored default duration is 16683333 ns.
- **Colour tags.** The output `.vpy` tags `_Matrix = 6, _Transfer = 6, _Primaries = 6, _ChromaLocation = 0, _Range = 0`. In VapourSynth R82 the range prop is **`_Range`, with 0 = limited** (`vs.RANGE_LIMITED == 0`). The research note's `_ColorRange=1` is the older spelling and value.

## 8. The scripts as run

There is one standalone `.vpy` per class, at `D:\ISOs\_m0\vpy\`. The arguments come from `vspipe -a`: `src`, `threads`, `par` (8:9 or 32:27, from ffprobe's `sample_aspect_ratio`), `fo` (tff/bff, from the survey's majority field order), and `segs` (`mixed` only: the `analyze_vfm.py` JSON). Every name used is in `docs/reference/tool-dumps/` or in the image's `help()`/`.signature`:
- `core.resize.Spline36/Point` and `std.AssumeFPS`, `std.SetFrameProps`, `std.FrameEval`: `.signature`, read in the image on 2026-11-04;
- `QTempGaussMC`, `NNEDI3`, `VFM`, `VDecimate` and `bs.VideoSource`: the dumps.

### 8.1 Command lines

Per clip, inside `dvdup:dev`:

```
# cut (decrypted VIDEO_TS parent; ACODEC=pcm_s16le only for LPCM titles)
ffmpeg -hide_banner -nostdin -y -v warning -f dvdvideo -title N -preindex 1 [-ss START] -i DIR [-t DUR] \
  -map 0 -c copy [-c:a pcm_s16le] -map_chapters 0 src.mkv

# encode
vspipe -c y4m -a src=src.mkv -a threads=6 -a par=32:27 [-a fo=tff|bff] [-a segs=x.vfm.json] CLASS.vpy - \
| x265 --y4m --input - --output video.hevc --crf 18 --preset fast --profile main10 --output-depth 10 \
    --colorprim smpte170m --transfer smpte170m --colormatrix smpte170m --range limited --chromaloc 0 \
    --sar 1:1 --fps 24000/1001|30000/1001|60000/1001 --pools 7
mkvmerge -q -o video.mkv --default-duration 0:<fps>p video.hevc

# mux (Design -> Stage 7 plus the two M0 fixes: --sync to the source's first decoded video pts, one default audio)
mkvmerge -o out.partial.mkv --no-global-tags --sync 0:<ms> video.mkv --no-video \
  --default-track-flag <a1>:1 [--default-track-flag <aN>:0 ...] src.mkv && mv out.partial.mkv out.mkv
# VobSub size fix (§3)
mkvextract out.mkv tracks <id>:<n>.idx ...   # insert "size: 720x480" before "palette:"
mkvmerge -o fixed.mkv [--no-subtitles | --subtitle-tracks <empty ids>] out.mkv \
  --language 0:<lang> --default-track-flag 0:<d> --forced-display-flag 0:<f> <n>.idx ...
```

### 8.2 QTempGaussMC arguments, and why

```python
QTempGaussMC()
    .basic(bobber=NNEDI3(nsize=1, gpu=False), noise_restore=0)
    .source_match(mode=QTempGaussMC.SourceMatchMode.TWICE_REFINED, bobber=NNEDI3(nsize=1, gpu=False))
    .lossless(mode=QTempGaussMC.LosslessMode.PRESHARPEN)
    .final(noise_restore=0)
    [.motion_blur(fps_divisor=2)]          # ivtc / hybrid only
    .deinterlace(src)  |  .bob(src)
```

- **`source_match(mode=TWICE_REFINED)` and `lossless(mode=PRESHARPEN)`** are havsfunc's `SourceMatch=3` and `Lossless=2`, the plan's v1 defaults (Design → Recipe). The kwarg is `mode`, per `qtgmc.txt`.
- **`bobber=NNEDI3(nsize=1, gpu=False)` on both stages** is QTGMC's own default bobber with the GPU switch pinned (user decision A, 2026-11-03). A bare `NNEDI3(gpu=False)` would change `nsize` to 0.
- **`noise_restore=0` on `basic` and `final`** keeps the only random code path off (research Q5). It is also the default, stated explicitly.
- **Everything else is at the 2.2.6 defaults** (no presets exist): `basic.tr = 2` and `final.tr = 1`, and `sharpen.strength = None`, which means 0 with `TWICE_REFINED`.
- **`.motion_blur(fps_divisor=2).deinterlace(src)`** gives the same frame count as `src`, for the `FrameEval` substitution before `VDecimate`. `.bob(src)` doubles it. The scripts assert both.
- **QTempGaussMC is always fed `src`,** which is tagged by `SetFieldBased`; never `matched`, which VFM retags to 0.

### 8.3 `soft_telecine.vpy`

```python
# M0 hand-written script, class soft_telecine (plan action ignore_rff), plan dvd-pipeline_3f9c2e71.
# Source with rff=False (D7): the coded 23.976 progressive frames, no field work.
import vapoursynth as vs

core = vs.core
core.num_threads = int(threads)  # noqa: F821 - vspipe -a
core.max_cache_size = 4096

parn, pard = (int(x) for x in par.split(":"))  # noqa: F821
src = core.bs.VideoSource(src, rff=False)  # noqa: F821
# BestSource reports the rff=False clip at the stream rate; the output rate comes from the recipe.
out = core.std.AssumeFPS(src, fpsnum=24000, fpsden=1001)
out = core.std.SetFieldBased(out, 0)

# crop: none (plan.crop default) -> 16-bit -> spline36 to the PAR-derived 1080p target -> 10-bit.
tw = round(1080 * (out.width * parn / pard) / out.height / 2) * 2
out = core.resize.Point(out, format=vs.YUV420P16)
out = core.resize.Spline36(out, tw, 1080, chromaloc_in_s="left", chromaloc_s="left")
out = core.resize.Point(out, format=vs.YUV420P10, dither_type="error_diffusion")
# D8: keep BT.601 and tag it (no matrix conversion).
out = core.std.SetFrameProps(out, _Matrix=6, _Transfer=6, _Primaries=6, _ChromaLocation=0, _Range=0)
out.set_output()
```

### 8.4 `hard_telecine.vpy`

```python
# M0 hand-written script, class hard_telecine (plan action ivtc), plan dvd-pipeline_3f9c2e71.
# Design -> Stage 5 ivtc graph: VFM; single-rate QTempGaussMC substituted on _Combed frames
# BEFORE decimation; VDecimate decides on the clean VFM metrics and emits the fixed frames.
import functools

import vapoursynth as vs
from vsaa import NNEDI3
from vsdeinterlace import QTempGaussMC

core = vs.core
core.num_threads = int(threads)  # noqa: F821
core.max_cache_size = 4096

parn, pard = (int(x) for x in par.split(":"))  # noqa: F821
tff = fo == "tff"  # noqa: F821  (cadence.field_order)
src = core.bs.VideoSource(src, rff=True)  # noqa: F821  (plan.rff = true)
src = core.std.SetFieldBased(src, 2 if tff else 1)

matched = core.vivtc.VFM(src, order=1 if tff else 0, field=2)
deint = (
    QTempGaussMC()
    .basic(bobber=NNEDI3(nsize=1, gpu=False), noise_restore=0)
    .source_match(mode=QTempGaussMC.SourceMatchMode.TWICE_REFINED, bobber=NNEDI3(nsize=1, gpu=False))
    .lossless(mode=QTempGaussMC.LosslessMode.PRESHARPEN)
    .final(noise_restore=0)
    .motion_blur(fps_divisor=2)
    .deinterlace(src)
)
assert deint.num_frames == matched.num_frames and deint.format == matched.format, (
    deint.num_frames, matched.num_frames, deint.format, matched.format)


def pick(n: int, f: vs.VideoFrame, clip: vs.VideoNode, deinterlaced: vs.VideoNode) -> vs.VideoNode:
    return deinterlaced if f.props["_Combed"] > 0 else clip


fixed = core.std.FrameEval(matched, functools.partial(pick, clip=matched, deinterlaced=deint), prop_src=matched)
out = core.vivtc.VDecimate(matched, clip2=fixed)
out = core.std.SetFieldBased(out, 0)

tw = round(1080 * (out.width * parn / pard) / out.height / 2) * 2
out = core.resize.Point(out, format=vs.YUV420P16)
out = core.resize.Spline36(out, tw, 1080, chromaloc_in_s="left", chromaloc_s="left")
out = core.resize.Point(out, format=vs.YUV420P10, dither_type="error_diffusion")
out = core.std.SetFrameProps(out, _Matrix=6, _Transfer=6, _Primaries=6, _ChromaLocation=0, _Range=0)
out.set_output()
```

### 8.5 `deinterlaced_telecine.vpy`

```python
# M0 hand-written script, class deinterlaced_telecine (plan action decimate), plan dvd-pipeline_3f9c2e71.
# Progressive 29.97 frames with one duplicate in five: VDecimate alone, no field matching.
from fractions import Fraction

import vapoursynth as vs

core = vs.core
core.num_threads = int(threads)  # noqa: F821
core.max_cache_size = 4096

parn, pard = (int(x) for x in par.split(":"))  # noqa: F821
src = core.bs.VideoSource(src, rff=True)  # noqa: F821
src = core.std.SetFieldBased(src, 0)  # no field work; frames are progressive pictures
out = core.vivtc.VDecimate(src)  # cycle=5 default -> 24000/1001
assert out.fps == Fraction(24000, 1001), out.fps

tw = round(1080 * (out.width * parn / pard) / out.height / 2) * 2
out = core.resize.Point(out, format=vs.YUV420P16)
out = core.resize.Spline36(out, tw, 1080, chromaloc_in_s="left", chromaloc_s="left")
out = core.resize.Point(out, format=vs.YUV420P10, dither_type="error_diffusion")
out = core.std.SetFrameProps(out, _Matrix=6, _Transfer=6, _Primaries=6, _ChromaLocation=0, _Range=0)
out.set_output()
```

### 8.6 `progressive.vpy`

```python
# M0 hand-written script, class progressive (plan action none), plan dvd-pipeline_3f9c2e71.
# Passthrough at the stream rate (29.97p for this clip). rff=True per plan.rff (non-soft classes).
import vapoursynth as vs

core = vs.core
core.num_threads = int(threads)  # noqa: F821
core.max_cache_size = 4096

parn, pard = (int(x) for x in par.split(":"))  # noqa: F821
src = core.bs.VideoSource(src, rff=True)  # noqa: F821
# The MPEG-2 frames are coded interlaced (TFF); the content is progressive. Tag it progressive
# before resize, or zimg resizes the two fields separately.
out = core.std.SetFieldBased(src, 0)

tw = round(1080 * (out.width * parn / pard) / out.height / 2) * 2
out = core.resize.Point(out, format=vs.YUV420P16)
out = core.resize.Spline36(out, tw, 1080, chromaloc_in_s="left", chromaloc_s="left")
out = core.resize.Point(out, format=vs.YUV420P10, dither_type="error_diffusion")
out = core.std.SetFrameProps(out, _Matrix=6, _Transfer=6, _Primaries=6, _ChromaLocation=0, _Range=0)
out.set_output()
```

### 8.7 `interlaced.vpy`

```python
# M0 hand-written script, class interlaced (plan action bob), plan dvd-pipeline_3f9c2e71.
# QTempGaussMC double rate (.bob) -> 59.94p.
import vapoursynth as vs
from vsaa import NNEDI3
from vsdeinterlace import QTempGaussMC

core = vs.core
core.num_threads = int(threads)  # noqa: F821
core.max_cache_size = 4096

parn, pard = (int(x) for x in par.split(":"))  # noqa: F821
tff = fo == "tff"  # noqa: F821
src = core.bs.VideoSource(src, rff=True)  # noqa: F821
src = core.std.SetFieldBased(src, 2 if tff else 1)

out = (
    QTempGaussMC()
    .basic(bobber=NNEDI3(nsize=1, gpu=False), noise_restore=0)
    .source_match(mode=QTempGaussMC.SourceMatchMode.TWICE_REFINED, bobber=NNEDI3(nsize=1, gpu=False))
    .lossless(mode=QTempGaussMC.LosslessMode.PRESHARPEN)
    .final(noise_restore=0)
    .bob(src)
)
assert out.num_frames == 2 * src.num_frames, (out.num_frames, src.num_frames)
out = core.std.SetFieldBased(out, 0)

tw = round(1080 * (out.width * parn / pard) / out.height / 2) * 2
out = core.resize.Point(out, format=vs.YUV420P16)
out = core.resize.Spline36(out, tw, 1080, chromaloc_in_s="left", chromaloc_s="left")
out = core.resize.Point(out, format=vs.YUV420P10, dither_type="error_diffusion")
out = core.std.SetFrameProps(out, _Matrix=6, _Transfer=6, _Primaries=6, _ChromaLocation=0, _Range=0)
out.set_output()
```

### 8.8 `mixed.vpy`: what was done with the mixed class, and why

The plan's classifier would send this title to `manual`, not `hybrid`. Over the whole episode the video-sourced share is above 5% (the survey's `resid_s` 135 of 2,661 s, about 5.1%), and the segments are scattered mid-episode. On a `manual` recipe a human may choose `bob` or `hybrid` (D6 = A). M0 chose **`hybrid`**, because the body is film and `bob` would put 59.94 frames over 24-frame content.

The hybrid graph is the `ivtc` graph. Its `pick` also returns the single-rate QTempGaussMC frame for every frame inside a residual segment. The segments come from `analyze_vfm.py` on the clip itself, using the plan's bucket rule. After that comes `VDecimate(matched, clip2=fixed)`: one rate, 23.976. Inside the segments one frame in five is dropped, so **the 60i credit tail plays at 23.976 with 60i motion sampled down: expect judder there**, the cost the plan accepts for credits.

```python
# M0 hand-written script, class mixed (plan action hybrid, D6 = A), plan dvd-pipeline_3f9c2e71.
# The ivtc graph whose pick ALSO returns the single-rate QTempGaussMC frame for every frame inside
# a residual segment (seconds, from the VFM analysis pass: 1-s buckets >= 20% _Combed, gaps <= 1 s
# merged, padded 0.5 s). One output rate, 23.976: inserts lose one frame in five.
import functools
import json

import vapoursynth as vs
from vsaa import NNEDI3
from vsdeinterlace import QTempGaussMC

core = vs.core
core.num_threads = int(threads)  # noqa: F821
core.max_cache_size = 4096

parn, pard = (int(x) for x in par.split(":"))  # noqa: F821
tff = fo == "tff"  # noqa: F821
with open(segs, encoding="utf-8") as fh:  # noqa: F821
    segments = [(float(a), float(b)) for a, b in json.load(fh)["residual_segments"]]

src = core.bs.VideoSource(src, rff=True)  # noqa: F821
src = core.std.SetFieldBased(src, 2 if tff else 1)
fpsn, fpsd = src.fps.numerator, src.fps.denominator
inside = frozenset(
    n for n in range(src.num_frames)
    if any(a <= n * fpsd / fpsn < b for a, b in segments)
)

matched = core.vivtc.VFM(src, order=1 if tff else 0, field=2)
deint = (
    QTempGaussMC()
    .basic(bobber=NNEDI3(nsize=1, gpu=False), noise_restore=0)
    .source_match(mode=QTempGaussMC.SourceMatchMode.TWICE_REFINED, bobber=NNEDI3(nsize=1, gpu=False))
    .lossless(mode=QTempGaussMC.LosslessMode.PRESHARPEN)
    .final(noise_restore=0)
    .motion_blur(fps_divisor=2)
    .deinterlace(src)
)
assert deint.num_frames == matched.num_frames and deint.format == matched.format, (
    deint.num_frames, matched.num_frames, deint.format, matched.format)


def pick(n: int, f: vs.VideoFrame, clip: vs.VideoNode, deinterlaced: vs.VideoNode) -> vs.VideoNode:
    return deinterlaced if (n in inside or f.props["_Combed"] > 0) else clip


fixed = core.std.FrameEval(matched, functools.partial(pick, clip=matched, deinterlaced=deint), prop_src=matched)
out = core.vivtc.VDecimate(matched, clip2=fixed)
out = core.std.SetFieldBased(out, 0)

tw = round(1080 * (out.width * parn / pard) / out.height / 2) * 2
out = core.resize.Point(out, format=vs.YUV420P16)
out = core.resize.Spline36(out, tw, 1080, chromaloc_in_s="left", chromaloc_s="left")
out = core.resize.Point(out, format=vs.YUV420P10, dither_type="error_diffusion")
out = core.std.SetFrameProps(out, _Matrix=6, _Transfer=6, _Primaries=6, _ChromaLocation=0, _Range=0)
out.set_output()
```

## 9. Viewing checklist (per clip)

Times are clip-relative (mm:ss). Every clip is 1080 lines with square pixels: 16:9 sources at 1920×1080, 4:3 sources at 1440×1080 (the TV should pillarbox them, not stretch them).

Everywhere, check:
- (a) lip sync on any on-screen speech;
- (b) no combing (comb-tooth edges on moving objects);
- (c) correct shape: circles round, faces not stretched;
- (d) for subtitles, size and position at the bottom centre, and white text with a grey outline.

**`soft-a`** (16:9 letterboxed film, 23.976)
- 00:00–03:00: smooth 24p film motion, with no periodic stutter.
- 00:03 and 00:26: the 3:2 phase changes in the source (the second one at the chapter mark, 00:26.3). Check there is no visible hitch.
- 00:23–00:44: subtitles in the default English track (the dialogue is sparse after 00:44; events again at 01:47, 02:23 and 02:26). Do the same check on the unfixed copy of `soft-a` (the output whose name ends `__vobsub-nosize`). If the TV's player draws that file's subtitles small or in the upper left, the `size:` fix is needed.
- Chapters: two, the second at 00:26.

**`soft-b`** (16:9 film near the end of the feature, 23.976)
- Lip sync throughout. This is the drift check: compare it with `soft-a`, and both should be equally in sync.
- A close-up face around 00:30, for resize sharpness and ringing.
- Subtitles at about 00:25.
- Chapter mark at 00:42.

**`hard-a`** (16:9 film, TFF field-shifted 3:2, 23.976)
- 00:00 to about 00:45: film. Pans should be smooth 24p, with no combing and no 1-in-5 stutter. About 00:50: black.
- About 01:00 to about 02:35: static title cards on a textured background. Check for shimmer or aliasing on the serif text.
- About 02:45 to the end: **the 60i credit crawl, field-matched and decimated to 24p** (VFM found no combed frames, so QTempGaussMC never ran). Expect an uneven scroll (judder). Look for any comb teeth on the text edges; there should be none.
- Audio: one English AC-3 track, now the default.
- No subtitle events in this window.

**`hard-b`** (16:9 TV, BFF clean 3:2, 23.976)
- Whole clip: smooth 24p, with no combing on fast motion or edges. VFM flagged 7 of 5,396 frames as combed, and those went through QTempGaussMC. Fine shirt stripes around 02:10 are a good place to look for resize aliasing or moiré.
- Subtitles: none on this title.

**`dtel`** (16:9 TV, progressive with one duplicate in five, 23.976)
- Whole clip: the original's 1-in-5 hitch should be gone on pans.
- VDecimate dropped a frame whose difference was < 0.3 × that of its cycle-mates in 78.6% of the 5-frame cycles. In the other cycles the dropped frame was not an obvious duplicate, so look for an occasional **skipped motion step** on steady pans.
- The video offset against the source is −25 ms (IQR −29…−16). That is where 24p frames picked out of a 30p sequence fall in time; it is not a sync error (every audio lag is 0.0 ms).

**`prog`** (4:3 native video, 29.97 passthrough)
- 1440×1080, pillarboxed. Hand-held video motion at 30p; it should look exactly like the source, only larger.
- No combing (the source has comb% 0.09).
- Audio: LPCM, repacked to `pcm_s16le`.

**`intl`** (4:3 60i video, QTempGaussMC bob, 59.94)
- Motion should be fluid 60p. Check for no combing, and for **shimmer or line-twitter** on fine horizontal detail (door frames, text, hair) in near-static shots.
- About 00:30: a person walking down a corridor. The source frame is heavily combed there; the output frame is clean.
- Chapter mark at 02:03.

**`mixed`** (4:3 TV, the hybrid action, 23.976)
- 00:00 to about 02:10: film body, smooth, with no combing.
- About 02:10–02:15, 02:22–03:11, 03:13–03:15 and 03:20–03:22: residual segments, every frame QTempGaussMC'd. The 60i credit tail (about 02:22–03:11) will judder (60 → 24, one field-frame in five dropped). Check that it is free of combing and that the boundaries at 02:22 and 03:11 do not flash or jump.
- About 03:12 to the end: film again.
- Subtitles: one English track, **not default**, so enable it by hand. It is placed left of centre, as authored. Check the size and the white-on-dark colours.

## 10. `docs/design.md` claims this run invalidates

1. §5 Stage 4, Outcome taxonomy: *"**No interlacing, but 2 duplicate frames in every 5** | **`deinterlaced_telecine`**"*. The measured pattern is **one** duplicate in every 5 (30 → 24 removes 6 frames a second). The survey found dup_score 0.89, and on `dtel` M0 found VDecimate (`cycle=5`) dropping 1,080 of 5,396 frames, a clear duplicate in 78.6% of cycles.
2. §5 Stage 7: *"VobSub bitmaps are authored for 720×480 and carry their own display size. They scale fine at playback; you generally don't need to re-render them."* After `ffmpeg -f dvdvideo … -c copy` to MKV, the track carries **no** size (`size:` missing from the CodecPrivate). On a 1080p video it renders unscaled unless a `size: 720x480` is added (§3). (Re-rendering is still not needed.)
3. §5 Stage 2: *"This one command replaces DVD Decrypter + DVDVob2Mpg + the MKVToolNix chapter hack … a full-service demuxer: chapters, subtitles with their palettes, and language metadata"*, together with *"Gotcha: stream copy only. Never transcode at this stage."* The command **fails** on LPCM titles (`pcm_dvd` has no Matroska mapping in ffmpeg 8.0.1). A lossless `pcm_s16le`/`pcm_s24le` repack is required (§6). Palettes, chapters and languages do come through.
4. §5 Stage 2: *"Gotcha: `trim`. … If output duration disagrees with `lsdvd`, retry with `-trim 0`."* On NTSC the two **always** disagree by 0.1% (lsdvd counts 30 fps time): 8.1 s on a 136-min title. The comparison needs lsdvd × 1001/1000, or a tolerance that scales.
5. §5 Stage 7: *"Gotcha: audio sync. … The likely cause is soft-telecine/VFR titles where the video's frame count changes relative to the audio. Guard against it: assert that `output_duration` and `source.duration_s` agree within 100ms."*
   - On this soft-telecined title, `rff=False` + 23.976 holds sync to < 1 ms per 10 min over 136 min (§2).
   - The A/V error M0 did hit was a **constant start offset**: the encoded video starts at 0 while the source's first frame does not (106 ms and 67 ms here).
   - The 100-ms duration guard does not detect a 67-ms offset. The check that does is QC's audio/video alignment, or the `--sync` fix at mux.
6. §5 Stage 4, Tool note: *"Expect their residual counts to differ by a little."* (ffmpeg `fieldmatch` vs `vivtc`). They differ by **a lot** on real content (§4): 0% vs 37–45% on a credit crawl, and 0–0.8% vs 1.3–8.8% on a broken-cadence film body. They agree only on pure 60i.
7. §5 Stage 6, Gotcha: threading: *"`core.num_threads` plus x265 `--pools` needs tuning per machine. Expose both"*. True, but understated. In the container, **no `--pools` means no pool at all** (1.1 fps), so `pools` cannot default to unset (§7).

Claims checked and **not** invalidated:
- §5 Stage 3, *"Try BestSource-direct first; only fall back to D2V if frame accuracy actually fails"*: it does not fail (§2).
- §5 Stage 2, *"VobSub palettes live in the DVD's IFO … Verify visually"*: the palette survives (§3).
- §5 Stage 5, *"Gotcha: anamorphic … Target 1440×1080 for 4:3 and 1920×1080 for 16:9"*: done this way from the SAR (8:9 and 32:27), and the shapes look correct in the extracted frames.
- §5 Stage 5, *"Crop (post-deinterlace)"* and *"don't touch chroma until after step 2"*: followed. One more requirement surfaced: **`SetFieldBased(0)` before any resize.** A progressive-content clip coded as interlaced MPEG-2 carries `_FieldBased = 2`, and zimg would then resize it field by field.

## 11. Not verified, or open

- The **TV viewing** itself (§9), which is the user's.
- **Preset slow** encode quality, since all outputs are preset fast (§7).
- **Tier-2 determinism** on real content: not re-run here (no hashes were taken).
- **20- or 24-bit LPCM**: none was seen.
- **Forced subtitle flags**: none of these titles has a forced track.
- **The `size:` problem across players.** It is demonstrated with ffmpeg's renderer. Whether a given TV player shows it is what the `__vobsub-nosize` copy is for.
- **The VDecimate drops that were not obvious duplicates** (21% of `dtel` cycles) were not inspected frame by frame.
- **Clip windows drifted from the requested start times** because `dvdvideo` seeking is imprecise (§5). The private map records the actual windows.

## 12. Viewing notes (user, 2026-11-05) and follow-up measurements

The user watched every clip on a computer monitor, with player deinterlacing off. The follow-up measurements are frame-to-frame luma differences (`tblend=all_mode=difference,signalstats` YAVG) on the source clips and the outputs.

| Clip | User's note | Follow-up |
|---|---|---|
| `soft-a` | fine | none |
| `soft-a` without the size fix | subtitles small, shifted up and to the left | confirms §3: the `size:` fix is needed |
| `soft-b` | fine | no drift visible, which agrees with §5 |
| `hard-a` | the credit crawl judders | expected: 60i motion reduced to 23.976 (see below) |
| `hard-b` | shirt stripes look normal | none |
| `dtel` | slow motion around 00:36–00:46 looks choppy; nothing to compare against | the source repeats one frame in five through the slow-motion shot. The output has no remaining repeats and no skipped steps: per-frame differences are even, about 5.5 (10-bit), with a mild 1.3× step every 12 frames. The choppiness is in the shot itself; compare with `src/dtel.mkv` at the same time. |
| `prog` | choppy when the camera moves, as if frames are missing (01:28–01:32) | **the source is 14.985 fps content doubled to 29.97.** Every other frame repeats the one before (differences alternate between about 10–160 and 0.1–1.2, 8-bit). 48.7% of the whole title's frames are repeats, and two other titles on the same disc show the same pattern. The output reproduces the source exactly. |
| `intl` | much smoother than `prog`; fine | 59.94 bob, as intended |
| `mixed` | very soft, almost pixelated; subtitles fine; the credits judder | a source frame vs output frame crop at 00:20 shows the same detail and the same MPEG-2 blocking. The source runs at about 4.8 Mbps. The softness and blocking come from the disc, made visible by the 2.25× upscale; spline36 adds no detail. |

**Consequences carried to the plan (Unit 1 step 4):**
- **Judder on 60i content.** Any 60i content in a title IVTC'd to 23.976 judders: credit crawls, video-made title cards and inserts. The film body does not. Either v1 accepts this, or D6's per-range VFR output comes forward.
- **The `progressive` class has two content shapes.** Passthrough is right for both:
  - true 29.97p;
  - 14.985p doubled to 29.97.

  The survey's duplicate test only looks for one in five. No true 29.97p title has been found yet.
- **Low-bitrate SD sources stay soft.** That is a limit of the non-AI design. Sharpening and deblocking belong to the v2 `cleanup` filters.
