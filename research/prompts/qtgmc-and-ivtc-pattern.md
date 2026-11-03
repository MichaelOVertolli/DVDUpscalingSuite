# Research prompt: vs-jetpack `QTempGaussMC` API mapping, the conditional-IVTC pattern, and two ingest facts

## Background

I am building a non-AI DVD → 1080p restoration pipeline (Python CLI in a pinned Ubuntu 26.04 container). The deinterlacer is **vs-jetpack 2.2.6**'s `vsdeinterlace.QTempGaussMC`, a rewrite of havsfunc's QTGMC with a different API. Field matching and decimation use **vivtc 2.0** (`vivtc.VFM`, `vivtc.VDecimate`); the source filter is **bestsource 23** (`bs.VideoSource`, which has an `rff` option). VapourSynth is the PyPI wheel **R82**. Python 3.12.

Verified facts you can rely on (2026-11-02, from the installed packages):

- `vsdeinterlace.QTempGaussMC` is a **class** whose `__init__` is `(self, **kwargs)`. Its public members are the enums `BackBlendMode`, `LosslessMode`, `NoiseDeintMode`, `NoiseProcessMode`, `SearchPostProcess`, `SharpenLimitMode`, `SharpenMode`, `SourceMatchMode` and the stage methods `prefilter`, `analyze`, `denoise`, `basic`, `source_match`, `lossless`, `sharpen`, `back_blend`, `sharpen_limit`, `motion_blur`, `final`, `deinterlace`, `bob` (plus attributes `repair`, `deshimmer`, `sharpen_strength`, `sharpen_limit_radius`, `source_match_bobber`).
- `vivtc.VFM` signature: `clip:vnode;order:int;field:int:opt;mode:int:opt;mchroma:int:opt;cthresh:int:opt;mi:int:opt;chroma:int:opt;blockx:int:opt;blocky:int:opt;y0:int:opt;y1:int:opt;scthresh:float:opt;micmatch:int:opt;micout:int:opt;clip2:vnode:opt;`
- `vivtc.VDecimate` signature: `clip:vnode;cycle:int:opt;chroma:int:opt;dupthresh:float:opt;scthresh:float:opt;blockx:int:opt;blocky:int:opt;clip2:vnode:opt;ovr:data:opt;dryrun:int:opt;`. With `dryrun=True` it sets the frame props `VDecimateDrop`, `VDecimateMaxBlockDiff`, `VDecimateTotalDiff` without dropping frames. `VFM` sets `_Combed`, `VFMMatch`, `VFMMics`, `VFMSceneChange`, `VFMPlaneStats*`.
- `bs.VideoSource` has `rff:int:opt`, `timecodes:data:opt`, `exporttimestamps:int:opt`.

The tutorial-era havsfunc call the pipeline is replacing is, in havsfunc names:
`QTGMC(clip, Preset="Slower", InputType=0, Lossless=2, SourceMatch=3, FPSDivisor=1|2, TFF=True)`, and the conditional pattern is: IVTC the whole clip with `VFM`→`VDecimate`, then `std.FrameEval` on the `_Combed` prop to substitute the QTGMC output for still-combed frames. For that substitution the QTGMC branch must have the **same frame count** as the field-matched clip (havsfunc `FPSDivisor=2`); with `FPSDivisor=1` it bobs to double rate and `FrameEval` silently splices in the wrong scene.

## Constraints

- Use **primary sources only**: the vs-jetpack documentation site and repository docs (including its havsfunc → QTempGaussMC parameter mapping table), the VapourSynth docs, the vivtc and bestsource READMEs, the libdvdread/libdvdcss/dvdbackup documentation and man pages. Do **not** reproduce or paraphrase code from third-party *applications* that use these libraries (forum scripts, other people's pipelines); vendor docs and the library's own docstrings are fine, and quoting a vendor docstring is fine.
- Where the docs and the installed signatures above disagree, say so explicitly; the installed package wins.
- Give exact names (method names, enum members, keyword names, default values) and cite where each came from.

## Research questions

1. **The constructor and the stage methods.** What keyword arguments does `QTempGaussMC(...)` accept, and what does each stage method (`prefilter`, `analyze`, `denoise`, `basic`, `source_match`, `lossless`, `sharpen`, `back_blend`, `sharpen_limit`, `motion_blur`, `final`, `deinterlace`, `bob`) take? Is the intended usage a method chain ending in `.deinterlace()` (or `.bob()`)? What does a minimal complete call look like for (a) a true-interlaced clip at field rate (bob to 59.94) and (b) a same-frame-count deinterlace (the `FPSDivisor=2` equivalent)?
2. **havsfunc → QTempGaussMC mapping** for exactly these havsfunc names: `Preset` (`"Slower"`, `"Slow"`, `"Medium"`, `"Fast"` — does the rewrite have presets at all, or is each preset a set of stage settings?), `InputType=0`, `Lossless=2`, `SourceMatch=3`, `FPSDivisor=1` vs `2`, `TFF` / field order, `Sharpness`, `TR0/TR1/TR2`, `EdiMode` (`znedi3`), `opencl`. For each: the new name, its type/enum, and the value equivalent to the havsfunc value. Where there is no equivalent, say so.
3. **Field order.** How does `QTempGaussMC` learn the field order — from the `_FieldBased` frame prop, from an argument, or both? What must the pipeline set on the source clip (e.g. `std.SetFieldBased`) so that both `VFM(order=…)` and QTempGaussMC agree?
4. **The conditional pattern in vs-jetpack terms.** Does vs-jetpack (vsdeinterlace, vstools, or vsjetpack generally) already provide a helper for "field-match, then deinterlace only the frames still marked `_Combed`" (an IVTC/"VFM + QTGMC fallback" function)? If yes: its name, signature and semantics (does it keep frame count; does it decimate; what prop does it read). If no: the recommended way to express it with `std.FrameEval` or `std.ModifyFrame` plus the `_Combed` prop, and any vs-jetpack utilities for frame-prop based selection.
5. **Frame-count and threading safety.** Does `QTempGaussMC` change the frame count in any mode other than bob? Are there settings that make its output non-deterministic across runs or thread counts (random grain, OpenCL paths)? Which settings must be fixed to keep the filtered stream bit-identical between runs on the same machine (the pipeline hashes the `vspipe` y4m stream)?
6. **Memory and threads.** Which `core` settings (`core.num_threads`, `core.max_cache_size`) and which QTempGaussMC settings dominate memory at the higher-quality settings? Any documented guidance on `vspipe` + x265 thread competition?
7. **Resize and depth in vs-jetpack terms.** For "convert to 16-bit, resize 720×480 → 1440×1080 or 1920×1080 with Spline36 or Lanczos, dither back to 10-bit, keep BT.601 tagging" — what are the recommended vs-jetpack calls (`vskernels`? `vstools.depth`? `resize2`?) and how is chroma location / matrix declared so nothing is inferred?
8. **BestSource `rff` semantics.** With `rff=True` does `bs.VideoSource` output 29.97 frames with repeat flags applied (i.e. duplicated frames), and with `rff=False` the coded 23.976 frames for a soft-telecined stream? Does it set `_FieldBased` / `_DurationNum` props accordingly? What do `timecodes` and `exporttimestamps` give, and is the clip CFR either way?
9. **`dvdbackup` on an ISO file.** Can `dvdbackup -M -i disc.iso -n LABEL -o DIR` read an **ISO image file** directly (libdvdread opening an image, libdvdcss title-key cracking on a file) without a loop mount and without the `disk` group? What are the documented requirements and failure modes? Is `-n` required for image input?
10. **libdvdcss in a Dockerfile.** On Ubuntu 26.04, does `libdvd-pkg` 1.5.0 install unattended (`DEBIAN_FRONTEND=noninteractive`, then `dpkg-reconfigure libdvd-pkg`), and which libdvdcss version and source URL/sha256 does it fetch? Alternatively, the current libdvdcss release tarball URL and published sha256 for building it directly.

## Desired output

`research/results/qtgmc-and-ivtc-pattern_results.md` with:

- A table for Q2 (havsfunc name → QTempGaussMC name/enum/value, with source link).
- For Q1 and Q4: the exact calls as short VapourSynth snippets built only from vendor documentation (not from third-party scripts), each annotated with where every name came from.
- Plain answers for Q3, Q5–Q10 with citations, each marked **verified in docs** or **inferred** (and from what).
- A short list of anything the docs leave unspecified that I should verify by running the installed package.
