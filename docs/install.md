# Installing dvdup

> Draft. Only the Windows section is written so far; building the image, device access on Linux
> and the `import` route follow with the rest of the documentation.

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

Expected time: about 35 minutes for a dual-layer disc on a USB drive (about 3.9 MB/s).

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
- **Finished rip:** `.rip.json` says `"status": "complete"`, and the script refuses to touch the set.
- **Another disc's files:** a `.raw.iso` with a different label or serial, or a `.raw.iso` without
  its `.map`, is refused.

The key copy never overwrites a file that differs from the one it would write.

### Ingest the image into the container

The container decrypts the image with the copied keys and checks that no VOB sector is still
scrambled:

```sh
dvdup ingest /path/to/<stem>.raw.iso --css-keys /path/to/<stem>.dvdcss/<LABEL>-<serial>-0000000000
```

The full ingest instructions come with the rest of the documentation.

### When this route cannot finish a disc: MakeMKV

Some discs carry structural copy protection: dozens of titles, or 99 of them, and unreadable runs
inside the VOBs. For those, and for a damaged disc that more `ddrescue -r3` passes cannot finish,
use MakeMKV's backup mode. It writes a decrypted `VIDEO_TS` folder:

```powershell
& "C:\Program Files (x86)\MakeMKV\makemkvcon64.exe" backup --decrypt --cache=128 --noscan -r --progress=-same disc:0 D:\ISOs\Movies\<stem>.makemkv\
```

Then build an ISO from it in the container with `genisoimage -dvd-video`. Treat that ISO as
*decrypted and IFO-guided, not sector-faithful*. `rip_disc.ps1` prints this command when it fails
because unread blocks fall inside VOB files.
