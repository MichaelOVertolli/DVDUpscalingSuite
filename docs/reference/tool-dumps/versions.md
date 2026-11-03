# dvdup tool/API dump (plan dvd-pipeline_3f9c2e71, Unit 0 step 4)
# image: dvdup:dev (sha256:de76d83fa132)
# date: 2026-11-03
# command: dump.sh (versions block)

## Apt packages (dpkg-query)

| package | version |
|---|---|
| ffmpeg | 7:8.0.1-3ubuntu2 |
| x265 | 4.1-4 |
| mkvtoolnix | 97.0-1build1 |
| mediainfo | 26.01-1 |
| lsdvd | 0.21-2 |
| dvdbackup | 0.4.2-5build1 |
| gddrescue | 1.30-1 |
| libdvdread8t64 | 7.0.1-1 |
| libdvdnav4 | 7.0.0-2 |
| libdvdcss2 | 1.5.0-1~local |

## Tool --version first lines

```
ffmpeg version 8.0.1-3ubuntu2 Copyright (c) 2000-2025 the FFmpeg developers
x265 [info]: HEVC encoder version 4.1+1-1d117be
x265 [info]: build info [Linux][GCC 15.2.0][64 bit] 8bit+10bit+12bit
mkvmerge v97.0 ('You Don't Have A Clue') 64-bit
MediaInfoLib - v26.01
lsdvd 0.21 - GPL Copyright (c) 2002-2005, 2014 "Written" by Chris Phillips <acid_kewpie@users.sf.net>
dvdbackup 0.4.2
GNU ddrescue 1.30
Core R82
API R4.3
Python 3.12.15
libdvdcss: 	libdvdcss.so.2 (libc6,x86-64) => /usr/lib/x86_64-linux-gnu/libdvdcss.so.2
```

libdvd-pkg source tarball check (from the image's dvdcss build stage): libdvdcss_1.5.0.orig.tar.bz2
sha256 f204a9d8ac8a8414095d556373e5af9b95bb7cc72bf1467d936a48c961e8c474 (the .sha256 shipped in
libdvd-pkg 1.5.0-1-1; checked with sha256sum --check --strict in the Dockerfile).

## Python packages in /opt/venv

| distribution | version |
|---|---|
| annotated-doc | 0.0.5 |
| annotated-types | 0.8.0 |
| dvdup | 0.1.0 |
| jetpytools | 3.2.0 |
| Jinja2 | 3.1.6 |
| markdown-it-py | 4.2.0 |
| MarkupSafe | 3.0.4 |
| mdurl | 0.1.2 |
| numpy | 2.5.4 |
| psutil | 7.2.2 |
| pydantic | 2.14.2 |
| pydantic_core | 2.50.2 |
| Pygments | 2.21.0 |
| PyYAML | 6.0.3 |
| rich | 15.0.0 |
| shellingham | 1.5.4 |
| typer | 0.27.3 |
| typing-inspection | 0.4.4 |
| typing_extensions | 4.16.0 |
| VapourSynth | 82 |
| vapoursynth-akarin | 1.5.0 |
| vapoursynth-bestsource | 23 |
| vapoursynth-mvtools | 29 |
| vapoursynth-mvutensils | 9 |
| vapoursynth-resize2 | 0.5.1 |
| vapoursynth-vivtc | 2.0 |
| vapoursynth-vszip | 24.0.0 |
| vapoursynth-znedi3 | 3.3 |
| vapoursynth-zsmooth | 0.20.0 |
| vs-placebo | 2.0.4 |
| vsjetpack | 2.2.6 |

## VapourSynth plugins loaded by the core

| namespace | identifier | name |
|---|---|---|
| zsmooth | com.adub.zsmooth | Smoothing functions in Zig |
| vszip | com.julek.vszip | VapourSynth Zig Image Process |
| mv | com.nodame.mvtools | MVTools v29 |
| bs | com.vapoursynth.bestsource | Best Source 2 |
| mvu | com.vapoursynth.mvutensils | MVUtensils v9 |
| resize | com.vapoursynth.resize | VapourSynth Resize |
| std | com.vapoursynth.std | VapourSynth Core Functions |
| text | com.vapoursynth.text | VapourSynth Text |
| placebo | com.vs.placebo | libplacebo plugin for VapourSynth |
| resize2 | dev.setsugen.resize2 | Built-in VapourSynth resizer based on zimg with some modifications. |
| akarin | info.akarin.vsplugin | Akarin's Experimental Filters |
| vivtc | org.ivtc.v | VFM |
| znedi3 | xxx.abc.znedi3 | Neural network edge directed interpolation (3rd gen.) |
