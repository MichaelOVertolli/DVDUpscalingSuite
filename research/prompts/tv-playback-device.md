# Research prompt: a playback device for an LG OLED C2 that plays the pipeline's MKV files from a USB drive

## Background

I am building a non-AI DVD → 1080p restoration pipeline. Its outputs are MKV files I want to watch on my TV. Until now the chain was Plex Media Server streaming to the Plex app on the TV, but the server no longer works on my network, and Plex on the TV transcoded the files anyway whenever subtitles or DTS audio were on. I now want a **small device that plugs into the TV by HDMI and plays the files from a USB drive attached to it**, with no server and no network involved in playback.

**The TV:** LG OLED C2 (2022, webOS 22, native 120 Hz panel, SDR content only for this purpose). **Audio goes to the TV's own speakers** through the HDMI input; there is no soundbar or receiver, and none is planned.

**What the files contain** (all of it fixed by the pipeline; the device has to cope with it, not the other way round):
- **Video:** 1080p HEVC **Main10** (x265 4.1), progressive, SDR. Bitrates are moderate (DVD-sourced; well under 20 Mb/s).
- **Frame rates:**
  - **Now (v1):** each file is constant-frame-rate, either **23.976** (inverse-telecined film) or **59.94** (bobbed interlaced video).
  - **Next (v2):** some files are **two-rate variable frame rate** in a single video track: film sections at 23.976 and video sections at 59.94, with per-frame Matroska timestamps (mkvmerge `--timestamps`). The track's `DefaultDuration` is the more common of the two frame steps.
- **Colour:** BT.601 (`smpte170m`) matrix, primaries and transfer, tagged **in the HEVC VUI only**. Today mkvmerge does not copy the tags into the Matroska `Colour` elements, though the pipeline could add them. Nothing is converted to BT.709.
- **Audio:** copied from the disc unchanged. **AC-3** (2.0 and 5.1) on most titles, **DTS** (5.1) on some, and **LPCM** repacked losslessly as `pcm_s16le`/`pcm_s24le` (usually 2.0) on others. Often several audio tracks per file (e.g. a main track and a commentary).
- **Subtitles:** **DVD VobSub** (`S_VOBSUB`, bitmap subtitles at 720×480 with a `size:` line and a palette in CodecPrivate), sometimes two or more tracks, normally not flagged default. Text SRT subtitles may be added later.
- **Chapters:** Matroska chapters from the DVD.
- **File sizes:** commonly 1–10 GB, so many files exceed 4 GB.
- **The drive:** written on Windows, so NTFS or exFAT.

**Already known from my earlier research (you may rely on these; don't re-research them):**
- **The LG C2 does not decode DTS** (reported for C1 and C2 by Plex users, 2022–2024). Any device chosen must decode DTS itself and send PCM (or re-encode to a format the TV accepts) over HDMI.
- **The Plex app on webOS** keeps the output at 60 Hz with no per-stream refresh-rate switching (reported 2025). It burns VobSub subtitles in through a server transcode.
- **Display-mode switching:** on every device that documents it, a switch blanks the screen for 1–3 seconds. For two-rate VFR files, switching at each in-file rate change would therefore be disruptive. A fixed 60 Hz output shows film sections with 3:2 judder. A 120 Hz output would show both rates evenly (5:5 and 2:2), if a device can output that.
- **The C2's own USB media player** lists MKV and HEVC as supported (LG support page); its behaviour on these specific features is undocumented.

**Location and budget:** Canada. **Under $500 CAD** for the player and anything it needs to work (remote, power supply, adapter). The USB drive itself is not included; I already have drives.

**Software:** I am open to any app or player OS (Kodi, LibreELEC/CoreELEC, Infuse, Just Player, MX Player, Nova, Vimu, a vendor's built-in player, the TV's own player). Library browsing with metadata is a nice-to-have. Correct playback is the requirement.

## Research questions

1. **Candidate devices.** Which devices sold in Canada for under $500 CAD can play local files from a **directly attached USB drive** and are well regarded for local-file playback? Consider at least:
   - the Nvidia Shield TV and Shield TV Pro;
   - the Google TV Streamer;
   - Amazon Fire TV 4K Max;
   - Ugoos (e.g. AM6B Plus) with CoreELEC;
   - Zidoo (e.g. Z9X / Z9X Pro);
   - Homatics;
   - Dune HD;
   - a Raspberry Pi 5 with LibreELEC;
   - a low-power x86 mini PC (e.g. Intel N100/N150) running Kodi or LibreELEC;
   - the **LG C2's built-in USB player as the zero-cost baseline**.

   Add any other devices that fit. Exclude any device with no USB host port, or whose USB port cannot read external storage (e.g. Apple TV, Chromecast with Google TV without a hub), and say which you excluded and why. For each candidate give the current Canadian price, where it is sold (Canadian retailers or Amazon.ca), whether it is still in production and receiving updates, and which player apps run on it.
2. **HEVC Main10 1080p decode.** Does each candidate hardware-decode HEVC Main10 at 1080p, at both 23.976 and 59.94? Are any known to fall back to software decoding, drop frames, or mishandle 10-bit SDR (e.g. banding, or wrongly switching the TV into HDR mode)?
3. **Frame-rate matching for constant-rate files (v1).** Can the device and its best player app switch the HDMI output to match the file (1080p23.976 or 2160p23.976 for film, 59.94 for video) automatically per file, without manual toggling? How long is the blank screen, and are there reported stutters with matching on (e.g. the Shield's reported Plex stutter)? Can it output **true 23.976** (24000/1001) rather than 24.000 or a 60 Hz cadence?
4. **Two-rate VFR files (v2).** For each candidate and player app: does it play a Matroska file whose frame steps alternate between ~41.7 ms and ~16.7 ms correctly, frame-accurately and in audio sync? At each in-file rate change, does it switch the display mode, hold the current refresh rate and repeat frames, or stall? Can any candidate output a **fixed 120 Hz (119.88)** at 1080p or 4K to the C2, which would show both rates evenly? If none does, which fixed output (59.94, or matching the file's first frames) does each use? Mark anything found as **verified in docs**, **reported behaviour** (source and date) or **unknown**. Leave unknowns blank rather than guessing.
5. **Audio to TV speakers.** For each candidate and player app: does it decode **DTS** (core, 5.1) to PCM and downmix to stereo or send multichannel PCM, with no passthrough required? Does it play **LPCM** (`pcm_s16le`/`pcm_s24le`) in MKV and **AC-3 5.1** correctly to a TV that is only taking PCM? Are there known issues with multiple audio tracks, track switching mid-file, or audio sync drift? Does the LG C2 accept multichannel LPCM on an HDMI input and downmix it to its speakers, or must the device send stereo?
6. **VobSub subtitles.** Does each candidate's player render `S_VOBSUB` tracks in MKV on the device itself? Does it place and scale them correctly on a 1080p video (using the `size:` line in CodecPrivate, so the 720×480 bitmap is scaled up, not drawn small in a corner)? Does it use the palette? Can the user switch subtitle tracks during playback? Also note SRT support.
7. **Colour handling.** Does each candidate's player honour BT.601 (`smpte170m`) tags on a 1080p HEVC stream? Does it honour them when they are in the HEVC VUI only, or only when they are in the Matroska `Colour` elements? Or does it assume BT.709 for any HD stream? Can the device's HDMI output colour space and range (YCbCr vs RGB, limited vs full) be set so that SDR content is shown correctly on an LG OLED? Cite any report of hue shifts on SD-derived HD content.
8. **Scaling.** The files are 1080p; the TV is 4K. Is it better to have the device output 1080p and let the C2 upscale, or to have the device upscale to 2160p? Is there documented or reputable-review evidence on the quality of each candidate's upscaler compared with the C2's (α9 Gen5) upscaler? Which output setting keeps frame-rate matching working on each device?
9. **USB storage.** For each candidate: does it read NTFS and exFAT, with files over 4 GB? Is a bus-powered 2.5″ HDD reliable on its USB port, or does it need a powered hub? Can it play high-bitrate files from USB without stutter? Does it sleep the drive, and wake it reliably?
10. **The LG C2's built-in player as baseline.** For the C2's own USB player (webOS 22): does it play HEVC Main10 MKV, switch to 24p or play 23.976 cleanly on the 120 Hz panel (Real Cinema), handle two-rate VFR, decode DTS (expected: no), render VobSub, and honour BT.601 tags? If it handles everything except DTS, say so: that would make an external device optional for non-DTS titles.
11. **Known problems and reliability.** For the top candidates, list known firmware bugs relevant to the above: HDMI handshake, CEC with LG TVs, frame-rate-switching bugs, audio dropouts, VobSub rendering bugs, and USB disconnects. Give the source and date, and say whether a later update fixed them.

## Constraints

- Sources:
  - manufacturer specifications, manuals and release notes;
  - player app documentation and changelogs (Kodi wiki, CoreELEC/LibreELEC docs and forums, Infuse support, Just Player and others);
  - LG's published C2 specifications and support pages;
  - reputable reviews (e.g. RTINGS, AVForums, AVS Forum long-running device threads, Kodi forum);
  - Canadian retailer listings for prices.
- Where sources disagree or a claim is anecdotal, say so and give the date. Mark each answer **verified in docs**, **reported behaviour** (with source and date) or **unknown**. Firmware changes behaviour over time, so prefer sources from 2024 onward and flag older ones.
- Prices in CAD, with the retailer and date checked. Note when a device is only available by import, and give the landed cost estimate.
- Do not recommend anything that depends on a network server for playback.
- Name no commercial disc titles; speak of "a 1990s 4:3 TV episode" and the like.

## Desired output

`research/results/tv-playback-device_results.md` with:

1. **A one-paragraph recommendation:** the best device-plus-app combination under $500 CAD for this exact file profile, and a runner-up. Say whether the LG C2's built-in player is good enough on its own for some files.
2. **A comparison table:** candidate (device + recommended app) × the requirements:
   - HEVC Main10 1080p;
   - auto frame-rate match per file;
   - true 23.976 output;
   - two-rate VFR behaviour;
   - fixed 120 Hz output;
   - DTS decode to PCM;
   - LPCM in MKV;
   - AC-3 5.1 to PCM;
   - VobSub rendering and scaling;
   - BT.601 tags honoured;
   - NTFS/exFAT and files over 4 GB;
   - CAD price and retailer.

   Each cell is marked verified / reported / unknown, with a source reference. Blank cells stay blank.
3. **Excluded devices**, each with a one-line reason.
4. **Setup notes for the top pick:** the device and player settings for the frame-rate matching, audio output (PCM, downmix), subtitle rendering, colour space and range, and output resolution. Add the LG C2 picture settings that pair with them (Real Cinema, TruMotion off/Cinematic Movement, Filmmaker/Cinema mode, HDMI Ultra HD Deep Colour on that input).
5. **What to test on arrival.** A short checklist for things the sources leave unknown, which I will check with my own test clips. My clips cover:
   - constant 23.976 and 59.94 clips;
   - two-rate VFR clips with switches at known times;
   - a VobSub clip and an SRT clip;
   - BT.601-tagged vs BT.709-tagged colour clips;
   - DTS, AC-3 and LPCM audio.
6. **Gaps:** a short list of what no source answered.
