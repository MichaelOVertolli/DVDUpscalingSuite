# Research prompt: making correct DVD ISOs on Windows 11 with tools close to ddrescue + libdvdcss + dvdbackup

## Background

I am building a non-AI DVD → 1080p restoration pipeline. It runs only inside a pinned **Ubuntu 26.04** Docker container that has `ffmpeg` 8.0.1 (with the `dvdvideo` demuxer), `lsdvd`, `dvdbackup`, `gddrescue`, `libdvdread`/`libdvdnav`, and **libdvdcss 1.5.0** (built by `libdvd-pkg` 1.5.0-1). The pipeline's ingest stage accepts an **ISO file** or a directory containing `VIDEO_TS`. For an ISO it runs `dvdbackup -M -i disc.iso -n LABEL -o DIR` on the file directly. libdvdread documents `DVDOpen()` as accepting "an image file" and says of non-device paths that "we hope that the image is decrypted". Whether libdvdcss can crack title keys from an **encrypted** image file is inferred, not documented.

The host is **Windows 11** (build 22000) with Docker Desktop (WSL2 backend). Discs are commercial **Region 1 NTSC** DVDs from the 1990s to the 2010s that I own. The drive is an **ASUS SDRW-08V1M-U, firmware A102**: external USB-C, enumerated by Windows as `USBSTOR\CDROM&VEN_ASUS&PROD_SDRW-08V1M-U&REV_A102`. Its RPC region state has not been queried. USB-device passthrough routes (usbipd-win, VM USB or optical passthrough) are therefore possible in principle. usbipd-win is not installed.

**Verified on this drive (2026-11-03, a test film R1, plain filesystem reads through `F:\VIDEO_TS`, no libdvdcss loaded):**
- IFOs read normally.
- In the VOBs, unscrambled sectors read normally. Scrambled sectors fail with the Windows error *"Copy Protection Error - The read failed because the sector is encrypted"*.
- About half of the sampled main-feature sectors are scrambled.
- The MPEG-2 picture coding extensions in the unscrambled sectors are readable: 145/145 sampled pictures had `progressive_frame=1`, and 52% had `repeat_first_field=1`.

So Q1's first part is answered: unauthenticated raw reads fail on scrambled sectors. **Focus Q1 on what happens after authentication.**

**Also verified on this drive and disc (2026-11-03):**
- **Drive and disc state:** `IOCTL_DVD_GET_REGION` gives CSS, drive region 1, 4 changes left. The disc's copyright descriptor gives CSS, region mask 0xFE.
- **Volume size:** the ISO 9660 PVD volume space size is 4,098,336 sectors, with a UDF AVDP at sector 256. `IOCTL_DISK_GET_LENGTH_INFO` gives the same size (8,393,392,128 bytes).
- **The one-sector problem:** reads of `\\.\F:` return 0 bytes (EOF) at the last sector (4,098,335), and WMI's `Win32_CDROMDrive.Size` is one sector smaller. **For Q8, also answer:** is this a known Windows volume-handle behaviour, and what is in a DVD's last sector? Do ddrescue (Cygwin `/dev/sr0`), ImgBurn and MakeMKV read it? Should a verifier tolerate a one-sector-short image?
- **winget availability:** no ddrescue package. Available: `Cygwin.Cygwin` 3.7.0, `GuinpinSoft.MakeMKV`, `MediaArea.MediaInfo` (CLI) 26.10, `BtbN.FFmpeg.GPL.8.0` 8.0.1, `Gyan.FFmpeg` 9.0.2, `dorssel.usbipd-win` 5.3.0, `Oracle.VirtualBox` 7.2.22, `LIGHTNINGUK.ImgBurn` 2.5.8.
- **WSL:** installed WSL is 2.1.5, kernel 5.15.146.1.

**Q1 is now answered locally (2026-11-03).** Do not research it further except for one point: **how long the authenticated state lasts** (media change, bus reset, USB re-plug, sleep).
- MSYS2 libdvdcss 1.4.3 (ctypes, no admin) uses the "Win2K API". It authenticated with an RPC-II region-1 drive, decrypted the disc key with a player key, and got the title keys "the classic way".
- After that process exited, a fresh process with no libdvdcss read every previously refused sector, through `\\.\F:` and the filesystem, and received the raw scrambled data.
- Title keys are cached in `%APPDATA%\dvdcss\<LABEL>-<date>-<diskkey>\<LBA hex>`.

**Q9 is largely answered.** Research only the remaining question: **why libdvdnav printed "Unable to open device file F:."** while libdvdread worked, and whether that affects menus or chapters.
- MediaInfo CLI 26.10 cannot see pulldown on a CSS disc.
- The `BtbN.FFmpeg.GPL.8.0` build includes `dvdvideo` with **libdvdcss compiled in**, and decodes cleanly straight from the drive.

**New question for Q4:** given the libdvdcss key cache layout above, can a cache directory created on Windows from the physical disc be reused by libdvdcss 1.5.0 in the container (`DVDCSS_CACHE`) when it opens the **encrypted image file**? How does libdvdcss name the cache directory for an image (it cannot read the disc key without a drive)?

**New question for the comparison:** a project-owned decrypted-ISO imager. It would use ctypes against libdvdcss/libdvdread: UDF extents from `UDFFindFile`, then a whole-disc sector loop with `SEEK_KEY` at each VOB start and `READ_DECRYPT` inside VOB extents, writing a same-layout decrypted ISO. Is this sound? Specifically:
- sectors shared between VOB extents;
- `VIDEO_TS.VOB` and menu VOBs with their own title keys;
- VOB extents that are fragmented in UDF;
- how established tools that produce decrypted ISOs describe their method (documentation only). The Linux pipeline starts at the ISO. **I need a procedure for making the ISOs correctly on Windows**, ideally with a tool suite close to the container's (ddrescue-style imaging with a mapfile, libdvdcss, dvdbackup).

Verified facts on this host (2026-11-02):

- The stock WSL2 kernel `5.15.146.1-microsoft-standard-WSL2` has `# CONFIG_BLK_DEV_SR is not set` and `CONFIG_USBIP_VHCI_HCD=y`. An optical drive therefore cannot appear as `/dev/sr0` in WSL2 or in Docker Desktop without a custom kernel.
- MSYS2 (installed) has packages `mingw-w64-ucrt-x86_64-libdvdcss` 1.4.3, `-libdvdread` 6.1.3, `-libdvdnav` 6.1.1, `-vlc` 3.0.18 and `msys/xorriso` 1.5.4. A package search found **no `dvdbackup` and no `ddrescue`** in MSYS2.
- `winget` 1.29 is available.

What "correct" means for this pipeline:

- Every sector of the disc is either captured or reported as unrecoverable, with a count.
- The image is either a faithful raw image or a faithful decrypted image, and I know which.
- `lsdvd`, `dvdbackup` and `ffmpeg -f dvdvideo` in the container read it with the same titles, chapters, cells, audio and subtitle streams as the physical disc.
- No silent truncation, no still-scrambled VOB sectors.

## Constraints

- Use **primary sources**: vendor documentation, man pages, official project sites and changelogs, and Microsoft documentation (for Windows storage ioctls and WSL kernels). Forum posts are acceptable only as **corroboration** of a primary claim, and must be marked that way.
- Prefer **open-source tools installed from official channels**: winget, MSYS2, Cygwin, or the vendor's own download page. Name the exact package and version. Commercial tools may be described and compared, but they are not the default.
- Do not reproduce code from third-party applications. Command lines from a tool's own documentation are fine.
- For every claim, say whether it is **documented** (with a citation) or **inferred**.
- Out of scope: legal questions (handled elsewhere), Blu-ray, and transcoding.

## Research questions

1. **Raw reads and CSS authentication on Windows.** On Windows 11, does an RPC-2 drive refuse raw reads (`\\.\D:` or Cygwin `/dev/sr0`) of CSS-scrambled sectors until a CSS authentication handshake has been done? Answer each of these:
   - Which mechanism does libdvdcss use on Windows (`IOCTL_DVD_*` / SPTI)?
   - Does it need administrator rights?
   - After libdvdcss (or VLC) authenticates, do later raw reads by another process succeed, and for how long (until media change, until bus reset)?
   - What error does the drive return otherwise?
2. **ddrescue on Windows.** Is GNU ddrescue available as an official build for Windows? Check the Cygwin package (name, version), MSYS2 (confirm absence), and the GNU project's own notes. Does it work on an optical drive under Cygwin (`/dev/sr0` naming, `-b 2048`, the mapfile, retry passes)? Does it need elevation? If not, what is the closest open-source Windows equivalent that keeps a mapfile or read log of bad sectors?
3. **dvdbackup on Windows.** Is there any maintained Windows build of dvdbackup (Cygwin package, MSYS2, vendor binary)? If not, how feasible is building dvdbackup from its official release tarball in MSYS2 UCRT64 against the MSYS2 libdvdread/libdvdcss packages? Cover the build system, known Windows issues, and the device-path syntax libdvdread expects on Windows (`D:`, `\\.\D:`).
4. **libdvdcss on an encrypted image file.** Do libdvdcss 1.4.3 and 1.5.0 decrypt a raw (still-encrypted) ISO image file, with no drive present, by cracking title keys? Cover:
   - which method (`DVDCSS_METHOD` title/disc/key) is used;
   - the documented environment variables (`DVDCSS_METHOD`, `DVDCSS_VERBOSE`, `DVDCSS_CACHE`);
   - how reliable cracking is and how long it takes;
   - which failures are known (titles with no encrypted sectors to attack, all-zero keys);
   - how a failure surfaces in dvdbackup (scrambled output, errors, exit code).
5. **Structural copy protection.** Many 2005+ studio discs carry ARccOS, RipGuard, Disney "X-Project" (99 titles), intentionally unreadable sectors or fake IFO structures.
   - What does each do to (a) a whole-disc raw imager like ddrescue, (b) an IFO-guided copier like dvdbackup, and (c) libdvdread/ffmpeg `dvdvideo` reading the result?
   - How can a protected disc be detected up front?
   - What does an "ISO" of such a disc even mean? Is a decrypted, IFO-guided `VIDEO_TS` copy the only workable artifact?
6. **MakeMKV backup mode** (for comparison, and as a fallback).
   - Command line: `makemkvcon backup --decrypt disc:N <dir>` or the current equivalent.
   - Output: is it a complete decrypted `VIDEO_TS` with every IFO, BUP and VOB, byte-identical apart from descrambling? Does it repair or skip structural-protection sectors?
   - Licensing: is DVD backup free indefinitely, or tied to the beta key?
   - Is the Windows 11 CLI supported?
7. **Building an ISO from a decrypted `VIDEO_TS` on Windows.** Compare `xorriso` (MSYS2, verified available) with `-as mkisofs -dvd-video`, Microsoft `oscdimg` (`-u1`/`-u2`, UDF 1.02 bridge), and ImgBurn's "build" mode. For each:
   - Does it produce a UDF 1.02 + ISO 9660 bridge image with `VIDEO_TS` sorted first, as DVD-Video expects?
   - Do libdvdread, `lsdvd` and ffmpeg `dvdvideo` read the result? Is there any known issue with IFO/VOB sector offsets after re-mastering?
   - Is an ISO needed at all? (The pipeline also accepts a `VIDEO_TS` folder; an ISO is only wanted as a single-file archival master.)
8. **Verifying an ISO.** What checks, runnable on Windows or in the Ubuntu container, prove an image is complete and usable? For example:
   - the ISO 9660 PVD volume space size × 2048 equals the file size;
   - the UDF volume size;
   - zero unrecovered sectors in the mapfile or read log;
   - two reads producing the same sha256;
   - `lsdvd` title and chapter structure matching the disc;
   - **detecting still-scrambled sectors** in a VOB: the PES scrambling-control bits in MPEG-2 PS pack/PES headers, documented byte offsets, and an existing tool that reports them.
9. **Previewing a disc's cadence from Windows.** Before ripping, or right after, cheaply:
   - What does MediaInfo report for a soft-telecined DVD title ("Scan type", "Scan order: 2:3 Pulldown", "Original frame rate")? What does it report for hard-telecined and for true-interlaced titles?
   - Can MediaInfo read these fields from an **encrypted** disc (IFOs are never scrambled, but the picture headers inside VOBs are)?
   - Does any official ffmpeg Windows build (e.g. the builds linked from ffmpeg.org) include the `dvdvideo` demuxer (libdvdread/libdvdnav), and does it load libdvdcss on Windows so that `ffprobe -f dvdvideo` can count `repeat_pict` flags straight from the drive?
10. **WSL2 / Docker Desktop route.** Is `CONFIG_BLK_DEV_SR` enabled in any current Microsoft WSL2 kernel (6.6.x series)? Check the kernel config in `microsoft/WSL2-Linux-Kernel` releases. With usbipd-win and a USB DVD drive, what are the documented steps and limits (custom kernel, `sr_mod`, Docker Desktop's own distro not seeing the device)? Is this a sane option at all for a public Windows user? Also cover the alternative of a small **Linux VM with optical-drive passthrough**:
   - Does VirtualBox's host-drive "passthrough" mode forward the CSS authentication commands, so that libdvdcss and ddrescue work in the guest?
   - Does VirtualBox coexist with Hyper-V/WSL2 on Windows 11 (performance and known breakage)?
   - Does Hyper-V itself offer an equivalent?

## Desired output

`research/results/windows-dvd-iso-acquisition_results.md` with:

- A **TL;DR recommendation**: one procedure, with exact commands, from "disc in the drive" to "ISO ready to `dvdup ingest`", plus the fallback for a disc the primary procedure cannot handle (damaged or structurally protected).
- A **comparison table** of the options: native open-source suite (libdvdcss + ddrescue + dvdbackup builds); raw encrypted image with decryption in the container; MakeMKV backup + xorriso; custom WSL2 kernel + usbipd; Linux VM with optical passthrough. Columns: tools/versions, install source, output kind (raw encrypted / decrypted ISO / decrypted folder), mapfile or bad-sector reporting, structural-protection behaviour, admin rights, documented vs inferred, effort.
- A **verification checklist** (Q8) with the exact command for each check, marked "Windows" or "container".
- The answers to Q1–Q10, each tagged documented/inferred, with citations.
- A list of **facts I should verify on my own drive** before committing to the procedure.
