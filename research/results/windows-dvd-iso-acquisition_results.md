# Making correct DVD ISOs on Windows 11 with tools close to ddrescue + libdvdcss + dvdbackup

The most dependable route is to image the disc **raw** on Windows. First authenticate the drive with the MSYS2 libdvdcss you already use. Then image it with **Cygwin GNU ddrescue 1.30-1** and keep the mapfile. Then do all decryption and remastering in the Ubuntu 26.04 container. To make that decryption deterministic, give libdvdcss 1.5.0 the title keys cached on Windows, renamed to the directory name libdvdcss uses for an image file (`<LABEL>-<serial>-0000000000`).

## TL;DR

- **Primary procedure:** authenticate (MSYS2 libdvdcss 1.4.3), then `ddrescue -b 2048` from Cygwin `/dev/sr0` with a mapfile. The result is a **faithful raw (still-scrambled) image** plus a mapfile that counts every bad sector. Copy `%APPDATA%\dvdcss\<LABEL>-<serial>-<diskkey>` into a container cache directory renamed `<LABEL>-<serial>-0000000000`. In the container, run `DVDCSS_CACHE=… dvdbackup -M` on the raw image, check that no VOB sector is still scrambled, and remaster a **decrypted UDF 1.02 + ISO 9660 ISO** with `genisoimage -dvd-video`. Do not use xorriso for this step: it writes no UDF.
- **Fallback for a damaged or structurally protected disc:** run more ddrescue passes on the same mapfile (re-authenticating between passes if the drive starts refusing scrambled sectors again). If the disc is structurally protected (ARccOS/RipGuard/99-title), use `makemkvcon64.exe backup --decrypt --cache=128 --noscan -r --progress=-same disc:0 <dir>\`. MakeMKV's DVD function is documented as free permanently. Build the ISO from its `VIDEO_TS` with `genisoimage -dvd-video` (container) or `oscdimg -uv` (Windows), and treat that ISO as a decrypted IFO-guided artifact, not a disc image.
- **Rejected or deferred:** a native Windows dvdbackup has no package and would need porting. A custom WSL2 kernel with `CONFIG_BLK_DEV_SR` plus usbipd is not sane for public users. VirtualBox passthrough is officially "experimental". A project-owned ctypes decrypted-ISO imager can work, but only with per-sector scrambling-bit tests and explicit handling of overlapping/fragmented extents. It adds risk without beating "raw image + key cache + container dvdbackup".

## Key Findings

1. **libdvdcss names the image cache directory with a zero disc key, so a Windows-built cache can be reused (documented mechanism, inferred reuse).** libdvdcss builds the cache subdirectory as `/%s-%s-%s` from the disc title (sector 16, offset 40), the manufacturing date + serial (sector 16, offset 813) and the disc key in hex. The disc key buffer is zeroed before authentication, and authentication only runs "if the disc is CSS protected and the ioctls work". So an image file gets `…-0000000000`. A libdvdcss-devel user reported exactly this: the physical disc produced `SOME_TITLE-2000102812240400-17a487205e/` and the dd image produced `SOME_TITLE-2000102812240400-0000000000/` (mailing-list corroboration). Each title key file is named after the title's start LBA in hex, so a renamed copy of the Windows directory should give "key found in cache" hits in the container. This is inferred from the code and must be tested on your disc.
2. **Without a cache, libdvdcss on an image can only use the title-cracking attack (documented).** VideoLAN describes `title` as the method that "does not rely on a key exchange with the DVD drive, but rather uses a crypto attack to guess the title key". The libdvdcss source states it is the only way to decrypt a DVD stored on a hard disc. The README warns that "decrypting a title key may take too much time or even fail". Cracking is a fallback, not the plan.
3. **Cygwin ships GNU ddrescue; MSYS2 and winget do not (documented).** The Cygwin package summary lists `ddrescue` as "1.30-1 | x86_64 | 125 KiB | 2026-04-28 17:05 | stable", with maintainer "Christian Franke". Cygwin's 1.28-2 build notes say "ddrescue no longer aborts immediately if a read fails with EACCES". That matters because Windows reports scrambled-sector refusals as an access/copy-protection error.
4. **The missing last sector is a documented Windows volume-handle limit, not a short disc (documented).** Microsoft's `IOCTL_DISK_GET_LENGTH_INFO` remarks say: "Volume handles do not have access to the full volume. To read or write to the last few sectors of a volume, you must call FSCTL_ALLOW_EXTENDED_DASD_IO." A verifier should **not** silently accept a one-sector-short image.
5. **xorriso is the wrong ISO builder for DVD-Video (documented).** The official GNU xorriso project page and man page state that "it does not produce UDF filesystems which are specified for official video DVD or BD". Its author Thomas Schmitt also wrote in Launchpad bug 1523326: "Indeed, xorriso does ISO 9660, not UDF." libdvdread locates `VIDEO_TS` files through UDF. Use `genisoimage -dvd-video` (mkisofs man: "Generate DVD-Video compliant UDF file system… sorting… padding") or `oscdimg -uv` (Microsoft: "UDF 1.02 and ISO 9660 are written… All files in the VIDEO_TS, AUDIO_TS, and JACKET_P directories are written first").
6. **libdvdnav's "Unable to open device file F:." is harmless (documented in source).** `dvd_read_name()` calls plain POSIX `open()` on the path and seeks to sector 32 only to read the disc title/serial. A drive letter cannot be opened like a file on Windows. The failure is logged (`vm: dvd_read_name failed`) after all IFOs have been read, and `vm_reset()` still succeeds. Menus, chapters and cells are unaffected; only `dvd_name`/`dvd_serial` stay empty.

## Recommended procedure (exact commands)

### Windows side (once per disc)

1. **Install** (one time):
   - `winget install Cygwin.Cygwin`, then from the Cygwin installer directory: `setup-x86_64.exe -q -P ddrescue` (Cygwin package `ddrescue` 1.30-1).
   - MSYS2 (installed): `pacman -S mingw-w64-ucrt-x86_64-libdvdcss mingw-w64-ucrt-x86_64-libdvdread` (1.4.3 / 6.1.3).
2. **Authenticate and cache all title keys.** In a UCRT64 shell, set `DVDCSS_VERBOSE=2` and run your existing ctypes probe: `DVDOpen("F:")` through MSYS2 libdvdread + libdvdcss. On a device, libdvdread requests a key for every VOB at open time (the "Get key for /VIDEO_TS/VTS_xx_y.VOB at 0x…" lines). Save stderr as `LABEL.dvdcss.log`. The cache directory `%APPDATA%\dvdcss\<LABEL>-<serial>-<diskkey>\` now holds one file per title start LBA.
3. **Image immediately, in the same session** (Cygwin terminal, no reboot, sleep or re-plug in between):
   ```
   ddrescue -b 2048 -n /dev/sr0 LABEL.raw.iso LABEL.map
   ddrescue -b 2048 -r3 /dev/sr0 LABEL.raw.iso LABEL.map
   ddrescuelog -t LABEL.map
   ```
   If the second run reports new errors clustered in VOB regions, the authentication state has probably been lost. Re-run step 2, then rerun the same ddrescue command: the mapfile makes this resumable and idempotent. Only add `-d` (direct I/O) after testing it on your drive under Cygwin.
4. **Package the key cache for the container.** Copy `%APPDATA%\dvdcss\<LABEL>-<serial>-<diskkey>` to `work\dvdcss\<LABEL>-<serial>-0000000000` (same files, new directory name). Keep the original name in a text file for provenance.

### Container side (Ubuntu 26.04, libdvdcss 1.5.0)

5. **Decrypt via the cache:**
   ```
   DVDCSS_CACHE=/work/dvdcss DVDCSS_VERBOSE=2 dvdbackup -M -i LABEL.raw.iso -n LABEL -o /work/out 2> LABEL.dvdbackup.log
   grep -E "key found in cache|cracking title key|Error cracking" LABEL.dvdbackup.log
   ```
   Pass only if every VOB reports "key found in cache" or belongs to a title with no scrambled sectors, and there are zero "Error cracking" lines.
6. **Check for still-scrambled sectors** (scrambling check, see Verification) on every VOB in `/work/out/LABEL/VIDEO_TS`.
7. **Remaster a decrypted ISO** (`apt-get install genisoimage` in the image build):
   ```
   genisoimage -dvd-video -V LABEL -o /work/LABEL.dec.iso /work/out/LABEL
   ```
8. **Archive** `LABEL.raw.iso` + `LABEL.map` + the key cache + logs as the faithful raw master. Ingest `LABEL.dec.iso` (or `/work/out/LABEL` directly, since the pipeline accepts a `VIDEO_TS` folder).

### Fallback (structural protection or a disc the primary cannot finish)

- **Damaged disc:** keep re-running `ddrescue -b 2048 -r3` on the same mapfile, re-authenticating as needed. GNU ddrescue can also merge passes made on another drive, because the mapfile is the record.
- **Structurally protected disc** (lsdvd shows dozens or 99 titles, or the mapfile shows unreadable runs inside VOBs not referenced by the main PGC):
  ```
  "C:\Program Files (x86)\MakeMKV\makemkvcon64.exe" backup --decrypt --cache=128 --noscan -r --progress=-same disc:0 C:\rips\LABEL\
  ```
  Then build the ISO in the container with `genisoimage -dvd-video`, or on Windows with `oscdimg -uv -lLABEL C:\rips\LABEL C:\rips\LABEL.dec.iso`. Record this artifact as "decrypted, IFO-guided, not sector-faithful".

## Comparison table

| Option | Tools / versions | Install source | Output kind | Bad-sector reporting | Structural-protection behaviour | Admin | Documented vs inferred | Effort |
|---|---|---|---|---|---|---|---|---|
| **A. Raw image + key cache, decrypt in container (recommended)** | MSYS2 libdvdcss 1.4.3 + libdvdread 6.1.3; Cygwin ddrescue 1.30-1; container libdvdcss 1.5.0 + dvdbackup + genisoimage | MSYS2 pacman, Cygwin setup, Ubuntu apt | Raw encrypted ISO (master) → decrypted folder/ISO | ddrescue mapfile, `ddrescuelog -t` | ddrescue logs unreadable sectors faithfully; dvdbackup then follows IFOs and may stall or fail on fake structures | Not needed for MSYS2 auth (verified); ddrescue on `/dev/sr0` unverified | Tools documented; cache reuse inferred from source | Low–medium |
| B. Native open-source suite on Windows (libdvdcss + ddrescue + dvdbackup builds) | As A, plus self-built dvdbackup 0.4.2 | dvdbackup tarball (no Windows package) | Decrypted folder | ddrescue mapfile only for the raw stage | As dvdbackup | Unverified | dvdbackup on MinGW not documented | High (porting) |
| C. Raw image, crack keys in container (no cache) | As A without step 4 | same | Raw → decrypted | mapfile | same as A | — | Documented as a fallback method; reliability not quantified | Low, but non-deterministic |
| D. MakeMKV backup + ISO builder | MakeMKV (`GuinpinSoft.MakeMKV`); genisoimage or oscdimg | winget / vendor; apt / Windows ADK | Decrypted folder → ISO | None documented (log only) | Vendor handles it; the method is not documented | Not documented | CLI documented; output fidelity inferred | Low |
| E. Custom WSL2 kernel + usbipd | usbipd-win 5.3.0; WSL2 kernel rebuilt with `CONFIG_BLK_DEV_SR` | winget; build from microsoft/WSL2-Linux-Kernel | Linux-native ddrescue/dvdbackup | mapfile | as Linux | bind needs admin | usbipd + `.wslconfig kernel=` documented; optical over USB/IP inferred | Very high |
| F. Linux VM with optical passthrough | VirtualBox 7.2.22 `--passthrough`, or Hyper-V VM + usbipd-win | winget | Linux-native | mapfile | as Linux | VM install | VirtualBox: "experimental… may potentially… play encrypted DVDs" | High |
| G. Project-owned ctypes decrypted-ISO imager | MSYS2 libdvdcss/libdvdread via ctypes | project code | Decrypted, same-layout ISO | own read log | Must handle overlaps/fragments explicitly | No | Design inferred; libdvdcss API documented | Medium–high, risky |

## Verification checklist (Q8)

| # | Check | Where | Command / pass condition |
|---|---|---|---|
| 1 | PVD size × 2048 = file size | Container | `isoinfo -d -i X.iso \| grep "Volume size"`; multiply by 2048 and compare with `stat -c %s X.iso`. For the film-A disc: 4,098,336 × 2048 = 8,393,392,128 |
| 1w | Same check | Windows | PowerShell: `$f=[IO.File]::OpenRead('X.iso'); $f.Seek(16*2048+80,0)\|Out-Null; $b=New-Object byte[] 4; $f.Read($b,0,4)\|Out-Null; [BitConverter]::ToUInt32($b,0)*2048; $f.Length` |
| 2 | UDF volume consistent | Container | `udfinfo X.iso` (udftools); the reported block count must not exceed the file size / 2048 |
| 3 | Zero unrecovered sectors | Windows (Cygwin) | `ddrescuelog -t LABEL.map`: non-tried, non-trimmed, non-scraped and bad-sector must all be 0 |
| 4 | Repeat-read stability | Windows | A second `ddrescue` into `LABEL.raw2.iso`, then `sha256sum` both. If they differ, run `cmp -l` and record the offsets (a few-byte UDF difference between two images of the same disc has been reported on libdvdcss-devel; treat it as an investigation item, not a pass) |
| 5 | Structure matches the disc | Windows + Container | Windows: `ffprobe -f dvdvideo -title N F:` (BtbN 8.0.1) per title. Container: `lsdvd -x X.iso` and `ffprobe -f dvdvideo -title N X.iso`. Title/chapter/cell/audio/subpicture counts must match |
| 6 | No still-scrambled sectors | Container | Script below: must report 0 |
| 7 | Full decode | Container | `ffmpeg -v error -f dvdvideo -title N -i X.iso -f null - 2> decode.log` must be empty |
| 8 | Last sector present | Both | File size equals the PVD size, and the last sector is non-zero or matches the drive's copy |

**Scrambling check (own code).** A DVD-Video sector starts with a 14-byte MPEG-2 pack header (`00 00 01 BA`). The first PES packet therefore starts at offset 0x0E, with its stream_id at 0x11. In the PES header, byte 6 holds `'10'` + `PES_scrambling_control` (2 bits). That puts the field at offset **0x14, mask 0x30** (ISO/IEC 13818-1 field order; the offset arithmetic is inferred). Skip navigation packs (stream_id 0xBB system header at 0x11), which are never scrambled. No established tool that reports this was found:
```
python3 - "$@" <<'EOF'
import sys
for p in sys.argv[1:]:
    n=s=0
    with open(p,'rb') as f:
        while (b:=f.read(2048)):
            n+=1
            if b[:4]==b'\x00\x00\x01\xba' and b[0x11] in (0xe0,0xbd,*range(0xc0,0xc8)) and b[0x14]&0x30: s+=1
    print(p,n,'sectors',s,'scrambled')
EOF
```

## Answers to Q1–Q10

**Q1: how long the authenticated state lasts. Inferred; no primary source found.** libdvdcss's documentation does not say how long the drive's post-authentication state lasts. In the MMC model the drive holds authentication state per session, so it should be lost on media change/eject and on any drive reset. A USB re-plug power-cycles the drive. Bus resets and system sleep (USB suspend) may reset it too. Jean-Baptiste Kempf (VideoLAN) wrote: "CSS is both at the file level and at the disk level. You cannot dd directly…" (mailing list, corroboration). He also confirmed that after "initialising" the drive, the image still carries file-level scrambling. **Design consequence:** never assume the state persists. Image immediately after authentication, and rely on the ddrescue mapfile to resume after re-authenticating.

**Q2: ddrescue on Windows. Documented.**
- No official GNU Windows build exists.
- Cygwin `ddrescue` 1.30-1 (2026-04-28) is the official-channel build, with ddrescue 1.28-2 adding EACCES tolerance on Cygwin. Absent from MSYS2 and winget (your checks).
- Optical usage is documented by the Cygwin maintainer himself. Christian Franke's 2007 Cygwin announcement for ddrescue-1.3-1 says: "When reading from a raw device with sector size > 512 Bytes, it is required to specify the exact sector size with the '-b' option. (for CD/DVD e.g: ddrescue -b 2048 /dev/scd0 cd.iso cd.log)". That example uses `/dev/scd0`, not `/dev/sr0`.
- Cygwin's `/dev/srN` naming for CD drives and the elevation requirement are not confirmed here. Verify both on your drive.

**Q3: dvdbackup on Windows. Documented absence; port feasibility inferred.**
- Latest release is 0.4.2 (2012-06-24), from dvdbackup.sourceforge.net. It is autotools-based (a Launchpad bug cites outdated `config.guess`).
- No MSYS2 package (your check). A Cygwin package was not found (unverified).
- An MSYS2 UCRT64 build is feasible but would need patches. Inferred issues: POSIX `mkdir(path, mode)`, and output files opened without `O_BINARY`, which would corrupt VOBs in text mode.
- libdvdread's `DVDOpen()` treats a path whose first character `isalpha()` and is followed by `:` as a drive. `F:` works, as you observed.
- **Recommendation:** do not port; run dvdbackup in the container on the image.

**Q4: libdvdcss on an encrypted image. Documented methods; reuse inferred.**
- **Methods:** with no drive ioctls there is no disc-key exchange, so title keys come from the cache or from the `title` crypto attack (documented).
- **Environment variables (documented):**
  - `DVDCSS_VERBOSE` 0/1/2.
  - `DVDCSS_METHOD` key (default) / disc ("CPU intensive and requires 64 MB") / title.
  - `DVDCSS_CACHE` (default `${HOME}/.dvdcss/` on Unix). Its handling was fixed in 1.4.0/1.4.1 ("Fix cases where the cache directory was not used").
- **Version note:** 1.5.0 adds CPXM/DVD-Audio and a Meson build; its NEWS lists no change to CSS cache naming.
- **Reliability and known failures:** the README warns that title cracking "may take too much time or even fail" and "will not work if the key changes in the middle of a title". Failure logs show `title key is 00:00:00:00:00`, `fatal error in vts css key`, and libdvdread `Error cracking CSS key for /VIDEO_TS/VTS_01_1.VOB` (2004 list, corroboration).
- **Cache reuse:** the image directory name is `<title>-<serial>-0000000000`. Renaming the Windows directory to that name is the reuse path (Key Finding 1).
- **How failure surfaces in dvdbackup:** libdvdread logs the error, and dvdbackup most likely still writes the (scrambled) data and exits 0 (inferred). Checks 6 and 7 are therefore mandatory.

**Q5: structural protection. Inferred; no primary vendor documentation.**
- **Effect on each reader:** ddrescue images such discs faithfully, intentional bad sectors included, and logs them in the mapfile. dvdbackup `-M` follows the IFOs, so it can stall on unreadable sectors or copy decoy titles. libdvdread/ffmpeg on the result behave like the disc.
- **Detecting protection up front:** title counts near 99, many same-length titles, and mapfile errors inside VOB extents of an otherwise healthy disc.
- **What an "ISO" means here:** for such discs, a raw ISO is a faithful but unplayable-in-places master. A decrypted, IFO-guided `VIDEO_TS` (MakeMKV or dvdbackup `-F` of the main title) is the workable artifact.

**Q6: MakeMKV. Documented CLI and licensing; output fidelity not documented.**
- **Command line:** `makemkvcon backup --decrypt --cache=16 --noscan -r --progress=-same disc:0 c:\folder` comes from the official usage.txt. `--decrypt` means "Decrypt stream files during backup. Default: no decryption". On cache size, usage.txt says verbatim: "About 128 MB is recommended for streaming and backup, 512MB for DVD conversion and 1024MB for Blu-ray conversion." Its own example uses `--cache=16`.
- **Licensing:** makemkv.com says "Functionality to open DVD discs is free and will always stay free." Forum users report the program still demands a current beta key or version even for DVDs (corroboration; conflict noted).
- **Windows 11 CLI:** `makemkvcon64.exe` ships with the Windows install (corroboration).
- **Output:** whether the output is byte-identical apart from descrambling, or repairs protection sectors, is not documented.
- **Folder vs ISO:** a forum post reports that omitting the trailing `\` produces an ISO-like file, so always end the target with `\` (corroboration).

**Q7: building an ISO from `VIDEO_TS`. Documented.**
- **oscdimg:** `-uv` gives "UDF 1.02 and ISO 9660… VIDEO_TS… written first". `-u1 -udfver102` gives a bridge without the DVD-Video ordering guarantee. It is part of the Windows ADK, and its own help says "Licensed only for producing Microsoft authorized content" (corroboration).
- **genisoimage/mkisofs `-dvd-video`:** UDF + sorting + padding, documented. It fails loudly if the IFO/VOB sizes are inconsistent.
- **xorriso:** unsuitable. The official GNU xorriso page and man page say it "does not produce UDF filesystems which are specified for official video DVD or BD".
- **ImgBurn build mode:** not researched here.
- **Sector offsets after re-mastering:** offsets inside IFOs are relative to each VTS, so re-mastering is safe when files stay contiguous and ordered (inferred).
- **Is an ISO needed?** Not for processing. It is only useful as a single-file archive.

**Q8: verification and the last sector. Documented for the Windows limit; disc contents inferred.**
- **Windows behaviour:** volume handles stop short of the end unless `FSCTL_ALLOW_EXTENDED_DASD_IO` is issued on the same handle (Microsoft Learn).
- **What the last sector holds:** in UDF this is typically where a second Anchor Volume Descriptor Pointer may sit (ECMA-167 allows 256, N−256 and N; inferred). Inspect it with `xxd -s $((4098335*2048)) -l 64 X.iso`.
- **Which tools read it:** ddrescue via `/dev/sr0` and MakeMKV use device-level access and should read it. ImgBurn is unverified. Confirm all of these with check 1.
- **Verifier policy:** fail on a one-sector-short image unless the missing sector has been re-read via `FSCTL_ALLOW_EXTENDED_DASD_IO` or a device path.

**Q9: libdvdnav "Unable to open device file F:." Documented in source.** See Key Finding 6. Kodi's fork adds a `DVDUDFVolumeInfo` fallback, but whether upstream 6.1.x/7.0 replaced `dvd_read_name()` is unconfirmed. In any case the failure costs only the title name/serial.

**Q10: WSL2 / VM routes. Partly documented.**
- **Kernel config:** your 5.15.146.1 kernel lacks `CONFIG_BLK_DEV_SR`. Whether current 6.6.x or 6.18.x Microsoft configs enable it was **not verified**; check `zcat /proc/config.gz | grep BLK_DEV_SR` after `wsl --update`.
- **usbipd + custom kernel:** Microsoft documents `usbipd bind` (admin), `usbipd attach --wsl --busid <id>`, and a custom kernel via `.wslconfig` `kernel=`. A WSL2-attached device goes to "the one-and-only WSL kernel" and is visible in all distros. That includes Docker Desktop's, but containers still need `--device`.
- **VirtualBox:** the manual calls passthrough experimental. It "may potentially" enable "Playing encrypted DVDs", and one forum log shows "passthrough unimplemented for command 0x44" (corroboration).
- **Hyper-V:** it has no CSS-capable optical passthrough. The usbipd-win README does list Hyper-V guests as clients, so a stock Ubuntu Hyper-V VM (whose kernel ships `sr_mod`) with usbipd is the least-bad VM route (inferred).
- **VirtualBox with Hyper-V on Windows 11:** VirtualBox can run on top of Hyper-V (manual section "Using Hyper-V with Oracle VM VirtualBox"). Expect lower performance (inferred).

## Project-owned ctypes imager: soundness

- **Shared sectors / overlapping extents:** a sector inside two VOB extents with different title keys is ambiguous. Decrypt only sectors whose PES scrambling bits are set, using the key of the file whose start LBA most recently preceded it. Log every overlap.
- **`VIDEO_TS.VOB` and menu VOBs** have their own title keys. `DVDCSS_SEEK_KEY` must be issued at each file's start LBA, which libdvdread already does per file.
- **Fragmented UDF extents:** libdvdread's `UDFFindFile` returns one start LBA and size, which assumes contiguous files (inferred). Fragmented files would be mis-keyed, so detect them and abort.
- **Descrambled bits:** confirm that `READ_DECRYPT` clears the scrambling-control bits, or check 6 will mis-report.
- **Established tools** (MakeMKV) describe only "decrypt stream files during backup". None documents a same-layout method.
- **Verdict:** sound in principle, but redundant with the recommended raw image + key cache route.

## Caveats

- VideoLAN's own page now says "The latest version of libdvdcss is 1.6.0". Jean-Baptiste Kempf's July 2026 release post describes 1.6.0 as adding CPRM decryption and fixing 1.5.0 bugs, including that "the decryption cache could be torn down twice (it is now refcounted)". That fix concerns the CPPM/CPXM path, and the post does not say whether CSS cache naming changed. Your container pins 1.5.0.
- Cache reuse, the authentication lifetime, the Cygwin `/dev/sr0` mapping and elevation, and genisoimage output readability by libdvdread are inferred and must be tested.

## Facts to verify on your own drive

1. Does a fresh `ddrescue` on `/dev/sr0`, right after MSYS2 authentication, read every VOB sector? Does it still do so after sleep, after an eject/re-insert, and after a USB re-plug?
2. Does Cygwin `/dev/sr0` map to the ASUS drive, and does it work without admin?
3. Does the ddrescue output size equal 8,393,392,128 bytes (last sector 4,098,335 included), and what does that sector contain?
4. Does the container log "key found in cache" for every VOB with the renamed `-0000000000` directory?
5. Do lsdvd/ffprobe report identical structure for the drive, the raw ISO and the genisoimage ISO?
6. Do two raw images hash identically? If not, where do they differ?
7. Do the RPC-II region state and change counter stay unchanged (4 changes left) after the whole procedure?