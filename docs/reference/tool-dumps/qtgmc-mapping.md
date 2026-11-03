# havsfunc QTGMC → vs-jetpack `QTempGaussMC` mapping (installed 2.2.6)

- **Image:** `dvdup:dev`, built from this repo's `Dockerfile` (the hash-pinned `requirements/vapoursynth.txt`).
- **Date:** 2026-11-03.
- **Source:** plan `dvd-pipeline_3f9c2e71`, D14 = A. The mapping is transcribed from `research/results/qtgmc-and-ivtc-pattern_results.md` and corrected against the dumps in this directory.
- **Commands:** the dump files' headers give the command that produced each one. `dump.sh` regenerates all of them.
- **Ground rule:** where the research and the dumps disagree, the dump wins. Each correction below names the dump line that settles it. A name that is in neither the dumps nor the installed `help()` is not used.

## 1. Construction and processing

| What | Installed API (2.2.6) | Dump line |
|---|---|---|
| Constructor | `QTempGaussMC(**kwargs: Any)` only configures stages. | `qtgmc.txt`: `class signature: QTempGaussMC(**kwargs: Any) -> None` |
| Stage configuration | Chain the stage methods, each returning `Self`: `QTempGaussMC().basic(...).source_match(...)...`. The recipe's `plan.deinterlace` is rendered this way. | `qtgmc.txt` § Stage (builder) methods, each `-> Self` |
| Constructor-kwarg prefix | A **single** underscore works: `QTempGaussMC(motion_blur_fps_divisor=2)`. A double underscore raises `TypeError`. The template uses chained calls anyway. | `qtgmc-kwarg-prefix.txt`: `motion_blur_fps_divisor=2 -> accepted; output num_frames = 10 (input 10)` and `motion_blur__fps_divisor=2 -> TypeError: QTempGaussMC.motion_blur() got an unexpected keyword argument '_fps_divisor'` |
| Double-rate deinterlace | `.deinterlace(clip, tff=None)` is double rate by default. | `qtgmc-kwarg-prefix.txt`: `QTempGaussMC().deinterlace(clip) (default) -> num_frames = 20` (input 10) |
| Bob | `.bob(clip, tff=None)` always doubles the rate and ignores `fps_divisor`. | `qtgmc-kwarg-prefix.txt`: `QTempGaussMC().motion_blur(fps_divisor=2).bob(clip) -> num_frames = 20` |
| Processing signatures | `deinterlace(self, clip, tff=None)` and `bob(self, clip, tff=None)`. There is **no `return_graph`** parameter; the research listed one. | `qtgmc.txt`: `### QTempGaussMC.deinterlace(self, clip: vapoursynth.VideoNode, tff: FieldBasedLike \| bool \| None = None) -> vapoursynth.VideoNode` |
| Progressive-tagged input | Raises `UnsupportedFieldBasedError`. | `qtgmc-kwarg-prefix.txt`: `deinterlace on a _FieldBased=0 clip -> UnsupportedFieldBasedError: (QTempGaussMC().deinterlace) This method is incompatible with progressive video!` |

**The `FPSDivisor=2` equivalent, stated explicitly:** `QTempGaussMC()<stage calls>.motion_blur(fps_divisor=2).deinterlace(src)`. It outputs the **same frame count as `src`**.
- `qtgmc-kwarg-prefix.txt`: `QTempGaussMC().motion_blur(fps_divisor=2).deinterlace(clip) -> num_frames = 10` (input 10).
- `tier2-determinism.txt`: `part=deint` outputs 90 frames from the 90-frame source.

This is what the `ivtc`/`hybrid` `FrameEval` substitution relies on.

## 2. Parameter mapping

| havsfunc | `QTempGaussMC` 2.2.6 | Value used by dvdup v1 | Dump line / status |
|---|---|---|---|
| `Preset="Slower"` | **none** (no presets) | not reproducible; per-stage settings instead | `qtgmc.txt`: no `preset` parameter except `analyze(preset=<MVToolsPreset>)`, which is a motion-search preset. Verified absence. |
| `InputType=0` | choice of `.deinterlace()` / `.bob()` | `.motion_blur(fps_divisor=2).deinterlace(src)` (ivtc/hybrid), `.bob(src)` (bob) | `qtgmc.txt` § Processing methods |
| `SourceMatch=3` | `source_match(mode=SourceMatchMode.TWICE_REFINED)` | `mode=TWICE_REFINED` | **Correction:** the kwarg is **`mode`**, not `iterations`. `qtgmc.txt`: `### QTempGaussMC.source_match(self, *, tr: int = 1, bobber: BobberLike \| None = None, mode: ...SourceMatchMode = <SourceMatchMode.NONE: 0>, similarity: float = 0.5, enhance: float = 0.5, degrain_args: ...)`. The enum is `NONE = 0, BASIC = 1, REFINED = 2, TWICE_REFINED = 3`. |
| `Lossless=2` | `lossless(mode=LosslessMode.PRESHARPEN)` | `mode=PRESHARPEN` | `qtgmc.txt`: `LosslessMode`: `NONE = 0, PRESHARPEN = 1, POSTSMOOTH = 2`. **The enum integers are not havsfunc's integers:** havsfunc `Lossless=2` ("before resharpening") is `PRESHARPEN` = 1 here, and havsfunc `Lossless=1` is `POSTSMOOTH` = 2. The recipe therefore stores **enum names, never integers**. The member semantics come from the research ([A], API docs); the installed members carry only the class docstring ("When to put exact source fields into result & clean any artifacts."). |
| `FPSDivisor=1` | default (`motion_blur(fps_divisor=1)`) | `.bob(src)` for `bob` | `qtgmc.txt`: `motion_blur(self, *, shutter_angle: tuple[float, float] = (180, 180), fps_divisor: int = 1, ...)` |
| `FPSDivisor=2` | `motion_blur(fps_divisor=2)` + `.deinterlace()` | ivtc/hybrid | see §1 |
| `TFF=True` | `tff=` on `deinterlace`/`bob`, or the `_FieldBased` prop (`tff=None` infers it from the clip) | `std.SetFieldBased(src, 2)` once, `tff` left `None` | `qtgmc.txt`: `tff: Field order (top-field-first). If None, inferred from the clip. Defaults to None.` |
| `Sharpness` | `sharpen(strength=...)` | not set (default) | `qtgmc.txt`: `sharpen(self, *, mode: ...SharpenMode = <SharpenMode.UNSHARP_MINMAX: 1>, strength: float \| None = None, clamp: ... = 1, thin: float = 0)`, and *"strength: Sharpening strength. Defaults to 1 for SourceMatchMode.NONE or 0 otherwise."* So with `TWICE_REFINED` the default sharpening is **0**. **Correction:** there is no `offset` kwarg; the parameters are `mode`, `strength`, `clamp`, `thin`. |
| `TR0` | `prefilter(tr=...)` | default (2) | `qtgmc.txt`: `prefilter(self, *, tr: int = 2, sc_threshold: float = 0.1, postprocess: ...SearchPostProcess = <SearchPostProcess.GAUSSBLUR_EDGESOFTEN: 1>, ...)` |
| `TR1` | `basic(tr=...)` | default (2) | `qtgmc.txt`: `basic(self, *, tr: int = 2, thsad: int \| tuple[int, int] = 640, ...)`. **Correction:** there is no `thsad2`; `thsad` takes an int or a 2-tuple. |
| `TR2` | `final(tr=...)` | default (1) | `qtgmc.txt`: `final(self, *, tr: int = 1, thsad: int \| tuple[int, int] = 256, noise_restore: float = 0, ...)`. **Correction:** there is no `thsad2`. |
| `EdiMode="nnedi3"` | `basic(bobber=NNEDI3(...))`; `source_match(bobber=...)` | see the open point in §4 | `qtgmc.txt`: basic default `bobber = NNEDI3(tff=None, double_rate=True, transpose_first=False, scaler=<...Catrom>, noshift=False, nsize=1, nns=4, qual=2, etype=0, pscrn=4, gpu=False, opencl=MISSING)`. The `source_match` docstring says *"bobber: ... Defaults to the basic bobber."* |
| `opencl=True` | none | `gpu=False` | `vsaa-nnedi3.txt`: `vsaa.NNEDI3(nsize: 'int' = 0, nns: 'int' = 4, qual: 'int' = 2, etype: 'int' = 0, pscrn: 'int' = 4, gpu: 'bool' = False, opencl: 'Never' = MISSING, ...)` |
| `NoiseRestore`/`GrainRestore` | `basic(noise_restore=...)`, `final(noise_restore=...)` | 0 / 0 (also the defaults) | `qtgmc.txt`: `noise_restore: float = 0` on both `basic` and `final` |

The research's stage-method table needs further corrections:
- `denoise` takes `tr, func, mode (NoiseProcessMode, default IDENTIFY), deint (NoiseDeintMode, default GENERATE), mc_denoise, stabilize, func_comp_args, stabilize_comp_args`. There is no `full_denoise`.
- `back_blend` takes `mode (default PRELIMIT), sigma (default 1.4)`. The research had `mode=BOTH, scale=2`.
- `motion_blur` takes `blur_args`, not `flow_blur_args`.
- `prefilter` also takes `postprocess`.

`qtgmc.txt` has every signature verbatim.

## 3. The research caveats ("verify on the installed package"), each answered

1. **`inspect.signature` of every stage method, and the defaults.**
   - `source_match` takes **`mode`**.
   - Defaults: `basic.tr = 2`, `final.tr = 1`, and `basic.bobber = NNEDI3(nsize=1, nns=4, qual=2, etype=0, pscrn=4, gpu=False, …)`.
   - `sharpen.strength = None`, which means 1 if `SourceMatchMode.NONE`, else 0.
   - `noise_restore = 0` on both `basic` and `final`, and `motion_blur.fps_divisor = 1`.
   - Source: the `qtgmc.txt` lines quoted in §2.
2. **Constructor kwarg prefix.** It is the single underscore (`motion_blur_fps_divisor`); the double underscore raises `TypeError`. Source: `qtgmc-kwarg-prefix.txt`, §1.
3. **`vsdeinterlace.vfm` / `vdecimate` signatures, and a postprocess argument.**
   - The `vfm` wrapper **has** `postprocess` and `clip2`. `vsdeinterlace-ivtc.txt`: `## vsdeinterlace.vfm(clip, tff=None, field=2, mode=<VFMMode.TWO_WAY_MATCH_THIRD_COMBED: 1>, mchroma=True, cthresh=9, mi=80, chroma=True, block=16, y=(16, 16), scthresh=12, micmatch=1, micout=False, clip2=None, postprocess: 'vs.VideoNode | VSFunctionNoArgs | None' = None)`.
   - `vdecimate` has `clip2` and `dryrun`. `vsdeinterlace-ivtc.txt`: `## vsdeinterlace.vdecimate(clip, cycle=5, chroma=True, dupthresh=1.1, scthresh=15, block=16, clip2=None, ovr=None, dryrun=False)`.
   - The plan's graph keeps the core plugin calls (`core.vivtc.VFM`, `core.vivtc.VDecimate`), whose signatures are in `vs-plugin-signatures.txt`. Note that `core.vivtc.VFM` takes a **required** `order:int`: `clip:vnode;order:int;field:int:opt;...;clip2:vnode:opt;`.
   - The wrappers are an alternative, not a design change.
4. **`NNEDI3.gpu` default, and whether `Grainer.GAUSS` is seeded.**
   - The `gpu` default is `False`, per `vsaa-nnedi3.txt` above.
   - The seeding is **not answerable from the installed docs**, and it does not matter for v1. The `GENERATE` noise path is used only for noise restoration, and dvdup pins `noise_restore = 0` on `basic` and `final`.
   - `tier2-determinism.txt` confirms that no random path ran: four identical hashes per graph, at 1 and 4 threads.
5. **Does VFM rewrite `_FieldBased`?** **Yes, to 0.**
   - `vs-props.txt`: the input `SetFieldBased(bs.VideoSource(hard, rff=True), 2)` has `_FieldBased=2`, and the output of `vivtc.VFM(src, order=1, field=2)` has `_FieldBased=0` on every dumped frame.
   - So no `SetFieldBased(0)` is needed before `VDecimate`, and the final `SetFieldBased(out, 0)` is a harmless restatement.
   - QTempGaussMC must be fed `src` (tagged 2), never `matched` (tagged 0, which raises per §1). This is exactly the Design's graph.
6. **BestSource frame props with `rff=True`/`False`.** Source: `vs-props.txt`.
   - **MKV muxed by ffmpeg (hard telecine):**
     - `_FieldBased=2`, `TopFieldFirst=1`, `RepeatField=0`, and `_DurationNum/_DurationDen` are present per frame (e.g. `33/1000`, `17/500`).
     - Both `rff` settings give 90 frames at 30000/1001.
   - **MKV muxed by mkvmerge (soft telecine, 72 coded frames with 3:2 RFF flags):**
     - There is **no `_FieldBased` and no `_DurationNum/_DurationDen`**. `TopFieldFirst` alternates per frame.
     - `rff=True` gives `num_frames=90 fps=30000/1001`.
     - `rff=False` gives `num_frames=72 fps=30000/1001`. That is the coded frames, but **the clip's `fps` is still reported as 30000/1001**, not 24000/1001.
   - Consequences:
     - `std.SetFieldBased` from `cadence.field_order` is mandatory, because the source may carry no `_FieldBased`.
     - The output rate must come from the recipe (`--fps` for x265), never from the `rff=False` clip's `fps`.
     - Whether real DVD rips behave like the mkvmerge clip is an M0 check (D7, Unit 1).
7. **dvdbackup on an ISO, with and without libdvdcss, and its exit codes.** Not answerable without a disc. Deferred to M0 (Unit 1) by D14 ("Still inferred, verified in M0").
8. **The libdvdcss version and sha256 shipped in `/usr/share/libdvd-pkg/` on 26.04.**
   - libdvd-pkg `1.5.0-1-1` builds `libdvdcss2 1.5.0-1~local`.
   - Its shipped checksum file `libdvdcss_1.5.0.orig.tar.bz2.sha256` reads `f204a9d8ac8a8414095d556373e5af9b95bb7cc72bf1467d936a48c961e8c474`. That is the code.videolan.org `.tar.bz2` the research found in FreeBSD's distinfo, not the get.videolan.org `.tar.xz` (`529463e4…`).
   - The unattended build worked: debconf preseed, `apt-get install`, then `dpkg-reconfigure -f noninteractive libdvd-pkg` in the next `RUN`. So the direct-tarball fallback is not used.
   - Source: `versions.md`, and the `Dockerfile` comment.

## 4. Open point for Unit 2 (not decided here)

Spelling the bobber out as `NNEDI3(gpu=False)` is **not** the same as QTempGaussMC's default bobber:
- `vsaa.NNEDI3()` defaults to `nsize=0`.
- QTGMC's `basic` default is `NNEDI3(nsize=1, …, gpu=False)`.

So the plan's "`NNEDI3(gpu=False)` stated explicitly" changes `nsize` from 1 to 0. `tier2_ivtc.vpy` uses the plan's literal `NNEDI3(gpu=False)`, and its hashes are stable. The choice of recipe default (keep `nsize=1` explicitly, or the literal) is raised in the Unit 0 report.

## 5. The conditional-IVTC graph (research Q4), as run

`tier2_ivtc.vpy` is the hand-written `ivtc` graph of Design → Stage 5:
1. `bs.VideoSource(rff=True)`
2. `SetFieldBased(2)`
3. `vivtc.VFM(order=1, field=2)`
4. QTempGaussMC with `basic(bobber=NNEDI3(gpu=False), noise_restore=0)`, `source_match(mode=TWICE_REFINED, bobber=NNEDI3(gpu=False))`, `lossless(mode=PRESHARPEN)`, `final(noise_restore=0)` and `motion_blur(fps_divisor=2)`, then `.deinterlace(src)`
5. the frame-count-and-format assert
6. `std.FrameEval(matched, pick on _Combed, prop_src=matched)`
7. `vivtc.VDecimate(matched, clip2=fixed)`
8. `SetFieldBased(0)`

It runs under `vspipe` (90 → 72 frames, 24000/1001). Its y4m sha256 is identical at `core.num_threads` 1 and 4: `a3f3f3b5dfff6e60f1bbb6620e772fd8070f6df226c7e8fbbf9525fad5665e57`, four runs. The QTGMC clip on its own is also identical: `5abc1463d3cce4b6787a13a56a632270bd29fa37e926dd30bc22a1f2b20ded71`, four runs. Source: `tier2-determinism.txt`.

Caveat on the synthetic clip:
- `testsrc2` trips VFM's comb detector on all 90 frames (`vs-props.txt`: `frames with _Combed > 0: 90 of 90`). So every output frame took the QTGMC branch.
- The hash therefore covers VFM metrics, QTGMC, `FrameEval` and `VDecimate(clip2)`. It does **not** cover a run that mixes matched and substituted frames. That comes with real-title fixtures (sketch: synthetic content fools comb detectors).

## 6. Stack facts found while running the graph (deviations from the plan's pin list)

- `vsdeinterlace.QTempGaussMC` imports with the plan's pins but **fails at graph build**: `AttributeError: No attribute with the name mvu exists`. Its `analyze` stage calls `core.mvu.*` through `vsdenoise.MVTools`, and `vapoursynth-mvtools` provides only `core.mv`. vsjetpack's `[deinterlace]` extra lists `vapoursynth-mvutensils>=6`.
- `vapoursynth-mvutensils==10` (2026-10-08) rejects the call: `AnalyseMany: Function does not take argument(s) named fields`.
- **`vapoursynth-mvutensils==9`** (2026-09-20, before vsjetpack 2.2.6's 2026-10-04 release) accepts it (`fields:int:opt`), so it is pinned.
- `vs-plugin-signatures.txt`: `mvu com.vapoursynth.mvutensils PluginVersion(major=9, minor=0)`.
