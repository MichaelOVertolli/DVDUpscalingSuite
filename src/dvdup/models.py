"""Pydantic models for every on-disk JSON file (D3), and the recipe's JSON schema export.

The recipe (schema 1) is the contract between the classifier and the encoder and the file a human
edits; see Design -> Recipe. Validation errors name the field path.
"""

from __future__ import annotations

import json
import re
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from dvdup.errors import DvdupError

CadenceKind = Literal["progressive", "soft_telecine", "hard_telecine", "interlaced",
                      "deinterlaced_telecine", "mixed", "ambiguous"]
FieldOrder = Literal["tff", "bff", "progressive"]
Action = Literal["none", "ignore_rff", "ivtc", "decimate", "bob", "hybrid", "segmented", "manual"]
QTGMC_ACTIONS: frozenset[str] = frozenset({"ivtc", "bob", "hybrid"})
FIELD_ACTIONS: frozenset[str] = QTGMC_ACTIONS

# QTempGaussMC stage methods and the kwargs a recipe may set on each. Names and enum members are
# from docs/reference/tool-dumps/qtgmc.txt (vs-jetpack 2.2.6); the *_args dataclass kwargs, the
# analyze `preset` and the denoise `func` take objects and are not recipe-settable in v1.
QTGMC_STAGES: tuple[str, ...] = ("prefilter", "analyze", "denoise", "basic", "source_match",
                                 "lossless", "sharpen", "back_blend", "sharpen_limit", "final",
                                 "motion_blur")
QTGMC_KWARGS: dict[str, frozenset[str]] = {
    "prefilter": frozenset({"tr", "sc_threshold", "postprocess", "strength", "limit", "bias"}),
    "analyze": frozenset({"force_tr", "blksize", "overlap", "refine", "thsad_recalc", "thscd"}),
    "denoise": frozenset({"tr", "mode", "deint", "mc_denoise", "stabilize"}),
    "basic": frozenset({"tr", "thsad", "bobber", "noise_restore"}),
    "source_match": frozenset({"tr", "bobber", "mode", "similarity", "enhance"}),
    "lossless": frozenset({"mode", "anti_comb"}),
    "sharpen": frozenset({"mode", "strength", "clamp", "thin"}),
    "back_blend": frozenset({"mode", "sigma"}),
    "sharpen_limit": frozenset({"mode", "radius", "clamp"}),
    "final": frozenset({"tr", "thsad", "noise_restore"}),
    "motion_blur": frozenset({"shutter_angle"}),
}
QTGMC_ENUMS: dict[tuple[str, str], tuple[str, frozenset[str]]] = {
    ("prefilter", "postprocess"): ("SearchPostProcess",
                                   frozenset({"GAUSSBLUR", "GAUSSBLUR_EDGESOFTEN"})),
    ("denoise", "mode"): ("NoiseProcessMode", frozenset({"IDENTIFY", "DENOISE"})),
    ("denoise", "deint"): ("NoiseDeintMode", frozenset({"WEAVE", "BOB", "GENERATE"})),
    ("source_match", "mode"): ("SourceMatchMode",
                               frozenset({"NONE", "BASIC", "REFINED", "TWICE_REFINED"})),
    ("lossless", "mode"): ("LosslessMode", frozenset({"NONE", "PRESHARPEN", "POSTSMOOTH"})),
    ("sharpen", "mode"): ("SharpenMode", frozenset({"UNSHARP", "UNSHARP_MINMAX"})),
    ("back_blend", "mode"): ("BackBlendMode", frozenset({"PRELIMIT", "POSTLIMIT", "BOTH"})),
    ("sharpen_limit", "mode"): ("SharpenLimitMode",
                                frozenset({"SPATIAL_PRESMOOTH", "TEMPORAL_PRESMOOTH",
                                           "SPATIAL_POSTSMOOTH", "TEMPORAL_POSTSMOOTH"})),
}
# vsaa.NNEDI3 constructor kwargs (docs/reference/tool-dumps/vsaa-nnedi3.txt).
NNEDI3_KWARGS: frozenset[str] = frozenset({"nsize", "nns", "qual", "etype", "pscrn", "gpu"})
BOBBER_KWARGS: frozenset[str] = frozenset({"bobber"})

DeintScalar = bool | int | float | str
DeintValue = DeintScalar | list[int | float] | dict[str, dict[str, bool | int | float]]


def default_deinterlace() -> dict[str, dict[str, DeintValue]]:
    """The v1 QTempGaussMC settings (Design -> Recipe; M0 findings §8.2)."""
    nnedi3: dict[str, dict[str, bool | int | float]] = {"NNEDI3": {"nsize": 1, "gpu": False}}
    return {
        "basic": {"bobber": nnedi3, "noise_restore": 0},
        "source_match": {"mode": "TWICE_REFINED", "bobber": {"NNEDI3": {"nsize": 1, "gpu": False}}},
        "lossless": {"mode": "PRESHARPEN"},
        "final": {"noise_restore": 0},
    }


def parse_ratio(text: str) -> Fraction:
    m = re.fullmatch(r"(\d+)[:/](\d+)", text)
    if not m or int(m.group(2)) == 0:
        raise ValueError(f"{text!r} is not a ratio like 8:9 or 30000/1001")
    return Fraction(int(m.group(1)), int(m.group(2)))


def compute_target(width: int, height: int, par: str,
                   crop: tuple[int, int, int, int]) -> tuple[int, int]:
    """1080-line square-pixel target from the cropped frame and its PAR (Design -> Stage 5):
    width = round(1080 x (w x PAR) / h / 2) x 2."""
    left, right, top, bottom = crop
    w, h = width - left - right, height - top - bottom
    if w <= 0 or h <= 0:
        raise ValueError(f"crop {crop} leaves no picture of {width}x{height}")
    tw = round(1080 * (w * parse_ratio(par)) / h / 2) * 2
    return int(tw), 1080


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Segment(StrictModel):
    """A time range in seconds with its half-open frame range."""

    start_s: float
    end_s: float
    start_frame: int
    end_frame: int


class Evidence(StrictModel):
    """`cadence.evidence`: what the classifier measured (Design -> Recipe)."""

    flag_interlaced_percent: float | None = None
    flag_rff_percent: float | None = None
    flag_tff_percent: float | None = None
    interlaced_percent: float | None = None
    repeated_percent: float | None = None
    field_order_consistency: float | None = None
    interlaced_segments: list[Segment] = Field(default_factory=list)
    residual_percent: float | None = None
    residual_segments: list[Segment] = Field(default_factory=list)
    combed_run_length_histogram: dict[str, int] = Field(default_factory=dict)
    duplicate_period_score: float | None = None
    near_duplicate_percent: float | None = None
    detected_pattern: str | None = None
    thresholds_version: str | None = None
    video_sourced_percent: float | None = Field(
        default=None,
        description="Frames inside residual_segments / all pass-2 frames, % (the video-sourced "
                    "share of a mixed title, D19).")
    duplicate_phase_share: float | None = Field(
        default=None,
        description="Share of near-duplicates on their block's most common position mod 5 "
                    "(the phase test, D21); null when not measured.")


class Source(StrictModel):
    """Facts about `source.mkv`, measured at classify time."""

    path: str = "source.mkv"
    resolution: tuple[int, int]
    par: str = Field(description="Pixel aspect ratio, e.g. 8:9 (NTSC 4:3) or 32:27 (NTSC 16:9).")
    dar: str
    stream_fps: str
    standard: Literal["ntsc", "pal"]
    duration_s: float = Field(description="ffprobe duration of source.mkv.")
    frames_rff: int | None = Field(default=None,
                                   description="BestSource frame count with rff=True.")
    frames_coded: int | None = Field(default=None,
                                     description="BestSource frame count with rff=False.")
    first_pts_ms: float | None = Field(
        default=None, description="pts of the first decoded frame (BestSource frame 0, the first "
                                  "line of its timecodes); the mux --sync value.")


class Cadence(StrictModel):
    kind: CadenceKind
    field_order: FieldOrder = Field(
        description="Dominant pass-1 order; `progressive` only for the early-exit classes. "
                    "std.SetFieldBased comes from here (tff -> 2, bff -> 1).")
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(description="One sentence: which rule fired.")
    evidence: Evidence = Field(default_factory=Evidence)
    override: bool = Field(default=False,
                           description="true = a human set this; the classifier never touches it.")
    segments: list[dict[str, Any]] | None = Field(
        default=None, description="Reserved for v2 per-range cadences (D6); unused in v1.")


class Plan(StrictModel):
    action: Action
    output_fps: str
    rff: bool = Field(description="bs.VideoSource rff: false for soft_telecine, true otherwise.")
    letterbox_crop: bool = Field(default=False, description="v2 (automatic letterbox "
                                                            "detection); must be false.")
    crop: tuple[int, int, int, int] = Field(default=(0, 0, 0, 0),
                                            description="left, right, top, bottom; all even.")
    target: tuple[int, int] | None = Field(
        default=None, description="Recomputed from crop + PAR; must equal that value if given.")
    resizer: Literal["spline36", "lanczos"] = "spline36"
    sharpen: float = Field(default=0.0, description="v2; must be 0.")
    cleanup: list[str] = Field(default_factory=list,
                               description="v2 (dering, dehalo, chroma_fix, dedot); must be empty.")
    deinterlace: dict[str, dict[str, DeintValue]] = Field(
        default_factory=default_deinterlace,
        description="QTempGaussMC stage settings: {stage: {kwarg: value}}; enum values by name; "
                    "a bobber as {\"NNEDI3\": {kwarg: value}}.")

    @field_validator("action")
    @classmethod
    def _no_segmented(cls, v: str) -> str:
        if v == "segmented":
            raise ValueError("plan.action 'segmented' is reserved for v2 (per-range cadences); "
                             "v1 accepts none, ignore_rff, ivtc, decimate, bob, hybrid, manual")
        return v

    @field_validator("crop")
    @classmethod
    def _even_crop(cls, v: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        if any(c < 0 or c % 2 for c in v):
            raise ValueError(f"crop {list(v)} must be non-negative and even on all sides")
        return v

    @field_validator("cleanup")
    @classmethod
    def _no_cleanup(cls, v: list[str]) -> list[str]:
        if v:
            raise ValueError(f"plan.cleanup {v} is a v2 feature; it must be empty in v1")
        return v

    @field_validator("sharpen")
    @classmethod
    def _no_sharpen(cls, v: float) -> float:
        if v != 0.0:
            raise ValueError(f"plan.sharpen {v:g} is a v2 feature; it must be 0 in v1")
        return v

    @field_validator("letterbox_crop")
    @classmethod
    def _no_letterbox_crop(cls, v: bool) -> bool:
        if v:
            raise ValueError("plan.letterbox_crop (automatic letterbox detection) is a v2 "
                             "feature; it must be false in v1 (set plan.crop by hand)")
        return v

    @field_validator("output_fps")
    @classmethod
    def _fps(cls, v: str) -> str:
        parse_ratio(v)
        return v

    @field_validator("deinterlace")
    @classmethod
    def _deinterlace(cls, v: dict[str, dict[str, DeintValue]]) -> dict[str, dict[str, DeintValue]]:
        for stage, kwargs in v.items():
            if stage not in QTGMC_KWARGS:
                raise ValueError(f"deinterlace stage {stage!r} is not a known QTempGaussMC stage "
                                 f"({', '.join(QTGMC_STAGES)})")
            for key, value in kwargs.items():
                if stage == "motion_blur" and key == "fps_divisor":
                    raise ValueError("deinterlace.motion_blur.fps_divisor is not a recipe field: "
                                     "the rate comes from plan.action")
                if key not in QTGMC_KWARGS[stage]:
                    raise ValueError(f"deinterlace.{stage}.{key} is not a known kwarg of "
                                     f"QTempGaussMC.{stage}")
                _check_deint_value(stage, key, value)
        return v


def _check_deint_value(stage: str, key: str, value: DeintValue) -> None:
    where = f"deinterlace.{stage}.{key}"
    if key in BOBBER_KWARGS:
        if not (isinstance(value, dict) and list(value) == ["NNEDI3"]):
            raise ValueError(f"{where} must be {{\"NNEDI3\": {{...}}}}")
        for k, x in value["NNEDI3"].items():
            if k not in NNEDI3_KWARGS or not isinstance(x, bool | int | float):
                raise ValueError(f"{where}: NNEDI3 kwarg {k}={x!r} is not allowed")
        return
    if isinstance(value, str):
        enum = QTGMC_ENUMS.get((stage, key))
        if enum is None or value not in enum[1]:
            allowed = sorted(enum[1]) if enum else []
            raise ValueError(f"{where}={value!r}: expected a "
                             f"{enum[0] if enum else 'number'} member name {allowed}")
        return
    if isinstance(value, dict):
        raise ValueError(f"{where} cannot be an object")  # noqa: TRY004 - pydantic wants ValueError
    if isinstance(value, list) and not all(isinstance(x, int | float) for x in value):
        raise ValueError(f"{where} must be a list of numbers")


class Encode(StrictModel):
    codec: Literal["x265"] = "x265"
    crf: float = 18
    preset: Literal["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow",
                    "slower", "veryslow", "placebo"] = "medium"
    depth: Literal[8, 10] = 10
    color: Literal["keep_601", "convert_709"] = Field(
        default="keep_601", description="convert_709 is reserved (D8) and rejected in v1.")
    threads: int | None = Field(default=None, ge=1, description="VapourSynth core.num_threads.")
    pools: int | None = Field(default=None, ge=1,
                              description="x265 --pools; null = the CPU affinity count.")
    frame_threads: int | None = Field(default=None, ge=1)
    max_cache_mb: int = Field(default=4096, ge=64)
    extra_args: list[str] = Field(default_factory=list,
                                  description="Appended last to the x265 argv.")


class AudioTrack(StrictModel):
    id: int = Field(description="mkvmerge track id in source.mkv.")
    codec: str = ""
    lang: str = "und"
    name: str = ""
    default: bool = False
    copy_: bool = Field(default=True, alias="copy")

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class SubtitleTrack(StrictModel):
    id: int = Field(description="mkvmerge track id in source.mkv.")
    lang: str = "und"
    name: str = ""
    format: Literal["vobsub"] = "vobsub"
    forced: bool = False
    default: bool = False
    copy_: bool = Field(default=True, alias="copy")
    ocr: bool = False

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @field_validator("ocr")
    @classmethod
    def _no_ocr(cls, v: bool) -> bool:
        if v:
            raise ValueError("VobSub OCR is a v2 feature; ocr must be false in v1")
        return v


class Tracks(StrictModel):
    audio: list[AudioTrack] = Field(default_factory=list)
    subtitles: list[SubtitleTrack] = Field(default_factory=list)
    chapters: bool = True

    @model_validator(mode="after")
    def _one_default_audio(self) -> Tracks:
        copied = [a for a in self.audio if a.copy_]
        if copied and sum(a.default for a in copied) != 1:
            raise ValueError("tracks.audio needs exactly one default audio track among the "
                             "copied tracks")
        return self


class Recipe(StrictModel):
    """The per-title decision record (`titles/{n}/recipe.json`)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, title="Recipe")

    schema_: Literal[1] = Field(default=1, alias="schema")
    disc_id: str
    title: int = Field(ge=1)
    source: Source
    cadence: Cadence
    plan: Plan
    encode: Encode = Field(default_factory=Encode)
    tracks: Tracks = Field(default_factory=Tracks)
    output_name: str | None = None

    @model_validator(mode="after")
    def _cross_checks(self) -> Recipe:
        if self.plan.action in QTGMC_ACTIONS and self.cadence.field_order == "progressive":
            raise ValueError(f"plan.action {self.plan.action!r} runs QTempGaussMC, which needs "
                             "cadence.field_order tff or bff, not progressive")
        check_output_fps(self.plan.action, self.plan.output_fps, self.source.stream_fps)
        width, height = self.source.resolution
        expected = compute_target(width, height, self.source.par, self.plan.crop)
        if self.plan.target is None:
            self.plan.target = expected
        elif tuple(self.plan.target) != expected:
            raise ValueError(f"plan.target {list(self.plan.target)} must be {list(expected)} "
                             "(recomputed from crop and PAR)")
        return self


NTSC_STREAM = Fraction(30000, 1001)
FILM_NTSC = Fraction(24000, 1001)


def check_output_fps(action: str, output_fps: str, stream_fps: str) -> None:
    """D24: the output rate each action can produce from `source.stream_fps` (the stream's
    ffprobe r_frame_rate, measured at classify). `manual` is not checked; nor are PAL ivtc and
    hybrid (2:2 keeps 25/1)."""
    out, stream = parse_ratio(output_fps), parse_ratio(stream_fps)
    ntsc = stream == NTSC_STREAM
    rules: dict[str, tuple[Fraction, str]] = {
        "none": (stream, "none keeps every frame at the stream rate"),
        "ignore_rff": ((FILM_NTSC, ("ignore_rff keeps the coded film frames without the repeat "
                                    "flags, at 24000/1001 on NTSC"))
                       if ntsc else (stream, "ignore_rff keeps the coded frames at the stream rate")),
        "decimate": (stream * Fraction(4, 5), "decimate drops one frame in five"),
        "bob": (stream * 2, "bob doubles the rate (one frame per field)"),
    }
    if ntsc:
        for act in ("ivtc", "hybrid"):
            rules[act] = (FILM_NTSC, (f"NTSC {act} recovers the film frames at 24000/1001; the "
                                      "stream rate would keep the repeated fields"))
    if action in rules and out != rules[action][0]:
        want, why = rules[action]
        raise ValueError(f"plan.output_fps {output_fps} does not fit plan.action {action!r} on a "
                         f"{stream_fps} stream: {why}; use {want.numerator}/{want.denominator}")


def keep_overridden(existing: Recipe | None, new: Recipe) -> Recipe:
    """The classifier never touches a recipe with `cadence.override: true`."""
    if existing is not None and existing.cadence.override:
        return existing
    return new


def dump_model(model: BaseModel) -> str:
    """Deterministic JSON text (by alias, two-space indent, trailing newline)."""
    data = model.model_dump(mode="json", by_alias=True)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def dump_recipe(recipe: Recipe) -> str:
    return dump_model(recipe)


def load_recipe(path: Path) -> Recipe:
    if not path.exists():
        raise DvdupError(f"{path} does not exist; run `dvdup classify` first")
    return Recipe.model_validate_json(path.read_text(encoding="utf-8"))


def recipe_json_schema() -> str:
    """The recipe's JSON schema as stable text (docs/recipe.schema.json)."""
    schema = Recipe.model_json_schema(by_alias=True, mode="validation")
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ---- other on-disk files -----------------------------------------------------------------------


class Stamp(StrictModel):
    inputs: dict[str, str]
    recipe_sha256: str | None = None
    tool_versions: dict[str, str] = Field(default_factory=dict)
    dvdup_version: str


class AudioRepack(StrictModel):
    stream: int = Field(description="Audio stream index within the title (0-based).")
    from_: Literal["pcm_dvd"] = Field(default="pcm_dvd", alias="from")
    to: Literal["pcm_s16le", "pcm_s24le"]
    bits: int
    md5: str

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class TrackInfo(StrictModel):
    """One track of source.mkv per `mkvmerge -J`."""

    id: int
    type: Literal["video", "audio", "subtitles", "buttons"]
    codec: str
    codec_id: str = ""
    lang: str = "und"
    name: str = ""
    default: bool = False
    forced: bool = False


class TitleInfo(StrictModel):
    """One title of titles.json (Stage 1 and later)."""

    ix: int
    length: float = Field(description="lsdvd's raw length (s); NTSC counts time at 30 fps.")
    duration_s: float = Field(description="length x 1001/1000 for 29.97 titles; else length.")
    fps: float
    format: str = ""
    aspect: str = ""
    width: int = 720
    height: int = 480
    vts: int = 0
    chapters: int = 0
    cells: int = 0
    size_sectors: int = 0
    angles: int = 1
    audio_streams: int = 0
    subtitle_streams: int = 0
    kept: bool
    rejected_reason: str | None = None
    duplicate_of: int | None = None
    needs_review: bool = False
    output_name: str | None = None
    demux_trim_mismatch: bool = False
    demux_duration_s: float | None = None
    audio_repack: list[AudioRepack] = Field(default_factory=list)
    tracks: list[TrackInfo] = Field(default_factory=list)


class Titles(StrictModel):
    disc_id: str
    titles: list[TitleInfo]

    def get(self, n: int) -> TitleInfo:
        for t in self.titles:
            if t.ix == n:
                return t
        raise DvdupError(f"title {n} is not in titles.json of disc {self.disc_id}")


class Disc(StrictModel):
    """disc.json."""

    disc_id: str
    input_kind: Literal["device", "iso", "directory", "import"]
    label: str | None = None
    iso_sha256: str | None = None
    iso_bytes: int | None = None
    iso_pvd_bytes: int | None = None
    iso_trailing_zero_sectors: int | None = None
    ddrescue_unrecovered_bytes: int | None = None
    allow_unrescued: bool | None = None
    unrescued_sector_ranges: list[tuple[int, int]] | None = None
    vob_zero_runs: dict[str, list[tuple[int, int]]] | None = None
    css_keys: Literal["cache", "cracked", "unscrambled"] | None = None
    scrambled_sectors: int | None = None
    drive: str | None = None
    date: str
    dvdup_version: str
    source_path: str | None = None


class Manifest(StrictModel):
    dvdup_version: str
    recipe_sha256: str
    stream_sha256: str = Field(description="sha256 of the y4m stream: the tier-2 restoration hash.")
    video_sha256: str | None = Field(
        default=None, description="sha256 of what the video depends on (D23): script.vpy without "
                                  "its provenance header, plus the x265 settings and argv. Mux "
                                  "refuses a video whose value differs from the recipe's now.")
    stream_bytes: int
    frames: int
    output_fps: str
    preset: str
    pools: int
    frame_threads: int | None = None
    threads: int | None = None
    tool_versions: dict[str, str]
    argv: dict[str, list[str]]
    encoded_at: str


class QcCheck(StrictModel):
    name: str
    status: Literal["pass", "fail", "warn"]
    measured: Any = None
    expected: Any = None
    tolerance: Any = None
    message: str = ""


class QcReport(StrictModel):
    disc_id: str
    title: int
    output: str
    checks: list[QcCheck]

    @property
    def failed(self) -> bool:
        return any(c.status == "fail" for c in self.checks)


def model_json_schemas() -> dict[str, Any]:
    """Schemas of the other files, for docs (not committed in v1)."""
    out: dict[str, Any] = {}
    for model in (Disc, Titles, Manifest, QcReport, Stamp):
        out[model.__name__] = model.model_json_schema(by_alias=True)
    return out

