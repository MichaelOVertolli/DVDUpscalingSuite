# TV playback device for an LG OLED C2: local MKV playback from USB (DVD-sourced 1080p HEVC Main10, BT.601, VobSub, DTS/AC-3/LPCM)

**Bottom line:** For this file profile, the best combination under $500 CAD is a **Kodi box set to a fixed 1080p 119.88 Hz output**. My top pick is an **Intel N100/N150 mini PC running LibreELEC 12 (Kodi 21)**. The runner-up is the **Ugoos AM6B+ running CoreELEC**. If you want something you can buy in a Canadian store and return easily, the **Nvidia Shield TV Pro with Kodi** is a fallback. On both of my picks, users report that 119.88 Hz output works, so 23.976 film sections show evenly (5:5) and 59.94 video sections show evenly (2:2) in the same file, with no mode switches. On the N100, Kodi's desktop video path converts colour itself, so it is the more likely of the two to honour the BT.601 tags. CoreELEC has a documented bug: with RGB output it applies a fixed BT.601 conversion, and it is reported to label all HD output as BT.709. The Ugoos is also discontinued and only available as an import. Whether the LG C2's built-in player is good enough on its own is **unknown**. LG documents MKV/HEVC, Dolby Digital and PCM, but nothing about 24p handling, embedded VobSub or BT.601. Test it with your clips. At best it is a no-cost player for non-DTS titles, and it will not handle the DTS titles.

## TL;DR

- **Buy a Kodi device and run it at a fixed 1080p 119.88 Hz.** Kodi developer fritsch explains in xbmc PR #24576 that the renderer "works as a queue with time stamps", so a 24 fps video at 120 Hz has each frame rendered "depending on the PTS time 5 times"; two-rate VFR files therefore need no refresh-rate switching. Users report 119.88 Hz output on an N100 under LibreELEC and on the AM6B+ under CoreELEC. On the Shield, 1080p120 is officially supported only for GeForce Now.
- **Top pick: N100/N150 mini PC + LibreELEC; runner-up: Ugoos AM6B+ + CoreELEC.** On the Ugoos, use YCbCr output, never RGB, because RGB triggers a hard-coded BT.601 conversion bug. Expect a hue risk on BT.601 content. The Ugoos is an AliExpress import, roughly US$258–349 before shipping and tax. The Shield TV Pro is listed at $399.99 CAD at Best Buy Canada but was sold out online when checked.
- **Several key behaviours are undocumented on every device**: frame-accurate VFR playback, VobSub scaling on upscaled 1080p, and VUI-only BT.601 tags. Treat the test checklist below as mandatory. If the BT.601 tags turn out not to be honoured, the robust fix belongs in your pipeline: convert to BT.709 and tag it as such.

---

## 1. Recommendation

**Top pick: Intel N100/N150 mini PC + LibreELEC 12 (Kodi 21.x), set to a fixed 1920×1080 at 119.88 Hz.**

- **Decode:** On N100 mini PCs, HEVC Main10 hardware decoding is reported working under LibreELEC (Kodi forum N100 thread, Dec 2023/2024).
- **Refresh rate:** A LibreELEC forum user, Krobar (2024), reports that "when playing 23.976/24 FPS video, refresh rate can be 119.88/120, also 30/59/60 fps videos can use same resolution". He did it with an `<adjustrefreshrate><override>` block in advancedsettings.xml. HDMI 2.0 cannot carry 4K at 120 Hz, but it can carry 1080p at 120 Hz, which is the resolution your files are in.
- **Colour:** Kodi converts YCbCr to RGB itself, using the colour information that FFmpeg passes up from the stream. That makes it the most likely of the candidates to honour BT.601 tags held only in the VUI. This is an inference: no source tests VUI-only tags on this platform.
- **Price:** The CAD price was **not verified** in this research. Check Amazon.ca or Canada Computers listings before buying, and include a CEC-capable setup or a cheap remote.

**Runner-up: Ugoos AM6B+ (Amlogic S922X-J) + CoreELEC.**

- **Reputation:** The CoreELEC community still calls it the best CoreELEC device ("In short, buy the Ugoos AM6B+", CoreELEC forum, 2026).
- **120 Hz:** A user reports "I'm running my Am6b+ at 1080p at 120hz" (CoreELEC forum, 2025).
- **Colour bug:** In the CoreELEC forum thread "Learning about Dolby Vision and CoreELEC development" (Apr 2024), doppingkoala found the "hdmitx_csc_config() function being hardcoded to output RGB with values calculated from YUV444 using a bt.601 transform for a limited range RGB output", and that "if the hdmi output is set to any form of YUV the csc isn't enabled, so the unwanted bt.601 conversion is avoided." A 2019 add-on description says the HDMI colorimetry follows the output mode ("BT709 for HD"). If that still holds, an LG C2 will decode your BT.601-encoded 1080p as BT.709, which is a visible hue shift.
- **Availability:** It is discontinued and an AliExpress import. Its main strengths, Dolby Vision FEL and lossless passthrough, do nothing for SDR DVD content going to TV speakers.

**Retail fallback: Nvidia Shield TV Pro + Kodi.**

- **What works:** Automatic 23.976 switching works with Kodi (Kodi wiki; AVForums, 2025).
- **What is uncertain:** 1080p120 output exists in Shield firmware 9.2.1 (33.2.0.326, rolling out from May 6, 2025), but NVIDIA's release notes document it only for GeForce Now: "Support to stream games on NVIDIA GeForce NOW at 120FPS up to 1080p resolution. GeForce NOW Ultimate membership required." Whether Kodi can select it is unknown.
- **Price and availability:** It is listed at $399.99 CAD at Best Buy Canada (sold out online when checked) after Nvidia raised the US price from US$199.99 to US$299.99 on Oct 2, 2026, saying "the cost of components, including memory, has increased substantially across the industry" (9to5Google). The cheaper non-Pro model is discontinued.

**LG C2 built-in player.** It may be enough for **non-DTS, CFR titles with no embedded VobSub needs**, but every relevant behaviour is undocumented. LG's support pages list MKV with HEVC, Dolby Digital and PCM. External subtitles must have the same filename as the video and sit in the same folder. LG says nothing about 24p handling, embedded VobSub tracks, BT.601 or VFR. Test it before relying on it, and do not count on it for DTS.

---

## 2. Comparison table

Legend: **V** = verified in docs, **R** = reported behaviour (source, date). A blank cell means unknown: no source found. Sources are listed by short name under the table.

| Candidate (device + app) | HEVC Main10 1080p | Auto frame-rate match per file | True 23.976 output | Two-rate VFR behaviour | Fixed 120 Hz (119.88) | DTS → PCM | LPCM in MKV | AC-3 5.1 → PCM | VobSub render & scale | BT.601 tags honoured | NTFS/exFAT, >4 GB | CAD price & retailer |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **N100/N150 mini PC + LibreELEC 12 (Kodi 21)** | R: HEVC 10-bit working [KF-N100, 2023–24] | R: SDR films switch to 23.976 [KF-N100, 2024]; R: AFR with 4 s delay worked [LE-Sophon, 2024] | R: "correct refresh rates 23.976 Hz" [KF-N100, Feb 2024] | R (Kodi generally): picks one rate per file and judders in the other sections; "Always" mode blanks at each change [KF-VFR, 2017, old] | R: 119.88 via advancedsettings override [LE-Krobar, 2024] | | | | R: bitmap subs keep their aspect ratio inside the screen area [Kodi src, 2026]; stretch bug marked fixed v18/v19 [GH-14866] | R: "Kodi applies the correct matrices when dealing with SD and HD" [KF-601, 2017, old]; VUI-only behaviour unknown | | Not verified |
| **Ugoos AM6B+ + CoreELEC 21/22** | R: plays 4K HEVC MKVs [Lon.TV, May 2025] | R: native refresh rate via whitelist [CE-best, 2025] | | | R: "running my Am6b+ at 1080p at 120hz" [CE-best, 2025] | | | | R: same Kodi renderer; CoreELEC builds already ship a bitmap-subtitle zoom setting [GH-29060, Sep 2026] | R (negative risk): HDMI colorimetry "BT709 for HD" [CE-addon, 2019, old]; RGB output uses hard-coded BT.601 CSC; YCbCr avoids it [CE-DV, Apr 2024] | | Import: AliExpress US$258.50–349.32 (Dec 2026 listings); ≈ CAD 400–540 landed incl. GST/HST (estimate); discontinued |
| **Nvidia Shield TV Pro + Kodi** | V: 10-bit HEVC [Kodi wiki Shield] | V: auto refresh switching incl. 23.976 [Kodi wiki Shield]; R: works in Kodi [AVForums, 2025] | V: 23.976 Hz support [Kodi wiki Shield] | | R: 1080p120 output exists, documented only for GeForce Now [NVIDIA release notes; Shield 9.2.1 (33.2.0.326), May 6, 2025]; unknown in Kodi | | | | R: same Kodi renderer as above | | | Best Buy Canada $399.99, sold out online (checked Dec 2026); Amazon.ca $429.99 (Shopbot); reports of $355 at BestBuy.ca/Amazon.ca [AFTVnews comments, Sep 2026] |
| **Raspberry Pi 5 + LibreELEC 12** | V: HEVC up to 4K, 8/10/12-bit [LibreELEC wiki] | R: 2160p23.976 HEVC plays fine [KF-Pi5, 2023] | R: as previous cell | | | | | | R: same Kodi renderer | | | Not verified |
| **Zidoo Z9X Pro + Zidoo player** | R: 4K HEVC playback [mediaplayers.gr] | R: "auto frame rate switching also worked perfectly" [mediaplayers.gr] | R: supports 23.976 and 24 [Son-Vidéo, Jan 2024] | | | | | | | | | Import: US$199 (emiuzek) to US$245.99 + US$35 shipping (eBay); EU €249.95 (LDLC); ≈ CAD 300–420 landed (estimate) |
| **Homatics Box R 4K Plus (sold as "Dune HD Homatics") + Kodi / Just Player** | | Listing claims "MKV AFR" (marketing) [Amazon.ca] | | | | Listing claims "DTS" (marketing) | | | | | | Amazon.ca $306.42 (29 Sep 2026, via Lowpi); listing now "currently unavailable"; Homatics.com US$149.99 |
| **Google TV Streamer + USB-C PD hub + Kodi** | | | | | | | | | | | R: NTFS not supported (prompts to reformat); exFAT works [daily.dev summary, 2026, low-quality source] | US$149 [AFTVnews comment, Sep 2026]; CAD not verified; plus hub (~US$20) and ≥23 W PD supply [BGR] |
| **Fire TV Stick 4K Max + OTG + Kodi** | | | | | | | | | | | R: NTFS not supported [AFTVnews, 2021]; exFAT conflicting: AFTVnews (2021) vs. Kodi forum (2024) "FireOS will not read any external HDD" | Not verified |
| **LG C2 built-in USB player** | V: MKV + HEVC listed [LG Canada support] | | | | n/a | Conflicting: LG Canada webOS page lists DTS for MKV; LG US page says 2020 models lack DTS; your prior research: no DTS | V: PCM listed for MKV [LG support] | V: Dolby Digital decoded by the TV itself [LG support] | Embedded: unknown; external subtitles must share the filename and folder [LG support] | | R: FAT32/NTFS; exFAT "not reliably supported" [totalmedia.ai, low-quality source] | $0 |

**Source keys:**
- **KF-N100:** Kodi forum "Testing out Intel N100 MiniPCs for 2024".
- **LE-Krobar:** LibreELEC forum posts by Krobar (2024).
- **LE-Sophon:** LibreELEC forum, TRIGKEY G4 N100 report.
- **KF-VFR:** Kodi forum "Variable frame rate and Kodi" and "Kodi and nonstandard video framerate" (2017).
- **KF-601:** Kodi forum "Does Kodi convert from SD to HD correctly?" (2017).
- **Kodi src:** xbmc OverlayRenderer.cpp and PR #29079 (Aug 2026).
- **GH-14866, GH-29060:** xbmc GitHub issue #14866 and PR #29060.
- **CE-best:** CoreELEC forum "Best device for CoreELEC in 2025 (and 2026)".
- **CE-addon:** CoreELEC "Amlogic Color Space / Depth information addon" (2019).
- **CE-DV:** CoreELEC "Learning about Dolby Vision and CoreELEC development" (Apr 2024).
- **KF-Pi5:** Kodi forum Raspberry Pi 5 Q&A thread.

**Why the DTS, LPCM and AC-3 columns are blank for the Kodi devices:** no source in this research documents them per device. Kodi decodes audio in software with FFmpeg, the same way on every platform, whenever passthrough is off, so I expect all three to work on every Kodi candidate. That is an expectation, not a sourced finding. It is on the test list.

---

## 3. Excluded devices

- **Apple TV 4K:** it has no way to attach external storage ("there's no way to increase the available storage", TechRadar, 2024). Also, Infuse, its main local player, is reported to draw VobSub on 1080p video "not scaled up" in the top-left quarter (Firecore community).
- **Chromecast with Google TV (no hub):** its only USB-C port is for power, and you asked to exclude it.
- **Nvidia Shield TV (2019 non-Pro "tube"):** discontinued (gHacks, Oct 2026). It also has no USB-A host port, only microSD.
- **Dune HD's own players:** not separately researched. The only Canadian listing found was the Homatics Box R 4K Plus sold under the Dune HD name, which is in the table.

These two are kept in the table but **not recommended**:
- **Fire TV Stick 4K Max:** it has no USB-A port and needs an OTG adapter. NTFS is not supported, exFAT support is contested, and the port runs at USB 2.0.
- **Google TV Streamer:** it needs a powered USB-C hub, and NTFS is reported unsupported.

---

## 4. Setup notes for the top pick (N100/N150 + LibreELEC 12)

**Frame rate. Recommended Mode A: fixed 119.88 Hz, which covers both v1 and v2 files.**
- Settings → System → Display → Resolution: **1920×1080p @ 119.88 Hz**. This needs the C2's EDID to offer it. Use an HDMI 2.1 port on the C2.
- Settings → Player → Videos → **Adjust display refresh rate: Off**, and **Sync playback to display: Off**.
- Kodi then shows 23.976 content 5:5 and 59.94 content 2:2. With no mode switches there is no blanking, and the timing comes from each frame's timestamp. Kodi developer fritsch describes the renderer in xbmc PR #24576: "Kodi's Renderer works as a queue with time stamps. So whenever you would play a 24 fps video, it would render each frame, depending on the PTS time 5 times". Note the trade-off the same developers raise: fritsch warns "If anything is ~8 ms late, you see one frame 5 times ... the other 4 times" and calls 120 Hz "a waste of resources when your input is something else", and developer hugbug asked, "Can you name a single advantage of using 119.88Hz for 23.98Hz material?" So check for occasional hitches.
- That PR (#24576, "[Resolution] Allow Kodi to use higher refresh rates" by 78andyp) would add "Use higher refresh rates" and "Try and match video resolution" options so that "for a 23.976 FPS video 119.88 Hz would be used", and it was still unmerged in its last visible state. That is why Mode B below uses advancedsettings instead.

**Fallback Mode B: switching per file.** Use this if 119.88 Hz is not offered, or Mode A shows hitches.
- Set **Adjust display refresh rate: On start/stop**.
- Whitelist **1080p 23.976** and **1080p 59.94**. With a whitelist, Kodi switches only to exact matches. Whitelisting only 1080p modes also leaves the upscaling to the C2.
- Set "Delay after change of refresh rate" to about 1–2 s.
- Optionally, map film rates to 119.88 in `/storage/.kodi/userdata/advancedsettings.xml`, as Krobar did. Check the exact tag names against the Kodi wiki's advancedsettings page:
  ```xml
  <advancedsettings>
    <video>
      <adjustrefreshrate>
        <override><fpsmin>23.9</fpsmin><fpsmax>24.1</fpsmax><refreshmin>119.8</refreshmin><refreshmax>119.95</refreshmax></override>
        <override><fpsmin>59.9</fpsmin><fpsmax>60.1</fpsmax><refreshmin>119.8</refreshmin><refreshmax>119.95</refreshmax></override>
      </adjustrefreshrate>
    </video>
  </advancedsettings>
  ```
- In Mode B, a two-rate VFR file gets a single output rate chosen when playback starts. Older reports (2017) show Kodi choosing 24p for a mixed 23.976/29.97 file and juddering in the video sections. Do not use "Always" switching for VFR files: it blanks the screen at each rate change.

**Audio** (Settings → System → Audio):
- Output device: HDMI. **Allow passthrough: Off**, so DTS, AC-3 and LPCM are all decoded or sent as PCM.
- **Number of channels: 2.0**, so Kodi downmixes 5.1 to stereo itself. Turn **Stereo upmix off**. If downmixed dialogue sounds quiet, try the "maintain original volume on downmix" option.
- About the C2 and multichannel PCM: users report it accepts multichannel PCM 5.1 on an HDMI input (Sonos community, LG C2 with a Sony disc player) and lists PCM 2.0–7.1 support for eARC (AVForums). How well it downmixes 5.1 PCM to its own speakers is not documented. Sending stereo is the safer default.
- An LG quirk to know about: passing 5.1 LPCM through to a soundbar as 7.1 (AVS Forum). It does not affect you, because you use the TV speakers.

**Subtitles:**
- Settings → Player → Language → preferred subtitle language: "None" or "Forced only", so non-default VobSub tracks stay off. Switch tracks from the OSD subtitle menu during playback.
- Kodi's text-style settings apply only to SRT/ASS. They do not affect VobSub (Kodi wiki).
- VobSub placement comes from the renderer's keep-aspect "screen" alignment. A 720×480 canvas should scale up to full screen height rather than appear small. The 3:2 storage aspect may make glyphs slightly too wide or too narrow compared with the DVD's 4:3 or 16:9 display aspect. This is unverified: test it.
- A bitmap-subtitle zoom and position setting was proposed for upstream Kodi in Sep 2026 and is likely to arrive in v23, not v22.

**Colour space and range:**
- LibreELEC on x86 renders to RGB. Pick **one matched pair** of settings:
  - Kodi "Use limited colour range (16–235)" **Off** with the C2's **Black Level: High (full)** on that input, or
  - Kodi limited **On** with Black Level **Low**.
- Check the result with a black-clipping pattern.
- Keep 10-bit content dithered rather than truncated. Look for Kodi's dither option in the video/display settings if your build has it.

**Output resolution:** 1080p. Let the C2 upscale. CoreELEC and Kodi guidance both say that by default Kodi upscales 1080p to the desktop resolution, and to whitelist 1080p modes if you want the TV to do it ("For most setups, let the TV upscale 1080p films", CoreELEC p3i release notes). No source compares any candidate's upscaler with the C2's α9 Gen5.

**LG C2 settings for that HDMI input:**
- Picture mode **Filmmaker Mode** (or Cinema).
- **TruMotion Off**. Real Cinema and Cinematic Movement only matter for 24 Hz input, so they apply in Mode B.
- **HDMI Ultra HD Deep Colour: On** for the input. LG documents this for HDR from the Shield, and it is harmless for SDR.
- Instant Game Response (ALLM) off.
- Press the green button repeatedly on the remote to show the incoming resolution, refresh rate and colour format (Kodi forum tip) and confirm 1080p 119.88 Hz.

**If you choose the runner-up (AM6B+ CoreELEC) instead:**
- Set HDMI output to **YCbCr 4:4:4 or 4:2:2, never RGB**.
- Apply the same 119.88 Hz approach (Mode A or B) as above.
- Run the BT.601 test first. If hues shift, the fix belongs in the pipeline.

---

## 5. What to test on arrival

1. **Mode A at 1080p 119.88 Hz.** Does the C2 show 1080p120 on the green-button info overlay? Play a 23.976 pan clip and a 59.94 clip for 10 minutes each. Look for hitches (frames shown 4 or 6 times) and for A/V sync drift.
2. **Two-rate VFR clips.** At each known switch time, check: no blanking, motion stays even across the switch, audio stays in sync after several switches, and seeking across a switch point lands on the right frame. Repeat in Mode B and note which rate Kodi picks at start: the DefaultDuration rate, or the rate of the first frames.
3. **True 23.976 in Mode B.** The C2's overlay should read 23.976 or 24 Hz. Watch a slow pan for a repeated frame about every 40 s, which would mean the output is actually 24.000 Hz.
4. **BT.601 versus BT.709 clips.** Compare skin tones and colour bars between the clips, and against a PC player you trust. Test both with the tags in the VUI only and with Matroska `Colour` elements added by mkvmerge. Also try both output paths: RGB on LibreELEC, YCbCr on CoreELEC.
5. **VobSub clip.** Check size, position, palette colours and transparency. Switch between two VobSub tracks mid-playback, and switch from VobSub to SRT. Check 4:3 and 16:9 sources separately.
6. **Audio.** Play DTS 5.1, AC-3 2.0 and 5.1, and LPCM s16le and s24le. Check for stereo downmix levels and dialogue clarity, a clean start with no dropout, and switching between the main and commentary tracks mid-file. Also try 5.1 PCM output to judge the C2's own downmix.
7. **USB.** Test an NTFS drive and an exFAT drive with files over 4 GB. Check that a bus-powered 2.5″ HDD spins up reliably, including after idle spin-down, and that a 20 Mb/s seek-heavy session does not stall.
8. **LG C2 built-in player baseline.** Play the same clips. Record whether it switches to 24p (with Real Cinema), whether it shows embedded VobSub, which colours it shows for the BT.601 clip, how it handles VFR, and confirm DTS fails.
9. **CEC.** Check power-on and off and remote passthrough with SIMPLINK.

---

## 6. Gaps: what no source answered

- **VFR playback on every candidate.** No source covers frame-accurate playback of two-rate (23.976/59.94) Matroska VFR, including the Zidoo, Homatics, Shield and the LG C2.
- **BT.601 in the VUI on 1080p.** No device-specific source covers it for any candidate. For CoreELEC there is no current confirmation of what colorimetry the AVI InfoFrame carries for BT.601-flagged 1080p content.
- **VobSub on upscaled 1080p video.** No test report covers 720×480 VobSub over 1080p video in Kodi 21/22, Zidoo, Just Player or the LG C2.
- **Upscaler quality.** No comparison of any candidate's upscaler with the LG C2's α9 Gen5.
- **The Shield in Kodi.** Whether Kodi on the Shield can select the 1080p120 mode added in firmware 9.2.1.
- **The LG C2's own player.** No documented behaviour for 24p/Real Cinema, embedded subtitle tracks, colour tags or exFAT.
- **USB per device.** Behaviour with bus-powered 2.5″ HDDs and drive sleep/wake, for all candidates.
- **Prices not checked.** No verified current Canadian prices for N100/N150 mini PCs, the Raspberry Pi 5 kit, the Google TV Streamer or the Fire TV Stick 4K Max. Landed import costs for the Ugoos and Zidoo are estimates: assume about 1.38–1.40 CAD per USD plus GST/HST at 5–15%.

---

## Caveats

- Several key reports are old: Kodi's VFR behaviour (2017), Kodi's SD/HD matrix handling (2017) and the CoreELEC colorimetry readout (2019). Firmware and Kodi have changed since.
- The fixed-119.88 Hz plan rests on how Kodi's timestamp renderer is designed and on user reports of 119.88 Hz output. It has not been tested with your VFR files.
- Shield prices in Canada moved sharply in September–October 2026, and stock is patchy. Re-check before buying.
- If your tests show BT.601 tags are ignored, the most robust fix sits in your pipeline: a matrix conversion to BT.709 with matching tags. Device settings alone will not fix it.