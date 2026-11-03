# vs-jetpack `QTempGaussMC` API mapping, the conditional-IVTC pattern, and two ingest facts

The short answer: vs-jetpack 2.2.6's `QTempGaussMC` has no presets. You build it with `QTempGaussMC(**stage_kwargs)` (or chained stage methods) and run it with `.deinterlace(clip)` for single or double rate, or `.bob(clip)` for double rate. The havsfunc `FPSDivisor=2` equivalent is `motion_blur(fps_divisor=2)` followed by `.deinterlace()`. Your conditional pattern also has an ordering bug: the `_Combed` substitution has to happen **before** `VDecimate`, not after it, or the frame indices stop lining up.

## TL;DR

- **API and mapping:** `QTempGaussMC()` only configures stages; the clip and field order go to `.deinterlace(clip, tff=None, return_graph=False)` or `.bob(clip, …)`. Your tutorial call maps to `QTempGaussMC().source_match(<TWICE_REFINED>).lossless(mode=LosslessMode.PRESHARPEN)`, run with `.bob(src)` for `FPSDivisor=1`, or with `.motion_blur(fps_divisor=2).deinterlace(src)` for `FPSDivisor=2`. `Preset`, `InputType` and `opencl` have no direct equivalents.
- **Conditional IVTC:** I found no vs-jetpack helper documented as "VFM + QTGMC fallback". Write it as the vivtc README does: `VFM` → `std.FrameEval` on `_Combed` (picking between the matched clip and a same-length QTGMC clip) → `VDecimate`. Better still, use `VDecimate(matched, clip2=fixed)` so QTGMC frames never influence which frames get dropped. Field order comes from `_FieldBased` unless `tff=` is passed, and both VFM and QTGMC read it, so set `std.SetFieldBased(src, 2)` once on the source.
- **Ingest:** BestSource's `rff=True` applies the repeat-field flags, which is what VFM needs. `exporttimestamps` cannot be combined with `rff`. Ubuntu 26.04 multiverse ships `libdvd-pkg 1.5.0-1`, which the Debian changelog for 1.5.0-1-1 says builds libdvdcss 1.5.0 ("Add checksum for libdvdcss_1.5.0.orig.tar.bz2 (Closes: #1116343)"). It downloads the tarball at configure time and checks it against a `.sha256` file shipped inside the package. libdvdread documents `DVDOpen()` as accepting "an image file", but the dvdbackup man page only documents `-i DEVICE`, so image input to dvdbackup is **inferred**, not documented.

## Key Findings

### Q1. Constructor and stage methods (vs-jetpack API docs `vsdeinterlace.qtgmc`, JET Encoding Guide "QTGMC")

**Verified in docs:**
- The constructor is `QTempGaussMC(**kwargs: Any)`. This matches your installed signature.
- Settings can go in two ways:
  - **Stage methods**, each of which returns `Self` so calls chain, e.g. `qtgmc.basic(tr=3, …)`.
  - **Constructor kwargs**, prefixed with the stage name, e.g. `QTempGaussMC(prefilter_tr=3, basic_tr=3, source_match_mode=…, final_thsad=192)`.
- **Prefix conflict:** the JET guide uses a single underscore (`motion_blur_fps_divisor=2`). The API docstring example reportedly uses a double underscore (`sharpen_limit__radius=1`). Check which one 2.2.6 accepts.
- Processing methods: `deinterlace(clip, tff=None, return_graph=False)`, `bob(clip, tff=None, return_graph=False)`, `repair(clip, tff=None, return_graph=False)`, `deshimmer(clip, return_graph=False)`.
- `QTGMCGraph.Mode` docs:
  - `BOB`: "`fps_divisor` is ignored".
  - `DEINTERLACE`: "`fps_divisor` is respected".
- The JET guide says: "By default, `deinterlace()` will perform double-rate deinterlacing … To perform single-rate deinterlacing, pass `fps_divisor=2` to the `motion_blur` stage."
- The older chain-ending `.process()` and `QTempGaussMC(clip, input_type, tff)` signature belong to the pre-2.x API (shown in the unofficial sgt0 mirror). They do not apply to 2.2.6.

**Stage method parameters** (names from the official API page's table of contents; defaults only where the docs showed them):

| Method | Keyword arguments (default if shown) |
|---|---|
| `prefilter` | `tr`, `sc_threshold`, `strength`, `limit`, `bias`, `mask_shimmer_args`, `range_expansion_args` |
| `analyze` | `vectors=None`, `preset=MVToolsPreset.HQ_SAD`, `force_tr=0`, `blksize=16`, `overlap=2`, `refine=1`, `thsad_recalc=None` (→ basic `thsad/2`), `thscd=(180, 38.5)` |
| `denoise` | `func`, `tr`, `mc_denoise`, `full_denoise`, `deint` (`NoiseDeintMode`), `stabilize`, `func_comp_args`, `stabilize_comp_args` |
| `basic` | `bobber`, `tr`, `thsad`, `thsad2`, `noise_restore`, `mask_args`, `degrain_args`, `mask_shimmer_args` |
| `source_match` | `iterations`, `similarity`, `bobber`, `tr`, `enhance`, `degrain_args` |
| `lossless` | `mode: LosslessMode = NONE`, `anti_comb: bool = True` |
| `sharpen` | `strength`, `offset`, `thin` |
| `back_blend` | `mode=BackBlendMode.BOTH`, `scale=2` |
| `sharpen_limit` | `mode`, `radius`, `clamp`, `comp_args` |
| `final` | `tr`, `thsad`, `thsad2`, `noise_restore`, `degrain_args`, `mask_shimmer_args` |
| `motion_blur` | `shutter_angle`, `fps_divisor`, `flow_blur_args`, `mask_args` |

**Docs conflict to check:** the JET guide calls `source_match(mode=QTempGaussMC.SourceMatchMode.BASIC)`, but the current API table of contents lists `iterations`, not `mode`. The internal builder field is `source_match_iterations`, and `SourceMatchMode` has NONE=0, BASIC=1, REFINED=2, TWICE_REFINED=3, which reads like an iteration count. Trust the installed `inspect.signature(QTempGaussMC.source_match)`.

**(a) True-interlaced title, bob to 59.94.** Names come from: `bs.VideoSource` (BestSource README), `std.SetFieldBased` (VapourSynth docs), and the enums and methods (vs-jetpack qtgmc API).

```python
from vstools import core                      # vs-jetpack JET guide ("from vstools import core")
from vsdeinterlace import QTempGaussMC         # vsdeinterlace.qtgmc

src = core.bs.VideoSource("title.mkv")        # rff default False (BestSource README)
src = core.std.SetFieldBased(src, 2)           # 2 = TFF (VapourSynth SetFieldBased docs)

qtgmc = (
    QTempGaussMC()
    .source_match(iterations=QTempGaussMC.SourceMatchMode.TWICE_REFINED)  # SourceMatch=3; kw name: verify (iterations vs mode)
    .lossless(mode=QTempGaussMC.LosslessMode.PRESHARPEN)                  # Lossless=2
)
bobbed = qtgmc.bob(src)                        # 2x frames; tff read from _FieldBased
```

**(b) Same frame count as the input (`FPSDivisor=2`).**

```python
qtgmc_sr = (
    QTempGaussMC()
    .source_match(iterations=QTempGaussMC.SourceMatchMode.TWICE_REFINED)
    .lossless(mode=QTempGaussMC.LosslessMode.PRESHARPEN)
    .motion_blur(fps_divisor=2)                # JET guide: single-rate = fps_divisor=2
)
single = qtgmc_sr.deinterlace(src)             # DEINTERLACE mode respects fps_divisor
assert single.num_frames == src.num_frames
```

Equivalent one-liner from the JET guide: `QTempGaussMC(motion_blur_fps_divisor=2).deinterlace(clip)`.

The vs-jetpack source rendered on the API page shows `if fps_divisor > 1: blurred = blurred[::fps_divisor]`. Single-rate output is therefore the **even** (first-field) frames of the bob. With TFF that means frames interpolated from the top field.

### Q2. havsfunc → QTempGaussMC mapping

Sources:
- [A] vs-jetpack API docs, `vsdeinterlace.qtgmc` (jaded-encoding-thaumaturgy.github.io/vs-jetpack/api/vsdeinterlace/qtgmc/).
- [B] JET Encoding Guide QTGMC page (…/JET-guide/master/filtering/situational/qtgmc/).
- [C] The havsfunc→jetpack mapping gist that [B] links (gist.github.com/Ichunjo/76c96f1130c9e9f972de956f40571e54). I could only read its header rows: `INIT | clip | Input`, `input_type | InputType`, `tff | TFF`. That gist was written in November 2025 against the older constructor, which still had `input_type`. It is stale for 2.2.6.
- [D] vs-jetpack API docs, `vsaa.deinterlacers`.

| havsfunc | QTempGaussMC (2.2.6) | Type / enum | Value equivalent to your havsfunc value | Source | Status |
|---|---|---|---|---|---|
| `Preset="Slower"/"Slow"/"Medium"/"Fast"` | **none** | n/a | No presets exist. Each havsfunc preset is a bundle of TR, EDI, search and sharpening settings that you would set per stage. Third-party converters exist; I don't reproduce them here. | [A] (no `preset` argument anywhere except `analyze(preset=MVToolsPreset…)`, which is a motion-search preset) | verified (absence) |
| `InputType=0` | Choice of method: `.deinterlace()` / `.bob()` | `QTGMCGraph.Mode.DEINTERLACE` / `BOB` | `InputType=0` → `.deinterlace()` or `.bob()`. (1 → `.deshimmer()`, 2/3 → `.repair()` are inferred.) | [A], [C] header (old `input_type`) | verified; [C] stale |
| `Lossless=2` | `lossless(mode=…)` | `QTempGaussMC.LosslessMode` | `LosslessMode.PRESHARPEN` ("Restore the original fields prior to sharpen… near-lossless fidelity… retains sharpness control"). `Lossless=1` → `POSTSMOOTH` ("true lossless output, given final noise_restore is not used"). | [A] | verified |
| `SourceMatch=3` | `source_match(iterations=…)` (guide shows `mode=`) | `QTempGaussMC.SourceMatchMode` | `SourceMatchMode.TWICE_REFINED` (=3) | [A], [B] | verified enum; kw name conflicting |
| `FPSDivisor=1` | default / `.bob()` | `motion_blur(fps_divisor=1)` | `.bob(clip)` or `.deinterlace(clip)` with the default | [A], [B] | verified |
| `FPSDivisor=2` | `motion_blur(fps_divisor=2)` + `.deinterlace()` | `int` | `fps_divisor=2`. It is ignored under `.bob()`. | [A], [B] | verified |
| `TFF=True` | `tff=` argument of `deinterlace`/`bob`/`repair`, or the `_FieldBased` prop | `FieldBasedLike \| bool \| None` | `tff=True`, or `SetFieldBased(clip, 2)` and leave `tff=None` | [A] (`FieldBased.from_param_or_video(tff, clip, True, func)`) | verified |
| `Sharpness` | `sharpen(strength=…)` | float (exact type unverified) | No documented numeric conversion; havsfunc scales Sharpness internally. Tune by eye. | [A] | verified name, value unspecified |
| `TR0` | `prefilter(tr=…)` | `int` | Same radius | [A], [C] (`PREFILTER | tr`) | verified name |
| `TR1` | `basic(tr=…)` | `int` | Same radius | [A] | verified name; inferred equivalence |
| `TR2` | `final(tr=…)` | `int` | Same radius. `final` only runs `mv.degrain` when `final_tr` is non-zero. | [A] | verified name; inferred equivalence |
| `EdiMode="znedi3"` (`"nnedi3"`) | `basic(bobber=NNEDI3(...))` (and `source_match(bobber=…)`) | `vsaa.NNEDI3` dataclass | `NNEDI3()`. Documented defaults: `nsize=0, nns=4, qual=2, etype=0, pscrn=4` | [A], [D] | verified |
| `opencl=True` | **no QTGMC argument** | n/a | No OpenCL equivalent. The vs-jetpack vsaa.deinterlacers API docs give `NNEDI3` a field `gpu: bool = False`, which "Enables the use of the Vulkan variant", so it is CPU by default and the GPU backend is Vulkan, not OpenCL. | [D] | verified |

### Q3. Field order — verified in docs

- `QTGMCGraph` sets `self.tff = FieldBased.from_param_or_video(tff, clip, True, func)`. The `tff` argument wins; otherwise the clip's `_FieldBased` prop is used ([A]).
- It raises `UnsupportedFieldBasedError` "If `clip` is `FieldBased.PROGRESSIVE` and `mode` is not `Mode.DESHIMMER`". A clip tagged progressive (0) will therefore fail in `.deinterlace()`/`.bob()`.
- vivtc README on `order`: "Normally the field order is obtained from the `_FieldBased` frame property. This parameter is only used for those frames where the `_FieldBased` property has an invalid value or doesn't exist." `field=2` means "same as the field order" (the default).
- VapourSynth reserved props: `_FieldBased` 0 = progressive, 1 = BFF, 2 = TFF. `std.SetFieldBased(clip, value)` "sets `_FieldBased` to *value* and deletes the `_Field` frame property."
- **Pipeline rule:** call `src = core.std.SetFieldBased(src, 2)` once, right after `bs.VideoSource`. Pass `order=1` to VFM as a fallback and leave QTGMC's `tff=None`. vivtc also warns that the deinterlacer and VFM must use the same reference field "to avoid jerkiness".
- **Inferred:** single-rate QTGMC keeps the first-field frames (`[::2]`), and VFM `field=2` on TFF matches from the top field, so the two agree.

### Q4. The conditional pattern

**Helper:** I found no vs-jetpack helper documented as "field-match and QTGMC only the `_Combed` frames".
- vsdeinterlace has an `ivtc` module.
- The JET guide imports `from vsdeinterlace import vfm, vdecimate`.
- I could not read those wrappers' signatures. Whether they accept a postprocess clip is **unverified**; check with `help(vsdeinterlace.vfm)`.

**Expression (built from the vivtc README and VapourSynth docs):** the vivtc README's own example runs `FrameEval` on the **VFM output, before `VDecimate`**. Your description ("IVTC the whole clip with VFM→VDecimate, then FrameEval") runs it after decimation. At that point the 23.976 clip's frame *n* no longer corresponds to QTGMC frame *n*, which is the same silent wrong-scene splice you were trying to avoid with `FPSDivisor=2`.

```python
import functools
from vstools import core
from vsdeinterlace import QTempGaussMC

src = core.bs.VideoSource("title.mkv", rff=True)              # BestSource README: apply RFF flags
src = core.std.SetFieldBased(src, 2)                           # VapourSynth SetFieldBased

matched = core.vivtc.VFM(src, order=1, field=2)               # vivtc README; sets _Combed, VFMMatch, ...
deint = (QTempGaussMC()
         .source_match(iterations=QTempGaussMC.SourceMatchMode.TWICE_REFINED)
         .lossless(mode=QTempGaussMC.LosslessMode.PRESHARPEN)
         .motion_blur(fps_divisor=2)
         .deinterlace(src))                                    # same length as src == matched
assert deint.num_frames == matched.num_frames and deint.format == matched.format

def pick(n, f, clip, deinterlaced):                            # vivtc README postprocess pattern
    return deinterlaced if f.props["_Combed"] > 0 else clip

fixed = core.std.FrameEval(matched,
                           functools.partial(pick, clip=matched, deinterlaced=deint),
                           prop_src=matched)
out = core.vivtc.VDecimate(matched, clip2=fixed)               # decide drops on clean VFM metrics, emit fixed frames
out = core.std.SetFieldBased(out, 0)
```

**How the pieces behave:**
- VFM "output will contain duplicated frames", so frame count is preserved.
- `_Combed` means "1 if VFM thinks the frame is combed".
- VDecimate's `clip2` "has the same purpose as VFM's *clip2* parameter": decisions are made on `clip`, output frames come from `clip2`. Decimating on `matched` keeps QTGMC's smoothed frames from shifting `dupthresh` decisions. This choice is **inferred** but follows the documented semantics.
- `FrameEval` needs every returned frame to match the base clip's format, which is why the snippet asserts equal formats.

### Q5. Frame count and determinism

- **Frame count (verified in docs):** only `motion_blur.fps_divisor > 1` under `.deinterlace()` changes the count (`blurred[::fps_divisor]`); `.bob()` doubles it. `REPAIR` "Drops half the fields to recreate an interlaced clip" internally, but its output count is unspecified, so verify it.
- **Randomness (verified in docs):** the only random source shown is `NoiseDeintMode.GENERATE`, which builds fresh noise with `Grainer.GAUSS`. It runs inside `QTGMCGraph.noise`, "Only available when using noise restoration." Keep `basic(noise_restore=0)` and `final(noise_restore=0)` (or confirm they are the defaults) and that code path never runs. Whether `Grainer.GAUSS` is seeded deterministically is unspecified.
- **GPU (inferred):** pin `NNEDI3(gpu=False)` (or whichever value you choose) explicitly, and don't use GPU decoding in BestSource (its `gpu` default is False). The rewrite has no `opencl` path of its own.
- **Inferred:** with noise restore off and CPU-only bobbers, the MVTools/NNEDI3/Expr path should be bit-identical across runs and thread counts. Confirm by hashing the `vspipe` y4m at `-t 1` and at your production thread count.

### Q6. Memory and threads

- **Verified (VapourSynth Python reference):**
  - `core.num_threads`: "Setting to a value less than one makes it default to the number of hardware threads."
  - `core.max_cache_size`: "Set the upper framebuffer cache size after which memory is aggressively freed. The value is in megabytes."
  - The C API `setThreadCount(0)` auto-detects.
- **Inferred from the qtgmc source:**
  - Memory grows with the analysis temporal radius. `QTGMCGraph.mv` uses `max(1, analyze_force_tr, denoise_tr, basic_tr, source_match_tr, sharpen_limit_radius (temporal modes), final_tr)` and refines down from `analyze_blksize` `refine` times (default 1).
  - High `final(tr)`, `basic(tr)`, temporal `sharpen_limit` and `SourceMatchMode.TWICE_REFINED` (extra bob and degrain passes) dominate.
- **Not found:** any vendor guidance on vspipe + x265 thread competition. Pick explicit `core.num_threads` and x265 `--pools`/`--frame-threads` values and measure.

### Q7. Resize and depth

- **Inferred:** vs-jetpack's `vskernels` provides zimg-backed `Spline36`/`Lanczos` kernels (module `vskernels.kernels.zimg.spline` is listed in the API nav), and `vstools.depth` handles bit-depth changes. I did not fetch their signatures.
- **Recommendation:** for an explicit, nothing-inferred chain, use the core resizer with every colorimetry argument stated: `core.resize.Spline36(clip, 1440, 1080, format=vs.YUV420P10, matrix_in_s="170m", matrix_s="170m", transfer_in_s="601", transfer_s="601", primaries_in_s="170m", primaries_s="170m", range_in_s="limited", range_s="limited", chromaloc_in_s="left", chromaloc_s="left", dither_type="error_diffusion")`. Do an intermediate 16-bit step only if you filter in between.
- Then stamp props with `std.SetFrameProps(_Matrix=6, _Transfer=6, _Primaries=6, _ColorRange=1, _ChromaLocation=0)`. VapourSynth documents `_Matrix`/`_Transfer` as "as specified in ITU-T H.273".
- The vskernels equivalents and `vstools.initialize_clip`/`finalize_clip` defaults are **unverified**.

### Q8. BestSource `rff`

**Verified (BestSource 23 README):**
- "*rff*: Apply RFF flags to the video. If the video doesn't have or use RFF flags the output is unchanged compare to when the option is disabled. Cannot be combined with *fpsnum*."
- The default is `rff = False`.
- "*timecodes*: Writes a timecode v2 file with all frame times."
- "*exporttimestamps*: Returns an additional array of all frame *timestamps* and its timebase in *timebasenum* and *timebaseden*… Cannot be combined with *rff* and *fpsnum* modes."

**Inferred:**
- On a soft-telecined stream, `rff=True` yields 29.97 field-interleaved frames (two of every five combed, which VFM then matches). `rff=False` yields the coded 23.976 progressive frames.
- On mixed soft and hard streams, `rff=False` produces unequal frame durations (VFR), so use `rff=True` for a CFR VFM pipeline.
- Whether `_FieldBased` and `_DurationNum/_DurationDen` are set per frame is **not documented**. Read `get_frame(n).props` on both settings.

### Q9. `dvdbackup -M -i disc.iso -n LABEL -o DIR`

- **Verified (dvdbackup man page, Debian/Ubuntu):**
  - `-i DEVICE, --input=DEVICE` is "where DEVICE is your DVD device"; image files are not mentioned.
  - `-n NAME` is "(optional) set the title - useful if autodetection fails".
  - "If it happens to have a generic title dvdbackup will exit with a return value of 2", which is the "on title name error" exit code.
- **Verified (libdvdread `dvd_reader.h`):** `DVDOpen` "Opens a block device of a DVD-ROM file, or an image file, or a directory". For non-device paths the header says "we hope that the image is decrypted", meaning no drive CSS authentication is done.
- **Inferred:**
  - dvdbackup passes `-i` straight to `DVDOpen`, so an ISO path works without a loop mount.
  - Reading a regular file needs only file read permission, not the `disk`/`cdrom` group.
  - libdvdcss title-key cracking on an image file (no drive authentication) is possible but undocumented here. Failures show up as scrambled VOBs or key errors.
  - Always pass `-n` for deterministic output paths.

### Q10. libdvdcss in a Dockerfile

- **Versions:**
  - Repology lists Ubuntu 26.04 `resolute/multiverse` → `libdvd-pkg 1.5.0-1` (25.10 is also 1.5.0-1; 24.04 is 1.4.3-1).
  - VideoLAN's libdvdcss page currently says "The latest version of libdvdcss is **1.6.0**". An older mirror of that text says 1.4.3, which is a conflict; the VideoLAN page is newer. FreeBSD FreshPorts independently confirms it: multimedia/libdvdcss is at 1.6.0 (last updated 2026-10-12), with 1.5.0 still on the quarterly branch.
  - libdvd-pkg 1.5.0-1 builds libdvdcss 1.5.0, not 1.6.0. The Debian changelog for libdvd-pkg 1.5.0-1-1 (Fabian Greffrath, 2 Oct 2025) says "Add checksum for libdvdcss_1.5.0.orig.tar.bz2 (Closes: #1116343)" and "libdvdcss: Add Build-Depends on meson". Bug #1116343 reads "libdvdcss 1.5.0 is out". I read this from a Launchpad search snippet; the page itself wouldn't load. Still confirm with `ls /usr/share/libdvd-pkg/`.
- **Verified (libdvd-pkg 1.4.3-1-1 `debian/b-i_libdvdcss.sh`):**
  - It downloads via `/usr/share/libdvd-pkg/debian/rules get-orig-source` and runs `sha256sum --check --strict /usr/share/${PKGI}/*_${VER}.orig.tar.*.sha256`.
  - It postpones if the dpkg database is locked: "Building and installation of package(s) … postponed till after next APT operation."
- **Inferred:** in a Dockerfile, run `apt-get install -y libdvd-pkg` with `DEBIAN_FRONTEND=noninteractive` in one `RUN`, then `dpkg-reconfigure -f noninteractive libdvd-pkg` in the next `RUN` once the lock is released. The build needs network access and build-essential. Preseed the debconf answer (check the key name with `debconf-show libdvd-pkg`).
- **Direct build:**
  - The published sha256 for `libdvdcss-1.4.3.tar.bz2` is `3d21dfeac79d4ba6e45253b149de660da37fffb55b94f52ed2d30d1848823535` (get.videolan.org/libdvdcss/1.4.3/).
  - For 1.5.0, VideoLAN's directory has only `libdvdcss-1.5.0.tar.xz` (no `.tar.bz2`). get.videolan.org publishes "SHA-256 checksum: 529463e4d1befef82e5c6e470db7661a2db0343e092a2fb0d6c037cab8a5c399" for it.
  - A FreeBSD FreshPorts distinfo snippet lists a separate `libdvdcss-1.5.0.tar.bz2` with SHA256 `f204a9d8ac8a8414095d556373e5af9b95bb7cc72bf1467d936a48c961e8c474`, probably the code.videolan.org archive.
  - I found no checksum for 1.6.0.

## Recommendations

1. Move the `FrameEval` substitution before decimation and use `VDecimate(matched, clip2=fixed)`. Assert equal `num_frames` and `format` at graph-build time.
2. Tag field order once with `SetFieldBased(src, 2)`, never pass a progressive-tagged clip to QTGMC, and keep `VFM(order=1, field=2)`.
3. For hashable output: set `noise_restore=0` in `basic`/`final`, pin the bobber explicitly (`NNEDI3(..., gpu=False)`), don't use BestSource `gpu`, and pin `core.num_threads`.
4. Treat `Preset="Slower"` as unreproducible: either accept vs-jetpack defaults plus your explicit TR settings, or tune them yourself.
5. Use `bs.VideoSource(..., rff=True)` for VFM paths and don't request `exporttimestamps` together with it.

## Caveats — verify on the installed package

- `inspect.signature` of every stage method, especially `source_match` (`iterations` vs `mode`), plus the defaults for `basic.tr`, `final.tr`, `basic.bobber`, `sharpen.strength`, `noise_restore`, and `motion_blur.fps_divisor`.
- Constructor kwarg prefix: `motion_blur_fps_divisor` vs `motion_blur__fps_divisor`.
- `vsdeinterlace.vfm`/`vdecimate` signatures, and whether any postprocess argument exists.
- The `NNEDI3.gpu` default, and whether `Grainer.GAUSS` is seeded.
- Whether VFM rewrites `_FieldBased` on its output (this decides whether you need `SetFieldBased(0)` before decimation).
- BestSource frame props (`_FieldBased`, `_DurationNum/Den`) with `rff=True`/`False`.
- dvdbackup on an ISO with and without libdvdcss present, and the exit codes.
- The libdvdcss version and sha256 shipped in `/usr/share/libdvd-pkg/` on 26.04.