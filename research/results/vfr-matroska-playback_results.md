# Two-rate VFR Matroska (x265 + mkvmerge): player behaviour, the Plex → LG OLED C2 chain, and per-range processing in VapourSynth

Your two-rate VFR file is valid Matroska, and the open risks are in playback, not in the file. On your own chain the Plex app on webOS does not switch refresh rates, so the TV stays at 60 Hz. Whether the C2's built-in media pipeline honours each frame's timestamp across 24p↔60p switches is not documented anywhere. The one closely matching report (a 2020 LG CX playing a mixed 24/30 fps MKV through Plex) describes trouble in the higher-rate sections. Build the VFR file, but test it on the C2 before committing a library to it. Keep a 59.94 CFR file (film shown with 3:2 repeats) as the fallback: on a C2 with Real Cinema enabled it should look almost identical.

## TL;DR

- **The file is fine; the players are the unknown.** Matroska times every block individually, and mkvmerge's external-timestamp mode exists "in order to create files with variable frame rate video". `DefaultDuration` is only a per-track hint. HEVC VUI timing cannot be corrected by mkvmerge (`--fix-bitstream-timing-information` works only for AVC). No TV or set-top box vendor documents behaviour at in-file rate changes. Frame-rate matching everywhere (Apple TV, Kodi, Shield, Plex) is documented as happening at playback start.
- **On your chain:** with subtitles off and audio that Direct Plays (AC-3; LPCM from app 5.74.0), a 1080p HEVC Main10 MKV should Direct Play. VobSub always forces a full video transcode on the LG app. So does DTS combined with any subtitle. DTS on its own forces an audio transcode with the video copied, which is Direct Stream: an HLS/MPEG-TS remux. Nothing documents whether Plex's transcoder keeps VFR timing. One July 2026 report shows hardware transcoding crashing on 23.976↔29.97 switches.
- **For Q8:** the effective temporal reach of your QTGMC configuration is bounded at roughly 7–9 bobbed frames (about 4–5 input frames) each side. Pad each video range by 10 input frames, which is cheap and comfortably safe. `VDecimate` cycles are counted from frame 0 of its input. The cadence phase therefore does not matter on clean 3:2 material, but the boundaries do: cut film ranges to multiples of 5 frames, or pad and trim them.

## Key Findings

### Q1. Matroska VFR fundamentals — **verified in docs**, with inferred recommendations

- **Well-formed: yes.** Each block's timestamp is Cluster `Timestamp` plus the block's relative offset, scaled by `TimestampScale` (RFC 9559, Oct 2024, §4.5 and §11). Nothing requires a constant frame spacing. The mkvmerge man page (MKVToolNix 103.0, 2026-10-18) states that external timestamp files exist "in order to create files with variable frame rate video or include gaps in audio".
- **What `DefaultDuration` means:** "Number of nanoseconds per frame, expressed in Matroska Ticks" (RFC 9559 §5.1.4.1.13). It is an optional, track-level default. Under RFC 9559's `BlockDuration` rules, a block with no `BlockDuration` takes its duration from `DefaultDuration` when one exists, and otherwise from "the difference between the timestamp of this Block and the timestamp of the next Block". On your track, then, a film frame that lacks a `BlockDuration` nominally "lasts" 16.68 ms even though the next frame comes 41.7 ms later. Players space video frames by timestamp, so this mostly matters for the last frame and for metadata tools (**inferred**).
- **Should mkvmerge write one?** mkvmerge derives a default duration "from the container and/or the encoded bitstream" unless you force one (man page). The MKVToolNix wiki says the Matroska specification "do[es] not know about a concept called 'FPS'". It adds that tools such as MediaInfo nonetheless present `1 / default duration` as the frame rate.
- **Who reads it:** ffmpeg's Matroska muxer *writes* `DefaultDuration` from `avg_frame_rate` or `r_frame_rate` (matroskaenc.c, FFmpeg 7.0 doxygen). Your observed `r_frame_rate` of 19001/317 is ffmpeg's timestamp-grid guess, not a value it read from the file. One hardware player demonstrably reads `DefaultDuration`. In Plex forum thread 667859 (LG CX, server 1.21.1.3795, app 5.6.1, about late 2020), the poster had a mixed 24/30 fps MKV and set the value with `mkvpropedit … --set default-duration=16683333`. They report: "This worked to trick my LG CX into treating the video as 60 fps video." With a 29.97 value, "the 24fps content had severe judder". With `DefaultDuration` removed, "the TV played the video locked at 24fps". This is **reported behaviour**: a single user test on a 2020 model.
- **Recommendation (inferred):** let `DefaultDuration` equal the *shortest* step, 1001/60 ms. mkvmerge already does this, and you can also state it explicitly with `--default-duration 0:60000/1001p` (your tests show `--timestamps` still wins). A player that provisions for the declared rate then prepares for 59.94 and repeats film frames, rather than preparing for 23.976 and dropping video frames. Do not set it to 24000/1001.

### Q2. Timestamp precision — **inferred** (no documented player issue found)

- RFC 9559 §11 has readers round to the nearest nanosecond and notes this "allows some clever TimestampScale values to have a more refined timestamp precision per frame". mkvmerge accepts `--timestamp-scale` values from 1000 to 10000000; the default of 1000000 gives 1 ms.
- I found no player or display bug report attributed to 41/42 ms or 16/17 ms rounding. The rounding error is ≤0.5 ms. The C2 panel refreshes every 8.34 ms at 119.88 Hz, and a 59.94 Hz signal frame lasts 16.7 ms, so the rounding never moves a frame across a refresh boundary when the player snaps to vsync.
- Non-default scale: the RFC's warning that "a lot of Matroska Readers don't take the TrackTimestampScale value into account" concerns the per-track `TrackTimestampScale`, not the segment-level `TimestampScale`. I found no report of a TV demuxer mishandling a 100000 segment scale. However, almost no files in the wild use one.
- **Recommendation:** keep the default 1 ms scale for the TV-facing files. Its error is invisible on your chain, and it is the configuration every hardware demuxer has met before.

### Q3. HEVC bitstream timing — **verified in docs** (x265, mkvmerge); behaviour **inferred**

- x265: "x265 emits a VUI with only the timing info by default"; `--vui-timing-info` is "Default enabled". The values come from the frame rate you feed it, which is your `AssumeFPS` nominal rate.
- mkvmerge `--fix-bitstream-timing-information`: "This has only been implemented for AVC/H.264 video tracks so far." **It does nothing for your HEVC track.**
- Which source wins: ffmpeg's Matroska demuxer presents packet timestamps from the container, and your `ffprobe` per-frame `pts_time` check already confirms the container wins in ffmpeg. For TV hardware pipelines there is no documentation either way.
- **Recommendation (inferred):** run `AssumeFPS` at 60000/1001 so that the VUI, `DefaultDuration` and the highest real rate all agree on "59.94 at most". That is a consistent and conservative signal. Build an A/B variant with `--no-vui-timing-info` for your C2 test. The HEVC spec allows VUI timing to be absent, but some hardware decoders may fall back to unexpected defaults when it is missing.

### Q4. Player/device behaviour on two-rate VFR MKV

No vendor documents behaviour **at an in-file rate change**. Every documented "match frame rate" feature acts at playback start. Blank cells mean no source was found.

| Player / device | Plays two-rate VFR MKV? | Display-mode switch at each change? | Repeats to a fixed refresh? | Known failure | Source / date |
|---|---|---|---|---|---|
| mpv | | | Yes by design: `video-sync=display-resample` syncs to the display's vsync and resamples audio, dropping or duplicating only when badly out of sync | `display-resample` "is incompatible with adaptive sync" | mpv wiki "Display synchronization"; GitHub discussion #14236 (Oct 22, 2025) |
| VLC | | | | | |
| Kodi | | "Adjust display refresh rate" offers "On start/stop" (switch at start, revert at stop); only "clean" cadence patterns trigger a switch (`fpsdetect`) | Yes when switching is disabled: "Kodi will up-convert the movie to 60HZ by displaying single frames multiple times" | | Kodi forum tid 333993 (2018); tid 246414 (2015); OSMC whitelist guide |
| Plex (HTPC) | | "Enable Refresh Rate Switching" plus a switching delay that pauses playback | | | Plex support "HTPC – Settings" |
| Jellyfin (server transcode) | | | | A VFR (13.3–29.97 fps) IVTC'd file was transcoded to 120 fps with duplicated frames and dropped frames on a Roku TV; re-encoding to CFR fixed it | jellyfin issue #10485 (2023) |
| Infuse | | | | | |
| Apple TV (tvOS) | | Match Frame Rate switches the output; "You may experience a blank screen or flickering as your television switches between formats". For HLS, switching needs `FRAME-RATE`, with variants at one rate or integer multiples of the smallest | | | Apple Support 102277; Apple tech talk 503 (tvOS 11.2, 2017) |
| Nvidia Shield | | "Match frame rate (beta)" must be activated manually for each playback; Plex and Kodi do their own automatic matching | "SHIELD will automatically convert the content to match your display" | Plex with auto frame rate: "with auto frame rate switched on every now and again i get stutters… Turning auto frame rate off the issues does disappear" | NVIDIA Shield support page; NVIDIA GeForce forum thread 214727, "Motion stutter / judder in Plex (v2.1 firmware)" (about 2016) |
| Fire TV | | | | | |
| Chromecast with Google TV | | | | | |
| Roku | | | | Dropped frames on a Jellyfin-transcoded VFR file (see Jellyfin row) | jellyfin #10485 |
| LG webOS built-in player | MKV + HEVC listed as supported (USB playback) | | | | LG support "Supported Video Codecs for Connected USB Devices" |
| **Plex app on LG webOS (2022 models)** | **Partially, by analogy:** on an LG CX (2020), a mixed 24/30 fps MKV was "perfect" in the 24 fps film portions; the report describes a problem when playback reached the 30 fps scenes. Plex reported the file as 24 fps | **No.** The Plex webOS app has no frame-rate matching. A 2025 C5 owner reports: "The TV always stays in 60Hz, so 24p movies don't play as smoothly as they should. Real Cinema and other picture options are enabled, but it doesn't fix the issue." | **Yes by default** (60 Hz output); whether the frames land on correct 60 Hz ticks is unverified | First-rate lock-in driven by `DefaultDuration`, shown in a user test: setting it to 16683333 ns made the CX treat the file "as 60 fps video"; with it removed the TV "played the video locked at 24fps" | forums.plex.tv 667859 (server 1.21.1.3795, app 5.6.1, about late 2020); forums.plex.tv 930101, "WebOS frame rate matching LG C5 2025" (Aug 25, 2025) |
| Samsung Tizen | | | | 2023 spec: "HEVC FHD: Level 4.1 supported" (matters for Q5) | Samsung developer "2023 TV Video Specifications" |
| Sony / Android TV | | | | | |

**Common recommendation:** none is documented for VFR specifically. The closest is Kodi forum advice that a native 120 Hz display handles 24p cleanly, and that 60 Hz panels do better with switching disabled. **Inferred:** for two-rate VFR, a fixed 60 Hz output (which the Plex LG app already uses) is the safe mode. Display-mode switching at each change would black the screen for each switch on every device that documents switching.

### Q5. Is a 120000/1001 common multiple ever needed? — **inferred**, with documented constraints

- I found no player or device documented as handling 120 fps nominal *better* than two-rate VFR.
- Costs: 1080p at 119.88 fps exceeds HEVC Level 4.1. The HEVC tiers/levels table (Wikipedia, citing H.265 Annex A) gives Level 4.1 a MaxLumaSr of 133,693,440 samples/s, listed as "1,920×1,080@64.0". Level 5 (267,386,880) is listed as "1,920×1,080@128.0", so 1080p119.88 needs Level 5. Samsung's 2023 spec caps FHD HEVC at "Level 4.1" (**verified in docs**), so a 1080p120 file risks outright rejection there. Duplicated frames also cost bitrate and decoder throughput. The Jellyfin case shows a 120 fps transcode with duplicates producing dropped frames on a Roku.
- Apple's frame-rate matching accepts only variants that are integer multiples of the smallest rate, and 24 and 60 are not multiples of each other. A 120 fps label would satisfy that rule, but nothing documents that tvOS would *benefit* from it.
- **Verdict:** do not use 120 fps. Plain two-rate VFR with honest timestamps is strictly better wherever it works, and 59.94 CFR is the fallback where it does not.

### Q6. Chapters and subtitles across switches — **verified in docs**; drift reports: none found

- Chapter times (`ChapterTimeStart`/`End`) are segment-level times in nanoseconds, independent of any track. Every track's block timestamps sit on the same segment timeline (RFC 9559 §11, §20). A VFR video track therefore cannot change how VobSub, text-subtitle or chapter times are interpreted.
- The one mkvmerge pitfall in this area is applying a `--timestamps` file *to a subtitle track*. The MKVToolNix forum explains that durations are then derived from the next timestamp, and that "no currently supported timestamp format works well (enough) for subtitles". You do not do this, so it does not apply.
- I found no player bug report of subtitle or chapter drift caused by VFR video. The VFR-related A/V drift reports I saw all involve *re-encoding* VFR to a fixed rate (ffmpeg `-r`, Adobe tools), which is relevant to Plex's Transcode path (Q11c).

### Q7. CFR fallback: 23.976 or 59.94? — **reported behaviour** plus **inferred**

- **Prefer 59.94 with 3:2 repeats in the film body.** It keeps every temporal sample of the 60i inserts. On a 60 Hz output the film body is then exactly what the TV would have received from a DVD player anyway. On your C2 specifically, RTINGS ("LG C2 OLED Calibration Settings", 2022) reports that the "LG C2 can remove judder from all sources, but you have to enable the Real Cinema setting", adding: "Note that with OLED Motion enabled, there will always be 24p judder, even with Real Cinema enabled." In the AVS Forum "2022 LG C2-G2 Owner's Thread" (p. 216), user Liam0033 reports that "Real Cinema wouldn't reverse the pull down judder, but Cinematic Motion did". They suspected a "24fps show into a 30fps container… broadcast… at 60hz". A clean 3:2 from your own encoder is the easy case.
- 23.976 with the inserts decimated throws away 60 % of the video-insert motion, which shows as visible judder in scrolling credits and effects. Manual-IVTC practice keeps such sections at the video rate: the Wobbly guide says a 30p setting "should be done on any scenes that are native 29.97 frame/s or 59.94 frame/s".
- I found no formal perceptual study comparing the two.

### Q8. Per-range processing in VapourSynth

**(a) QTGMC temporal radius — inferred from the vs-jetpack docstrings and stage graph** (vs-jetpack API docs, `vsdeinterlace.qtgmc`):

- The motion vectors are analysed once at `tr = max(1, [denoise_tr if MC-denoise and noise restore], basic_tr, [source_match_tr if iterations > 1 and basic_tr], [sharpen_limit radius if temporal], final_tr)`. They are searched on the **prefilter** output, whose default is `tr=2`, and that output is itself built on a Catrom bob ("draft").
- The basic stage runs `binomial_degrain(bobbed, basic_tr=2)`, giving ±2. Source matching is then applied inside the basic stage; `TWICE_REFINED` (mode 3) adds two refinement passes at `source_match.tr = 1`, each up to ±1. `PRESHARPEN` lossless re-weaves source fields and is essentially non-temporal. The final stage runs `mv.degrain(basic, final_tr=1)`, giving ±1.
- **Bound:** prefilter ±2, then basic ±2, then refinements ±2, then final ±1 gives about **±7 bobbed frames**. Add ±2 if default denoise/noise-restore paths are active, plus ±1 field for the draft bob, for about **±9–10 fields**. That is **≈4–5 input (interlaced) frames** each side.
- **Practice:** pad each video range by **10 input frames** on each side before `QTempGaussMC` and trim 20 bobbed frames from each end afterwards. MVTools scene-change detection (`thscd`) usually stops propagation at hard cuts, but do not count on it at section boundaries chosen *between* scene changes.

**(b) VDecimate — verified in docs (vivtc) plus inferred:**

- The documentation says: "It drops one in every *cycle* frames -- the one that is most likely to be a duplicate", and "*cycle*: Size of a cycle, in frames". Cycles are consecutive groups counted from the input's first frame.
- On clean 3:2 material, any 5 consecutive field-matched frames contain exactly one duplicate, so **the phase at which a range starts does not matter** (**inferred**).
- Phase *does* matter where the cadence breaks: at edits, at range edges, and in a cycle straddling film and video. In those cycles VDecimate still drops exactly one frame, possibly a unique one.
- The final partial cycle is not specified in the documentation, and your observation that it is kept whole matches "one in every cycle". **Mitigation:** start and end film ranges on cadence-aligned multiples of 5, or pad by one cycle and trim after decimation (padding of 5 decimates to 4 output frames). Use `dryrun=1` with the frame property ("1 if VDecimate would normally drop the frame") to audit the drops at boundaries.

**(c) `std.Splice` pitfalls — inferred:** generate the timecode file (`Timecodes.from_clip`) from the spliced clip *before* `std.AssumeFPS`. A nominal-rate assumption can rewrite per-frame duration properties, so assert that the v2 file's line count equals the encoded frame count. All ranges must share format and dimensions.

### Q9. `VFMSceneChange` as a boundary signal — **verified in docs** (definition) plus **inferred** (failure modes)

- vivtc docs: "**VFMSceneChange**: 1 if VFM thinks the frame is a scene change, 0 if not". `scthresh` "Sets the scenechange threshold as a percentage of maximum change on the luma plane" (VFM default 12; VDecimate has its own `scthresh`, default 15).
- Being a luma-difference threshold, it will by construction miss slow fades and dissolves, where no single frame pair changes by 12 %. It can also fire on flashes. Use it to *snap* a boundary already found by cadence analysis, within a few frames. Do not use it to *find* boundaries.
- Documented practice: the Wobbly guide advises, for section boundaries, that "with fades to and from scenes, you'll want to put the scene change somewhere in the middle. The first frame before a fade in is usually the best". Wobbly's pattern guessing has an "edge cutoff" for "video where the pattern changes constantly due to editing being done on 60i footage".

### Q10. Concepts from hybrid-cadence tools (prose only)

- **Wibbly/Wobbly:** Wibbly collects VFM and VDecimate metrics, with VFM forced to `mode=0` and `micout=1` "to collect useful metrics". Wobbly works on **sections** ("Start new section at current frame"). Each frame carries a **match** (p/c/n/b/u), a **decimation toggle**, and optional **freezeframes** (replace a frame with its neighbour). A **pattern guesser** runs per section. Wobbly's output rates are limited to 6/12/18/24/30 fps. It "does not currently support *true* VFR … VFR ranges get rounded" and cannot easily output 59.94. Its known failure mode is that edits made on telecined video break the decimation cycle: "Wobbly will simply set it to a wrong framerate, whereas YATTA would automatically determine this was the case and add a decimation."
- **TIVTC TDecimate** (AviSynth): the `hybrid` parameter has these settings: 1 = blend-decimate video sections to a single rate; 2 = "vfr via mkv w/ timecodes file output" (one-pass mode 3, or two-pass mode 5 with a metrics pass in mode 4); 3 = into 30p. Mode 6 converts 120 fps to VFR with a timecode file. The timecode file header reports statistics such as "film / video" percentages and "# of detected vid sections". A changelog entry sets the clip's fps "to average value of the clip in mode 5 (so duration stays the same)". Its VFR video sections are 29.97, not bobbed 59.94. Doom9 users have discussed adding 60 fps sections around it, which is the concept your design formalises.
- **Failure-mode vocabulary:** orphan fields at section ends, broken cycles at edits, misdetected film/video sections, and A/V drift when VFR is later forced to CFR.

## Q11. Your chain: Plex Media Server → Plex app on LG OLED C2

| Case | Expected behaviour | Status (source, date, version) |
|---|---|---|
| HEVC Main10 1080p MKV, AC-3, subs off | Direct Play | **Reported/docs:** LG lists HEVC in MKV and Dolby Digital in MKV (LG USB codec page); LG app Direct Plays AC3/EAC3/AAC |
| VFR in Direct Play | Webstack decodes at fixed 60 Hz output; timestamp fidelity across switches **unknown**; CX analog had trouble in higher-rate sections, and setting `DefaultDuration` to 16683333 ns made the CX treat the file "as 60 fps video" | **Reported** (forums.plex.tv 667859, ~late 2020, app 5.6.1; 930101, Aug 25 2025) |
| VFR in Direct Stream | Remux to HLS/MPEG-TS with video `decision=copy`; PTS should carry over but **unverified** | **Reported** log line: "container=mpegts protocol=hls … Video=… decision=copy" (forums.plex.tv 724294, 2021, webOS app) |
| VFR in Transcode | Output rate/CFR behaviour **unknown**; transcoder is FFmpeg-6.1-based and rebuilds its filter chain at fps changes; HW transcode crashes on 23.976↔29.97 switches, falls back to SW | **Reported** (forums.plex.tv 940615, Jul 14 2026, PMS 1.43.2.10687, user report) |
| VobSub on | Full video transcode (burned in) | **Reported** repeatedly: "Enabling image based subtitles, PGS & VOBSUB, always forces a video transcode" (FordGuy61, forums 2020–2022) |
| VobSub off | No effect on decision | **Reported** |
| "Burn subtitles" setting | Changes ASS handling only ("ASS subtitles direct play if Subtitles = Only Image Formats"); image formats still burn | **Reported** (forums.plex.tv 752293) |
| DTS, subs off | Audio transcoded, video copied (Direct Stream) | **Reported**: "The LG C1 does not support TrueHD or DTS… will be transcoded" (Nov 27 2022, app 5.50.1); C2 same (Dec 30 2022; Dec 3 2024, PMS 1.41.3.9232 → transcoded to AAC); some C2 DTS transcodes buffered (2024–25, app 5.85.0) |
| DTS + any subtitle | Full video transcode | **Reported**: "if the audio is transcoding and any subtitle format is enabled, the video will also transcode" (Nov 27 2022) |
| LPCM (`pcm_s16le/s24le`) in MKV | Direct Play from app 5.74.0 | **Verified (release notes)**: "Added PCM audio direct play support in MKV and TS containers" (Plex for webOS 5.74.0, Dec 12 2023) |
| BT.601 (`smpte170m`) tags at 1080p | **Unknown** — no Plex or LG source found | — |
| Display mode | Stays 60 Hz; no per-stream switching in Plex webOS app: "The TV always stays in 60Hz, so 24p movies don't play as smoothly as they should" | **Reported** (forums.plex.tv 930101, "WebOS frame rate matching LG C5 2025", Aug 25 2025) |
| 24p presentation on panel | Real Cinema needed for judder-free 24p; "with OLED Motion enabled, there will always be 24p judder, even with Real Cinema enabled"; Cinematic Movement = light interpolation | **Reported** (RTINGS "LG C2 OLED Calibration Settings", 2022; AVS Forum C2 thread, 2022) |

**What to watch for in your test**
1. On the server dashboard, confirm "Direct Play" for both video and audio. "Direct Stream" or "Transcode" invalidates the timing test.
2. Build two test clips: film→video→film, and video-first (59.94 frames first, then film). This tests first-rate lock-in (Q11g).
3. In the video ranges, look at scrolling credits and fast pans. Even motion means the frames are honoured; a stutter every few frames means frames are dropped to 24p or 30p. In the film ranges with Real Cinema on, look for even judder-free motion versus a 3:2 pattern.
4. Check lip sync just after each switch and at the end of the episode. Drift points to timestamps being re-derived from a nominal rate.
5. A/B the VUI variants (Q3) and a 59.94 CFR control encode.
6. For colour, encode a frame of SMPTE bars or a skin-tone reference. A hue shift (greens and reds off) means the 601 matrix tag is being ignored. If so, convert to BT.709 in the pipeline for TV-bound files.

**Settings most likely to give Direct Play with frame-accurate timing**
- **Plex LG app:** Direct Play and Direct Stream on. Leave the DTS checkbox off; the C2 cannot decode DTS, and ticking it makes Plex attempt Direct Play with no sound. Subtitles off by default: write the VobSub tracks with the default flag unset, and enable them only when needed, accepting a transcode. Update the app to ≥5.74.0 for LPCM.
- **Plex server:** for test runs, enable the transcoder option to disable video-stream transcoding ("the transcoder may still transcode audio as well as remux video"). A file that cannot Direct Play then fails visibly instead of being re-timed silently.
- **TV:** Real Cinema On, TruMotion Off (or Cinematic Movement if judder bothers you), OLED Motion Off.
- **File:** default audio track AC-3 or LPCM; `DefaultDuration` at 1001/60 ms; 1 ms timestamp scale.

## What the documentation leaves unspecified (verify in your own tests)

- Whether webOS 22's media pipeline (as used by the Plex app) honours per-frame Matroska timestamps across rate changes, or locks to the initial rate, `DefaultDuration`, or VUI.
- Whether the C2 decoder uses VUI timing when present or absent, and whether the HEVC VUI or the container takes priority on any TV.
- Whether Plex Direct Stream (HLS/MPEG-TS) preserves each frame's PTS, and what rate and CFR strategy Plex's software transcoder applies to VFR input.
- Whether the Plex app or the C2 honours BT.601 matrix tags on 1080-line HEVC.
- VDecimate's handling of a final partial cycle (you observed it kept whole), and whether `std.AssumeFPS` rewrites per-frame duration properties.
- The exact temporal reach of QTGMC with default denoise and noise-restore settings. Verify empirically: process with and without padding and diff the boundary frames.
- Behaviour of every Q4 device whose cells are blank, especially Fire TV, Chromecast with Google TV, Infuse, Samsung and Sony, at mid-file rate changes.