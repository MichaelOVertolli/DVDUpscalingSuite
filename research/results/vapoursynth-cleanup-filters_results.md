# VapourSynth cleanup filters for DVD MPEG-2 in vs-jetpack 2.2.6: plugins, parameters, order and determinism

All three missing namespaces (`edgemasks`, `deblock`, `bwdif`) come from pip-installable wheels: `vapoursynth-edgemasks`, `vapoursynth-deblock` and `vapoursynth-bwdif`. vs-jetpack's own `mask`, `denoise` and `aa` extras pull in the same plugins, so the fix is to hash-pin those three wheels. Don't add `scipy` or `vs-placebo` to the hashed path. For a hashed, CPU-only DVD pipeline, use this order: deblock (progressive, mod-16-aligned) → dering/dehalo → chroma denoise → resize → light sharpening at output resolution. Treat every default below as provisional until `inspect.signature()` has confirmed it against the installed 2.2.6 wheel.

## TL;DR

- **Plugins (Q1):** `edgemasks` → `vapoursynth-edgemasks` (HolyWu; latest GitHub release r3.1, matching AUR's `vapoursynth-plugin-edgemasks-git` 3.1.0.gd0a1fcd-1). `deblock` → `vapoursynth-deblock` (8.0 on the libraries.io PyPI mirror, dated Apr 6, 2026; upstream now redirects to github.com/HolyWu/VapourSynth-Deblock, whose latest release is r9 from Jun 30, 2026, so check whether PyPI serves 9.0 before you pin). `bwdif` → `vapoursynth-bwdif` (latest GitHub release r5.1, which is the first release shipped as a Python wheel). vsjetpack 2.2.6 lists these in its `mask`, `denoise` and `aa` extras. Two things are still unverified: the exact PyPI wheel tags, and whether any of them are served from JET's `vs-wheels` index instead of PyPI. Check both before you hash-pin.
- **Filters:** use `deblock_qed` after IVTC, but only if your crop keeps left/top offsets at multiples of 16. Otherwise deblock before cropping. Use `dehalo_alpha` (brightstr ≈ 0.6–1.0, darkstr 0–0.3) or the dering functions once `edgemasks` is installed. Use `zsmooth.CCD` (YUV threshold ≈ 2–3, temporal_radius 0) for chroma noise, and `zsmooth.Cnr4` for rainbows. Leave sharpening until after the resize and keep it light (`unsharpen` strength ≈ 0.3–0.5, or `contrasharpening` against the pre-cleanup clip). It is not worth adding `scipy` for `fine_sharp`.
- **Determinism:** the CPU paths (zsmooth, akarin, vszip, edgemasks, deblock, znedi3 with `gpu=False`) are deterministic per frame by design, but nobody documents bit-exactness across thread counts or ISAs. Exclude `placebo.Deband` (Vulkan/GPU) from the hashed pipeline. Pin `opt` on plugins that expose it, and in CI hash the output at `core.num_threads=1` and at N threads.

## Key Findings

### Q1 — PyPI availability of the missing namespaces

| Namespace | PyPI distribution | Version | Wheel (manylinux x86_64; tag) | vsjetpack extra | Source |
|---|---|---|---|---|---|
| `edgemasks` | `vapoursynth-edgemasks` | Latest GitHub release r3.1 ("Fixed crash when handling invalid arguments"); AUR `vapoursynth-plugin-edgemasks-git` 3.1.0.gd0a1fcd-1 tracks the same upstream. PyPI version string not verified | README installs with `pip install -U vapoursynth-edgemasks`. Tag not verified. VapourSynth's packaging guide (R80 docs) prescribes `py3-none-<platform>` (not cp312/abi3) and names the "VapourSynth-EdgeMasks CI workflow" as its reference example; a comparable PyPI plugin wheel, `vapoursynth_vszip-22.1.0`, is tagged `py3-none-manylinux_2_17_x86_64` | `mask` ("`edgemasks`, `hysteresis`, `subtext`") | github.com/HolyWu/VapourSynth-EdgeMasks; vapoursynth.com/doc/packaging.html |
| `deblock` | `vapoursynth-deblock` | 8.0 per the libraries.io PyPI mirror (Apr 6, 2026); Arch packages "vapoursynth-plugin-deblock 8-1". Upstream now redirects to github.com/HolyWu/VapourSynth-Deblock, latest release r9 (Jun 30, 2026), so check whether PyPI serves 9.0 | README: `pip install -U vapoursynth-deblock`. Tag not verified | `denoise` (lists `deblock`) | github.com/HomeOfVapourSynthEvolution/VapourSynth-Deblock |
| `bwdif` | `vapoursynth-bwdif` | Latest GitHub release r5.1. Release notes for r5: "The plugin is now packaged as Python wheel and hence can be installed by pip install -U vapoursynth-bwdif" | Tag not verified | `aa` ("`bwdif`, `sangnom`, `znedi3`") | github.com/HolyWu/VapourSynth-Bwdif/releases |

- **verified in docs:** vsjetpack 2.2.6 (released Oct 4, 2026, `py3-none-any`, Python ≥3.12) declares the extras `aa amd basic cl deband dehalo deinterlace denoise expr full gpu kernels mask nvidia rg scale source vulkan`. Its README says "Most extras are hierarchical. For example, `denoise` includes all plugins from `aa`, which in turn includes `mask`". It also warns: "Some plugins distribute their wheels through our custom package index instead of PyPI", and gives `--extra-index-url https://jaded-encoding-thaumaturgy.github.io/vs-wheels/simple` for those. In the platform table, `mask`, `aa` and `denoise` are all ✅ on "Linux (glibc 2.35+)", which covers Ubuntu 26.04.
- **Not verified:** the exact requirement strings in vsjetpack's `pyproject.toml` (pins and version bounds), and the wheel tags and R82 compatibility of each plugin on PyPI. Run `pip download --only-binary=:all: --no-deps vapoursynth-edgemasks vapoursynth-deblock vapoursynth-bwdif` with and without the vs-wheels index, then compare the result with `pip install vsjetpack[denoise] --dry-run --report`. Whichever index actually serves a file is the one to hash-pin.
- **Recommendation:** install the `mask` extra's plugin first (`edgemasks`). That one wheel unblocks `fine_dehalo`, `hq_dering`, `smooth_dering` and `edge_cleaner`. `deblock` unblocks `deblock_qed`; `bwdif` unblocks only `mpeg2stinx`, which you probably don't need (see Q4).

### Q2 — Deringing (`vsdehalo.hq_dering` / `smooth_dering`)

The 2.2.6 docstrings could not be retrieved; the docs site rejected direct fetches. The table below uses the last published source of the predecessor package (archived `vs-dehalo`, `vsdehalo/denoise.py`), which vs-jetpack absorbed. Parameter names have very likely survived, but defaults may not have, so confirm with `inspect.signature(vsdehalo.smooth_dering)`.

| Param | Type | Default (archived vs-dehalo) | Meaning (docstring) | DVD starting value |
|---|---|---|---|---|
| `mrad` | int | 1 | "Expanding iterations of edge mask, higher value means more aggressive processing." | 1 (2 for strong sharpening halos) |
| `msmooth` | int | 1 | "Inflating iterations of edge mask, higher value means smoother edges of mask." | 1 |
| `minp` | int | 1 | "Inpanding iterations of prewitt edge mask, higher value means more aggressive processing." | 1 |
| `mthr` | float | 0.24 (normalised; the AviSynth original used 60 on 0–255) | "Threshold of prewitt edge mask, lower value means more aggressive processing" | 0.20–0.30 |
| `incedge` | bool | False | Whether to include the edge itself in the ring mask | False (protects lines) |
| `contra` | int/float/bool | 1.2 | Contra-sharpening strength applied after smoothing | 1.0–1.2; 0 if you sharpen later |
| `drrep` | int | 13 | "Use repair for details retention, recommended values are 13/12/1." | 13 |
| `smooth` | clip / Prefilter | `Prefilter.MINBLUR1` | The smoother applied inside the ring mask | default |
| `dark_thr`, `bright_thr`, `elast` | float | not verified | Inferred: limiter thresholds passed to a `vszip.LimitFilter`-style step, which has `dark_thr`/`bright_thr`/`elast` (the same names appear in vsdeband's docs and in the zsmooth README examples) | keep defaults; lower to limit change |
| `planes` | Planes | not verified | Planes to process | `0` (luma only) to begin with |

- **How they differ (inferred):** the archived source exposes `smooth_dering` (a ring mask built from Prewitt + Morpho expand/inflate/inpand, a MinBlur smoother and a repair step). `hq_dering` is the newer HQDeringmod-style entry point. Run `help()` on both against 2.2.6, because I could not retrieve whether one is now an alias of the other.
- **Plugins called:** `edgemasks` (Prewitt edge mask; your build already confirmed that it fails without it), `zsmooth` (repair/median/MinBlur), `akarin` (Expr), and `vszip` (limit). This is inferred from the archived source.
- **In-stack alternative to `edgemasks` (inferred):** vsmasktools defines `EdgeDetect` subclasses (`Prewitt`, `Sobel`, `Kirsch`, `Robinson3`, …). The 2.2.0 release notes say "edgemask: add support for Prewitt and Sobel fp16", which suggests some of them run on akarin/std expressions. If the 2.2.6 signature has an `edgemask=` keyword, pass an `EdgeDetect` class or instance there. If it hard-codes `Prewitt` and `Prewitt` dispatches to `edgemasks`, there is no workaround. Just install `vapoursynth-edgemasks`, which is a pure CPU plugin and the cleaner fix.
- **Determinism:** deterministic by construction (spatial, per-frame). edgemasks exposes `opt` ("0 = auto"). To get cross-machine bit-exactness, pin it if the wrapper forwards kwargs.

### Q3 — Dehalo (`vsdehalo.dehalo_alpha`)

| Param | Meaning (DeHalo_alpha documentation) | DVD range |
|---|---|---|
| `blur` (replaces `rx`/`ry` in vs-jetpack 2.x) | Radius/strength of the blur that defines the halo region. The original's "radii for halo removal", "Range: 1.0 to 3.0" | Start at the default. Raise toward rx≈2.5 equivalents only for wide halos |
| `lowsens` | Low sensitivity: "how weak the dehalo has to be to get fully accepted" | 50 (default in the original) |
| `highsens` | High sensitivity: above it, the dehalo is rejected | 50 |
| `ss` | Supersampling factor for the min/max clamp, reducing aliasing | 1.5 (original default) |
| `darkstr` | "strength factors for processing dark halos" | 0.0–0.3 (DVD sharpening halos are mostly bright; dark lines should be kept) |
| `brightstr` | Strength for bright halos | 0.6–1.0 |

- **Installed defaults:** not retrieved. Run `inspect.signature(vsdehalo.dehalo_alpha)`. The original AviSynth defaults are rx=ry=2.0, darkstr=brightstr=1.0, lowsens=highsens=50, ss=1.5 (Avisynth wiki, DeHalo_alpha). The vs-jetpack 2.0.0 changelog notes "dehalo_alpha: correct div by zero guard", so the code path has been maintained recently.
- **Plugins:** akarin (Expr), zsmooth/std (min/max/blur), and your vskernels resizer for `ss` (zimg/resize2). No GPU path.
- **Overdone artifacts (reported behaviour):** flattened, "plastic" edges; thinned or broken dark lines when `darkstr` is high; loss of fine texture next to edges; and visible processing-mask boundaries when `lowsens`/`highsens` are too permissive.
- **Determinism:** deterministic (pure spatial integer/float Expr + resampling).

### Q4 — Deblocking MPEG-2 (`vsdenoise.deblock_qed`)

| Param | Meaning | 4–6 Mb/s 720×480 start |
|---|---|---|
| `quant` | Pair (normal, strong). The higher the quant, the stronger the deblocking; valid range 0–60. "If quant + aoffset is less to 16, no filtering is performed at all" (Deblock plugin README) | (24, 26), Deblock_QED's historical default; drop to (20, 22) for 6 Mb/s discs |
| `alpha` | Pair of `aoffset` values: "A quant modifier for the blockiness detection threshold. Larger values mean stronger edge deblocking." | (1, 1) |
| `beta` | Pair of `boffset` values: "used both for the blockiness detector and for the deblocking strength" | (2, 2) |
| `chroma_mode` | How chroma is treated (deblock with luma, or a separate chroma path) | Default. Not verified |
| `interlaced` | Deblock per field. Fixed in 2.0.0 ("deblock_qed: fix wrong height when interlaced=True") | False after IVTC |

- **How it works:** Deblock_QED is "A postprocessed Deblock: Uses full frequencies of Deblock's changes on block borders, but DCT-lowpassed changes on block interiours". That means it needs the true 8×8 grid.
- **Grid question (inferred):** field matching only re-pairs whole lines and never shifts pixels. Vertical block edges (x = 8k) therefore stay exactly where `deblock` expects them. Horizontal edges are a mixed case. Frame-DCT macroblocks keep edges at y = 8k on both fields. Field-DCT macroblocks put each field's 8-row block across 16 frame lines, so per-field edges fall at frame rows 16k. A matched frame can also combine fields from two differently quantised coded pictures. In practice the grid is still "close enough" for `deblock_qed` on progressive frames, as long as you **do not crop off a top/left offset that isn't a multiple of 16**. Chroma blocks in 4:2:0 cover 16×16 luma pixels. A mod-2 crop moves the grid and quietly turns deblocking into blurring.
- **Before or after the cadence step (inferred):** for IVTC'd film, deblock **after** IVTC on the uncropped (or mod-16-cropped) progressive frame. Deblocking before field matching changes the comb metrics that VIVTC relies on. Per-field deblocking (`interlaced=True`) is also wrong for frame-DCT blocks, which most film-source DVD macroblocks are. For true interlaced video that you will bob/deinterlace, deblock **before** deinterlacing with `interlaced=True`, because interpolation smears the grid.
- **`mpeg2stinx` (needs `bwdif`):** this targets combing/stair artefacts left in progressive content that was encoded as interlaced MPEG-2. It is not a deblocker. Add `bwdif` only if you see those artefacts after IVTC.
- **Other CPU deblockers:** `zsmooth.DCTFilter` ("For each 8x8 block, DCTFilter will do a Discrete Cosine Transform (DCT), scale down the selected frequency values… statically links fftw3", already in your stack) can serve as a crude 8×8 low-pass. `DeblockPP7` (spp-style; "SSE paths match the C path bit for bit" per its API4 port PR) currently ships wheels only through GitHub CI artefacts, not PyPI, which rules it out for a hash-pinned PyPI-only build.
- **Plugins:** `deblock` (opt: "0 = auto detect, 1 = use c, 2 = use sse4.1"), plus akarin/vszip for the DCT-lowpass merge. Deterministic. Pin `opt=1` or `opt=2` if the wrapper forwards kwargs, because auto-dispatch is the main cross-machine risk.

### Q5 — Chroma

**`zsmooth.CCD` (0.20):** `core.zsmooth.CCD(clip clip, [float threshold = 4, int temporal_radius = 0, scale = auto, points=[True, True, False], clip ref = None])` (zsmooth README).

| Param | Default | Meaning | DVD start |
|---|---|---|---|
| `threshold` | 4 | "Euclidean distance threshold for including pixels in the convolution. Higher values result in more denoising. Automatically scaled to all bit depths internally." "YUV formats usually take a lower threshold than RGB… start with a YUV threshold about half of your RGB threshold." | 2–3 on YUV420P16 |
| `temporal_radius` | 0 (0–10) | "Temporal radius of processing. Higher values result in more denoising." | 0; try 1 on static analog noise |
| `points` | [True, True, False] | Low/medium/high reference points ≈ radius 4/8/12 px at scale=1 | default |
| `scale` | auto | "scale=1 corresponds with a 25x25 matrix… The default is automatic, which calculates a multiplier based off of the source height, as the original CCD was implemented for 240p content." | auto |
| `ref` | None | "Final pixel values are taken from source clip, but weights are derived from reference clip" | None |

- **Note (verified in docs):** "Output is identical to `vs-jetpack` in spatial only mode (`temporal_radius = 0`)". Zsmooth's `scale` semantics differ from the deprecated `vsdenoise.ccd`: jetpack `scale=0` equals zsmooth `scale=1`, and jetpack `scale=1` equals zsmooth auto.
- **Chroma shift/bleed:** no dedicated vs-jetpack "chroma bleed fix" function could be confirmed for 2.2.6. **Inferred** route: (a) set `_ChromaLocation` correctly (MPEG-2 = left), so every later scaler places chroma correctly; (b) for a genuine mastering offset, shift only the chroma planes with a vskernels kernel's `shift()` (e.g. `Catrom().shift(...)`) or a resize with `src_left`/`src_top`, measured per disc. Check `vstools`/`vskernels` 2.2.6 for a helper before you write your own.

### Q6 — Dot crawl / rainbows

- **`zsmooth.Cnr4` (in stack, verified in docs):** "a temporal chroma denoiser, inspired by the original Cnr2… particularly effective against stationary rainbows or huge analog chroma activity". Signature: `Cnr4(clip, [mode="oxx", radius=2, sense=[35,47,47], str=[192,255,255], pow=[1.0,1.0,1.0], tmode=0, wmode=0, scenechange=True, ref=None])`. The README warns "The defaults of Cnr4 are quite aggressive". `scenechange=True` "expects `_SceneChangePrev` and `_SceneChangeNext` to be set". So either run a deterministic scene detector first or set `scenechange=False`, which accepts some cross-cut bleed. Start with `tmode=2` and `pow≈0.5`.
- **Dot crawl (luma):** no PyPI wheel for a TComb/Checkmate-class filter could be confirmed. DotKill is published to PyPI as `vapoursynth-dotkill` (namespace `dotkill`): its GitHub release R3 (myrsloik/DotKill) is titled "API4 support and PyPi distribution", and vapoursynth/vsrepo's `local/dotkill.json` lists `"pypiname": "vapoursynth-dotkill"`; its manylinux wheel tag was not verified. DeCross (cross-colour) exists as a VapourSynth plugin but is "Only x86 supported" in community build lists, and no PyPI wheel was found. **Recommendation:** use Cnr4 for rainbows and treat dot crawl as unsupported in v1.

### Q7 — Sharpening after upscale

- **`vsrgtools.unsharpen(clip, strength=1.0, blur=...)`:** classic unsharp mask, out = src + strength·(src − blur(src)). vs-jetpack's own `pre_aa` default passes `blur=partial(gauss_blur, mode=ConvMode.VERTICAL, sigma=1)`, which confirms the `blur` keyword takes a callable. **DVD start:** apply at 1080p with strength 0.3–0.5 and `blur=partial(gauss_blur, sigma=1.0–1.5)`. Your verified default `strength=1.0` is too strong for MPEG-2 upscales.
- **`vsrgtools.contrasharpening(flt, src, ...)`:** `flt` is the filtered (softened) clip and `src` is the reference before filtering. It sharpens `flt` but limits the sharpening to the detail `flt` lost relative to `src`, so it can't create halos that weren't in `src`. Without a denoised/cleaned reference (flt == src) it does nothing. The right use here is `contrasharpening(cleaned, pre_cleanup)` at SD, right after dering/dehalo. That is the safe "below the ringing line" option.
- **`fine_sharp`:** not worth a `scipy` dependency. The current scipy wheels on PyPI (1.18.1, released Aug 21, 2026) are 34.0–37.5 MB each, all just to compute kernel coefficients, and `unsharpen` + `contrasharpening` already cover the use case.
- **Determinism:** both run as akarin/std expressions plus zsmooth/vszip blurs. Deterministic.

### Q10 — `vsaa.NNEDI3` as a resizer

Signature (verified in docs, vsaa.deinterlacers): `NNEDI3(nsize=0, nns=4, qual=2, etype=0, pscrn=4, gpu=False, opencl=…, *, tff=None, double_rate=True, transpose_first=False, scaler=Catrom, noshift=False)`.

| Param | Default | Meaning (docstring) | SD live-action → 1080 |
|---|---|---|---|
| `nsize` | 0 | Neighbourhood "0: 8x6 … 4: 8x4 … 6: 32x4. Wrapper default is 0, plugin default is 6." | 0 or 4 |
| `nns` | 4 | Neurons "0: 16 … 4: 256. Wrapper default is 4, plugin default is 1." | 3–4 |
| `qual` | 2 | "number of different neural network predictions that are blended… Possible values are 1 and 2." | 2 |
| `etype` | 0 | "0: Weights trained to minimise absolute error. 1: … squared error." | 0 |
| `pscrn` | 4 | Prescreener: "0: No prescreening… 4: New prescreener level 2. Wrapper default is 4, plugin default is 2." | 4 (cubic is used where the prescreener allows) |
| `gpu` | False | "Enables the use of the Vulkan variant." | **False** (hashing) |
| `scaler` | `Catrom` | "Scaler used for downscaling and shifting after supersampling." | Catrom, or Hermite for less ringing |
| `noshift` | False | "Disables sub-pixel shifting after supersampling. bool: both; Sequence[bool]: luma, chroma" | False (corrects the doubling shift) |
| `transpose_first` | False | "Transpose the clip before any operation." | False |
| `tff` | None | Docstring on `scale()`: "Setting `tff=True` results in less chroma shift for non-centered chroma locations." | **True** (MPEG-2 chroma is left-sited) |

- **How `.scale(clip, w, h)` reaches 1440×1080 (inferred; source body not retrieved):** doubling 720×480 once gives 1440×960, which is short of 1080 rows. Your `.scale()` returned 1440×1080, so the wrapper must supersample to at least the target (two doublings, 2880×1920) and then downscale and shift with `scaler` (Catrom). 1920×1080 likewise needs 2 doublings. The half-pixel shift from raw nnedi3 doubling is **corrected** by default (`noshift=False`), and the correction is folded into the final `scaler` pass.
- **4:2:0:** inferred to process each plane and fold `_ChromaLocation` into the final shift. That's why `tff=True` matters for left-sited chroma. Verify by scaling a test chart and comparing it with a plain `Spline36` resize.
- **Cost:** two nnedi3 doublings per axis over the whole 4:2:0 frame. Expect a cost one to two orders of magnitude higher than Spline36. I found no published benchmark, so time it on your hardware.
- **Plugin:** `znedi3` (CPU, `gpu=False`) or `nnedi3vk` (Vulkan, `gpu=True`, avoid). znedi3 picks SIMD at runtime. Float predictor results can in principle differ between AVX2 and AVX-512 hosts, so pin the CPU path if the plugin exposes it (check znedi3's README for `opt`/`x_cpu`).

## Details

### Q8 — Order of operations (**inferred** unless marked)

1. **Cadence** (VIVTC) → **deblock** (`deblock_qed`, progressive, before any non-mod-16 crop) → **crop** → 16-bit. Deblock first because every later filter treats block edges as real edges: dering masks pick them up and dehalo clamps them.
2. **Dering** (`hq_dering`/`smooth_dering`), then **dehalo** (`dehalo_alpha`). Mosquito noise sits inside the ring mask, and halos are larger structures, so dering first keeps the dehalo mask clean. Do both **at SD before the resize**, because an upscale widens halos by 2.25×, which makes them harder to isolate.
3. **Chroma:** `zsmooth.CCD` (and `Cnr4` for rainbows) at SD on the 4:2:0 chroma planes.
4. Optionally `contrasharpening(cleaned, pre_cleanup)` at SD to restore detail the cleanup removed.
5. **Resize** (NNEDI3 or Spline36) → **sharpen** (`unsharpen`, light) at 1080p → **dither** to 10-bit. Sharpening is the only step that belongs after the resize.

Since `plan.cleanup` is an ordered list, enforce the order in the CLI: reject recipes that put `deblock` after `dering`/`dehalo`, or `sharpen` before `resize`.

### Q9 — Determinism verdicts

| Function | Plugins | Verdict |
|---|---|---|
| `dehalo_alpha` | akarin, zsmooth/std, zimg/resize2 | Deterministic (inferred) |
| `hq_dering` / `smooth_dering` | edgemasks, zsmooth, akarin, vszip | Deterministic; pin edgemasks `opt` (inferred) |
| `deblock_qed` | deblock, akarin | Deterministic; `opt` auto-dispatch (C vs SSE4.1) is the risk (inferred) |
| `zsmooth.CCD` / `Cnr4` | zsmooth | Deterministic. "Tests for all filters, covering the scalar and vector implementations"; prebuilt x86_64 wheels assume AVX2 (verified in docs). Cnr4 depends on scene-change props being deterministic |
| `unsharpen` / `contrasharpening` | akarin, zsmooth/vszip | Deterministic (inferred) |
| `NNEDI3(gpu=False)` | znedi3 | Deterministic per host; cross-ISA float differences possible (inferred) |
| `NNEDI3(gpu=True)`, `placebo.Deband` | nnedi3vk / libplacebo (Vulkan) | **Exclude**: GPU/driver-dependent output. Use `vsdeband.f3k_deband` ("wrapper using the vszip.Deband plugin", CPU) if you need debanding, after checking its grain/dither is seeded deterministically |
| Final dither | vszip (vs-jetpack 2.2.0: "DitherType: switch to vszip dither") | Pick an ordered or error-diffusion type, not a random one; verify |

VapourSynth runs per-frame filters in parallel. Output only depends on thread count if a filter carries state between frames, and none of the above are documented to.

### Q11 — Frame properties (**inferred**, with one **verified in docs**)

- **`_FieldBased`** (**verified in docs**): the deinterlacer/bob paths call `FieldBased.from_param_or_video(..., strict=True)`, and vstools documents `UndefinedFieldBasedError: If the Field order is undefined or can not be determined from the frame properties`. After IVTC, set `_FieldBased=0` explicitly. `NNEDI3.scale()` takes `tff` from the instance, so pass `tff=True` yourself.
- **`_ChromaLocation`**: read by vs-jetpack scalers and supersamplers for chroma shift correction. It matters for NNEDI3 and any resize. Set it to left (0) for MPEG-2.
- **`_ColorRange`/`_Range`**: used to scale thresholds and limits (dehalo, dering limiters, contra-sharpening clamps). Set limited range (1 in `_ColorRange`). Note that edgemasks outputs "will have _Range set to 1 (full range)" on masks only, which is harmless.
- **`_Matrix` / `_Transfer` / `_Primaries`**: only consulted when a function converts to or from RGB or calls zimg with a colour conversion. None of the cleanup functions above need them, but set them (170/6/6 for NTSC DVD, or 5 for PAL `_Matrix`) so the final resize and dither are unambiguous. vstools generally raises on "unspecified" only when a conversion actually needs the value.

## Recommendations

1. **Pin** `vapoursynth-edgemasks`, `vapoursynth-deblock` (8.0 on the libraries.io PyPI mirror; upstream HolyWu/VapourSynth-Deblock released r9 on Jun 30, 2026, so check whether PyPI serves 9.0) and, optionally, `vapoursynth-bwdif`, resolved through the same index vsjetpack's extras use. Skip `scipy`. Keep `vs-placebo` installed for vskernels if needed, but never call `placebo.Deband` in a hashed recipe.
2. **Default recipe for low-bitrate TV discs:** `deblock_qed(quant=(24,26), alpha=(1,1), beta=(2,2))` → crop (mod-16 top/left if possible) → `smooth_dering(mthr≈0.24, mrad=1, drrep=13, planes=0)` → `dehalo_alpha(brightstr≈0.8, darkstr≈0.2)` → `zsmooth.CCD(threshold=2.5)` → `NNEDI3(tff=True).scale(…, 1440, 1080)` → `unsharpen(strength≈0.35)`.
3. **CI determinism gate:** hash 200 frames at `core.num_threads=1` and at `os.cpu_count()`, on two CPU generations (AVX2-only and AVX-512).

## Caveats — what to verify by running the installed package

- `inspect.signature` and `help()` for `dehalo_alpha`, `hq_dering`, `smooth_dering`, `deblock_qed`, `unsharpen` and `contrasharpening` in 2.2.6. The defaults above come partly from the archived vs-dehalo source and original AviSynth docs, not from the 2.2.6 docstrings.
- Whether `hq_dering`/`smooth_dering` accept an `edgemask=` keyword, and which `EdgeDetect` classes avoid the `edgemasks` namespace.
- The PyPI wheel tags (py3-none-manylinux vs cp312/abi3) and R82 compatibility for the three plugin wheels, and whether vsjetpack's extras resolve them from PyPI or vs-wheels.
- How `NNEDI3.scale()` steps through doublings (count and order) and whether chroma placement is preserved: compare against a Spline36 reference on a chroma-location test pattern.
- Whether wrappers forward `opt` to `deblock`/`edgemasks`, and whether znedi3 output is identical across ISAs.
- The vszip dither type selected by the final 10-bit step, and whether any grain/dither in a deband step is seeded.
- The manylinux x86_64 wheel tag and R82 compatibility of `vapoursynth-dotkill`, whose PyPI distribution is confirmed by DotKill's R3 release ("API4 support and PyPi distribution") and vsrepo's `dotkill.json` (`"pypiname": "vapoursynth-dotkill"`).