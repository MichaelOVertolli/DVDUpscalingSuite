# Installing dvdup

`dvdup` runs inside a Docker image. The image holds every tool it needs (ffmpeg, x265, mkvtoolnix,
the disc tools and a pinned VapourSynth stack), so nothing but Docker is installed on your machine.
This page covers building the image, running it, reading a disc drive on Linux, and the Windows
route, where you make an ISO first.

## What you need

- Docker (Docker Engine on Linux, or Docker Desktop).
- Network access **once**, to build the image. Running `dvdup` needs none, and the wrapper script
  turns the container's network off.
- Disk space. A dual-layer DVD image is about 8.5 GB, and each title adds its own intermediate
  files (`source.mkv`, the encoded video) on top of that. `dvdup prune` removes the large files
  when you are done ([usage.md](usage.md#prune)).
- A lot of CPU time. Encoding to 1080p takes hours per title; [usage.md](usage.md#encode) has the
  measured speeds.

## Build the image

From the repository root:

```sh
docker build -t dvdup:dev .
```

The `Dockerfile` starts from Ubuntu 26.04 (pinned by digest), installs ffmpeg, x265, mkvtoolnix,
mediainfo, lsdvd, dvdbackup, ddrescue and the DVD libraries from apt, builds libdvdcss from the
VideoLAN source package (checked against its published hash), and installs `dvdup` with the
VapourSynth plugins pinned by version and hash in `requirements/vapoursynth.txt`. The image is
rebuilt when you decide to, never automatically: a reproducible old version is better than an
unreviewed new one.

Check it:

```sh
scripts/dvdup.sh versions
```

This prints every tool's version and path, and exits 1 if a required one is missing.

## Run it

`scripts/dvdup.sh` is a wrapper around `docker run`:

```sh
scripts/dvdup.sh <command> [args...]
```

It runs the image `dvdup:dev` with `--network none`, mounts a work directory at `/work` and an
output directory at `/out`, and passes everything after the script name to `dvdup`. It adds `-it`
only when it is attached to a terminal, so `label`'s prompts work interactively and pipes still
work.

| Variable | Meaning | Default |
|---|---|---|
| `DVDUP_WORK` | host directory mounted at `/work` | `./work` |
| `DVDUP_OUT` | host directory mounted at `/out` | `./out` |
| `DVDUP_DEVICE` | optical drive to pass through, such as `/dev/sr0` (Linux only) | none |
| `DVDUP_IMAGE` | image to run | `dvdup:dev` |

The container sees only those two directories. **A file you want `dvdup` to read (an ISO, a key
cache, an MKV to import) must be inside the work directory**, and you name it by its path in the
container: `./work/isos/disc.iso` on the host is `/work/isos/disc.iso` for `dvdup`.

## Linux: reading a disc drive

On Linux you can rip straight from a drive:

```sh
DVDUP_DEVICE=/dev/sr0 scripts/dvdup.sh ingest /dev/sr0
```

`ingest` runs `ddrescue` on the device in two passes (a fast pass, then three retries of the bad
areas), writes the image and its mapfile into the work directory, records the number of unrecovered
bytes in `disc.json`, and then decrypts the image the same way it does for an ISO. Close any
program that has the disc open (a desktop auto-mounter, a media player) first.

Two cautions. The drive path has been exercised only through its checks, not on real hardware by
this project's author, so treat it as the least-tested part of stage 0. And if you would rather not
depend on it, make the ISO yourself with `ddrescue -b 2048 /dev/sr0 disc.iso disc.map`, put the
file under `./work`, and ingest that. Decrypting an image needs no device access.

### Docker Desktop and optical drives

On Windows, `--device` does not help. Docker Desktop runs containers in a Linux virtual machine, and its Linux kernel has no driver for
optical drives (`CONFIG_BLK_DEV_SR` is not set in the stock WSL2 kernel). The drive never shows up
as `/dev/sr0` inside the container, whatever you pass. There are two ways in:

1. **Make an ISO on the host** and ingest that. On Windows, the scripts in `scripts/windows/` do
   this, including the disc's title keys: [Windows: making an ISO](#windows-making-an-iso) below.
2. **`dvdup import`** an MKV, VOB or MPG that another tool made. `import` copies the file into a
   title directory (the audio and video are not re-encoded) and you carry on from `classify`. It
   skips the ingest and probe stages, so `dvdup run` does not apply to an imported disc: run
   `classify`, `filter`, `encode`, `mux` and `qc` yourself ([usage.md](usage.md#import)).

## The network is off by design

The wrapper passes `--network none`. `dvdup` processes local files and has no reason to connect
anywhere; with the network off, a tool that tried would fail where you can see it. Everything that
needs the network (apt, the Python wheels, the libdvdcss source) happens at build time. If you run
the image yourself, keep the flag: `docker run --rm --network none -v "$PWD/work:/work" -v
"$PWD/out:/out" dvdup:dev <command>`.

See [security.md](security.md) for the rest of the safety rules.

## Windows: making an ISO

The pipeline runs in a Linux container, and Docker Desktop cannot see an optical drive: the stock
WSL2 kernel has no `sr` driver, so the drive never appears as `/dev/sr0`. On Windows, you therefore
make the disc image on the host with the scripts in `scripts/windows/`, then give the container the
image together with the disc's title keys.

The scripts make a **raw, still-scrambled sector image** of the disc and a copy of its CSS title
keys. Decryption happens later in the container (`dvdup ingest`), where libdvdcss reads the keys from
the copied cache instead of cracking them. Nothing needs administrator rights.

### What to install (once)

| Tool | Used for | Install |
|---|---|---|
| MSYS2 with UCRT64 `libdvdcss` and `libdvdread` | authenticating the drive and caching the title keys | `winget install --id MSYS2.MSYS2 -e`, then `C:\msys64\usr\bin\pacman.exe -S --noconfirm mingw-w64-ucrt-x86_64-libdvdcss mingw-w64-ucrt-x86_64-libdvdread` |
| Cygwin with GNU `ddrescue` | imaging the disc with a mapfile (`/dev/sr0` is the drive) | `winget install --id Cygwin.Cygwin -e`, then download `https://cygwin.com/setup-x86_64.exe` and run `setup-x86_64.exe -q --no-admin -R C:\cygwin64 -s https://mirrors.kernel.org/sourceware/cygwin/ -P ddrescue` |
| FFmpeg 8.0 (BtbN build) | pre-rip triage straight from the drive (the build includes libdvdcss) | `winget install --id BtbN.FFmpeg.GPL.8.0 -e` |
| uv | running the scripts' Python helpers (standard library only, Python 3.12) | `winget install --id astral-sh.uv -e`, then `uv python install 3.12` |

Then check that everything is found:

```powershell
.\scripts\windows\check_tools.ps1
```

It prints each tool with its version and exits 1 if one is missing, printing the install command for
it. Tools in other places can be pointed to with the environment variables `DVDUP_MSYS2_BIN` (default
`C:\msys64\ucrt64\bin`), `DVDUP_CYGWIN_BIN` (default `C:\cygwin64\bin`) and `DVDUP_FFMPEG_BIN`. When
`DVDUP_FFMPEG_BIN` is not set, ffmpeg is looked up on `PATH` and then in the winget package directory.

### Optional: triage a disc before ripping

```powershell
.\scripts\windows\triage_disc.ps1 -Drive F: -Root D:\ISOs
```

This reads the disc directly. It finds the longest title and measures two things:

- the MPEG-2 repeat-field flags over the first 10 minutes;
- ffmpeg's `idet` field-order detector over two 2-minute windows, at 25% and 60% of the title.

It then prints one line with a hint: `soft_telecine`, `progressive`, `hard_telecine-like`,
`interlaced-like` or `unclear`. It takes a few minutes per disc (about 4 minutes for a 2-hour film).
With `-Root`, it also appends a row to `<Root>\triage.csv`. The hint is for choosing which discs to
rip first. The pipeline's classifier makes the real decision later.

### Rip a disc

```powershell
.\scripts\windows\rip_disc.ps1 -Drive F: -Root D:\ISOs -Category Movies
.\scripts\windows\rip_disc.ps1 -Drive F: -Root D:\ISOs -Category "TV shows" -Name "Some Show S1D2"
```

`-Category` is required and accepts only `Movies` or `TV shows` (any other value is refused).

**Keep the disc in the drive, and the drive connected, from start to finish.** The drive stays
authenticated only until the media changes. If the disc is ejected, or a USB drive is unplugged,
between the key step and the imaging, the scrambled sectors stop reading.

What the script does:

1. It reads the volume label and the creation-date serial from the disc. The file stem is `-Name`,
   or else the volume label; either way it is cleaned to safe filename characters. Many discs carry
   a generic label (`DVD_VIDEO`, `DVDVIDEO`, `DVD`, `VIDEO_TS`, `DISC`). For those, the script stops
   before authenticating and asks for `-Name`, so two discs never share a stem.
2. It finds which Cygwin device (`/dev/sr0` to `/dev/sr3`) is this drive, by matching the label and
   the serial.
3. It authenticates the drive with libdvdcss and caches the title key of every VOB.
4. It then images the disc straight away with `ddrescue -b 2048 -n`. If anything was left unread, it
   authenticates again and runs `ddrescue -b 2048 -r3` on the same mapfile.
5. It checks the result. The mapfile must show zero bytes not tried, not trimmed, not scraped or bad.
   The image must be at least the size recorded in the disc's volume descriptor. Anything past that
   must be all zero: some drives report a few sectors more than the volume and return zeros there.
   The count goes in `.rip.json` as `trailing_zero_sectors`. The volume's last sector must not be
   all zero.
6. It copies the key cache into the archive set under the name libdvdcss uses for an image file, and
   writes `<stem>.rip.json`.

On failure, it exits 1 and names the gate that failed.

**If key authentication fails on a disc that otherwise looks fine,** look at the disc before
anything else. A smudge once produced CRC read errors over about 1,000 sectors, and the
authentication failed with them. Wipe the disc with a soft cloth, from the centre outwards, and
run the script again; it resumes from the mapfile. (More in
[troubleshooting.md](troubleshooting.md#ingest-css-authentication-fails-on-a-disc-that-looks-fine).)

Expected time: about 35 minutes for a dual-layer disc on a USB drive (about 3.9 MB/s).

#### A damaged disc with an unreadable band

A disc can be damaged inside (rot, or a layer coming apart) so that a whole band of sectors never
reads, however clean the surface. A full rescue of such a band can take days at several seconds
per failed read, and still not read it. `-AllowBadSectors` makes a partial image instead:

```powershell
.\scripts\windows\rip_disc.ps1 -Drive F: -Root D:\ISOs -Category "TV shows" -AllowBadSectors
```

With the switch:

- A failed title-key read is tolerated, with a warning, if each failed VOB is a later part
  (`VTS_nn_2.VOB` to `VTS_nn_9.VOB`) of a title set whose first part `VTS_nn_1.VOB` gave its key.
  The parts of a title set share one key. A failed menu VOB or first part still stops the script.
  `.rip.json` records the failed VOBs as `keys.failed_vobs`.
- Imaging is one quick pass, `ddrescue -b 2048 -n -N` (no scraping, no sweeping), with no `-r3`
  retry pass.
- If the only failed check is the unread bytes, the script still archives the keys, prints a
  summary of the unread bytes, the sector ranges and the VOBs they fall in, and exits 0. `.rip.json`
  says `"status": "incomplete"` and records `unrescued_bytes`, `unrescued_ranges` (inclusive
  2048-byte sector ranges) and `unrescued_vobs`. Any other failed check still exits 1.

Without the switch, nothing changes: such a disc stops at gate `css-auth`, and the message suggests
`-AllowBadSectors` when the switch would get past it.

The pipeline takes an incomplete image only with `dvdup ingest --allow-unrescued`, which refuses
the titles that touch the unread sectors and keeps the rest. Until that option is in a release,
`ingest` refuses an incomplete image. A replacement disc remains the only full fix.

#### The archive set

Each disc produces these files in `<Root>\<Category>\`:

| File | What it is |
|---|---|
| `<stem>.raw.iso` | the raw sector image, still CSS-scrambled; the archival master |
| `<stem>.map` | the ddrescue mapfile: which bytes were read |
| `<stem>.ddrescue-pass<N>.log` | ddrescue's console output for each run |
| `<stem>.dvdcss\<LABEL>-<serial>-0000000000\` | the title keys, named the way libdvdcss looks them up for an image file |
| `<stem>.dvdcss\original-cache-dir.txt` | the cache directory's name on the drive (which includes the disc key) |
| `<stem>.rip.json` | label, serial, sizes, ddrescue totals, drive model and firmware, tool versions, timings |

Running the script again on the same disc:

- **Interrupted rip:** it resumes. ddrescue continues from the mapfile.
- **Incomplete rip** (`"status": "incomplete"`, from `-AllowBadSectors`): it resumes too. With the
  switch, it makes another quick pass over what was never tried. Without it, it runs the full
  `-n` and then `-r3` on the same mapfile, for example on another drive that may read the band.
- **Finished rip:** `.rip.json` says `"status": "complete"`, and the script refuses to touch the set.
- **Another disc's files:** a `.raw.iso` with a different label or serial, or a `.raw.iso` without
  its `.map`, is refused.

The key copy never overwrites a file that differs from the one it would write.

A disc that is not CSS-scrambled has no title keys, so its set has no `<stem>.dvdcss` folder, and
`dvdup ingest` needs no `--css-keys` for it.

### Ingest the image into the container

The container can only see the work directory (`./work` by default, mounted at `/work`), so copy
the `.raw.iso` and the key-cache folder `<stem>.dvdcss\<LABEL>-<serial>-0000000000` somewhere under
it, for example `work\isos\`. Then, in a shell that has Bash and Docker (Git Bash, or WSL with
Docker Desktop's WSL integration):

```sh
export MSYS_NO_PATHCONV=1   # Git Bash only: stops it rewriting /work/... into a Windows path
scripts/dvdup.sh ingest /work/isos/<stem>.raw.iso \
    --css-keys /work/isos/<stem>.dvdcss/<LABEL>-<serial>-0000000000
```

If you also copy `<stem>.map` next to the `.raw.iso`, `ingest` checks it and fails if any byte was
never rescued.

The container decrypts the image with the copied keys, checks that no VOB sector is still
scrambled, and prints the disc id. `disc.json` records where the keys came from (`cache`,
`cracked` or `unscrambled`). Any `Error cracking` line from libdvdcss fails the stage. See
[usage.md](usage.md#ingest) for what the stage checks.

`--css-keys` is optional. Without it, libdvdcss works out the title keys from the image itself where
it can. The key cache exists for the discs where that fails: the keys were read from the drive
while it was authenticated, which is the more reliable source.

### When this route cannot finish a disc: MakeMKV

Some discs carry structural copy protection: dozens of titles, or 99 of them, and unreadable runs
inside the VOBs. For those, and for a damaged disc that more `ddrescue -r3` passes cannot finish,
use MakeMKV's backup mode. It writes a decrypted `VIDEO_TS` folder:

```powershell
& "C:\Program Files (x86)\MakeMKV\makemkvcon64.exe" backup --decrypt --cache=128 --noscan -r --progress=-same disc:0 D:\ISOs\Movies\<stem>.makemkv\
```

Then build an ISO from that folder with `genisoimage -dvd-video` (not in the runtime image; use
any machine that has it), or hand the folder straight to `dvdup ingest`, which accepts a
`VIDEO_TS` parent directory. Treat the result as *decrypted and IFO-guided, not
sector-faithful*. `rip_disc.ps1` prints this command when it fails
because unread blocks fall inside VOB files.
