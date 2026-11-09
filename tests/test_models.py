"""Recipe model: round trip, validation rules, override protection, schema export."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from dvdup.models import Recipe, compute_target, dump_recipe, keep_overridden, recipe_json_schema
from tests.helpers import make_recipe, recipe_dict

REPO = Path(__file__).resolve().parents[1]


def test_round_trip_is_identical() -> None:
    recipe = make_recipe()
    text = dump_recipe(recipe)
    assert dump_recipe(Recipe.model_validate_json(text)) == text


def test_defaults_fill_encode_and_deinterlace() -> None:
    recipe = make_recipe()
    assert recipe.encode.preset == "medium"
    assert recipe.encode.crf == 18
    assert recipe.encode.depth == 10
    assert recipe.encode.pools is None
    assert recipe.plan.deinterlace["source_match"]["mode"] == "TWICE_REFINED"
    assert recipe.plan.deinterlace["lossless"]["mode"] == "PRESHARPEN"
    assert recipe.plan.deinterlace["basic"]["bobber"] == {"NNEDI3": {"nsize": 1, "gpu": False}}


def test_odd_crop_is_rejected() -> None:
    with pytest.raises(ValidationError, match="even"):
        make_recipe(**{"plan.crop": [1, 0, 0, 0]})


def test_cleanup_non_empty_is_rejected_naming_v2() -> None:
    with pytest.raises(ValidationError, match="v2"):
        make_recipe(**{"plan.cleanup": ["dering"]})


def test_segmented_is_rejected_naming_v2() -> None:
    with pytest.raises(ValidationError, match="segmented.*v2"):
        make_recipe(**{"plan.action": "segmented"})


def test_qtgmc_action_with_progressive_field_order_is_rejected() -> None:
    with pytest.raises(ValidationError, match="field_order"):
        make_recipe(**{"cadence.field_order": "progressive"})
    # the same order is fine for an action that does no field work
    assert make_recipe(**{"cadence.field_order": "progressive", "plan.action": "decimate",
                          "cadence.kind": "deinterlaced_telecine"}).plan.action == "decimate"


def test_fps_divisor_in_recipe_is_rejected() -> None:
    with pytest.raises(ValidationError, match="fps_divisor"):
        make_recipe(**{"plan.deinterlace": {"motion_blur": {"fps_divisor": 2}}})


def test_unknown_qtgmc_kwarg_and_enum_value_are_rejected() -> None:
    with pytest.raises(ValidationError, match="not a known"):
        make_recipe(**{"plan.deinterlace": {"basic": {"__import__": 1}}})
    with pytest.raises(ValidationError, match="SourceMatchMode"):
        make_recipe(**{"plan.deinterlace": {"source_match": {"mode": "os.system('x')"}}})


def test_ocr_is_rejected() -> None:
    sub = {"id": 3, "lang": "en", "name": "", "format": "vobsub", "forced": False,
           "default": False, "copy": True, "ocr": True}
    with pytest.raises(ValidationError, match="OCR"):
        make_recipe(**{"tracks.subtitles": [sub]})


def test_exactly_one_default_audio() -> None:
    two = [{"id": 1, "codec": "AC-3", "lang": "en", "name": "", "default": True, "copy": True},
           {"id": 2, "codec": "AC-3", "lang": "fr", "name": "", "default": True, "copy": True}]
    with pytest.raises(ValidationError, match="exactly one default audio"):
        make_recipe(**{"tracks.audio": two})


def test_target_is_recomputed_from_crop_and_par() -> None:
    assert compute_target(720, 480, "8:9", (0, 0, 0, 0)) == (1440, 1080)
    assert compute_target(720, 480, "32:27", (0, 0, 0, 0)) == (1920, 1080)
    # letterbox crop of a 4:3 frame: 60 lines top and bottom -> 16:9 picture
    assert compute_target(720, 480, "8:9", (0, 0, 60, 60)) == (1920, 1080)
    with pytest.raises(ValidationError, match="target"):
        make_recipe(**{"plan.target": [1920, 1080]})


def test_override_protection_keeps_the_human_recipe() -> None:
    human = make_recipe(**{"cadence.override": True, "plan.action": "bob",
                           "plan.output_fps": "60000/1001", "cadence.kind": "mixed"})
    machine = make_recipe()
    assert keep_overridden(human, machine) is human
    plain = make_recipe(**{"plan.action": "bob", "plan.output_fps": "60000/1001"})
    assert keep_overridden(plain, machine) is machine
    assert keep_overridden(None, machine) is machine


def test_unknown_field_is_rejected() -> None:
    d = recipe_dict()
    d["plan"]["extra"] = 1
    with pytest.raises(ValidationError, match="extra"):
        Recipe.model_validate(d)


def test_schema_export_is_stable_and_matches_docs() -> None:
    first = recipe_json_schema()
    assert first == recipe_json_schema()
    assert '"title": "Recipe"' in first
    committed = REPO / "docs" / "recipe.schema.json"
    assert committed.read_text(encoding="utf-8").replace("\r\n", "\n") == first


NTSC = {"source.stream_fps": "30000/1001", "source.standard": "ntsc"}
PAL = {"source.stream_fps": "25/1", "source.standard": "pal", "source.resolution": [720, 576],
       "source.par": "16:15", "plan.target": None}
KIND = {"none": "progressive", "ignore_rff": "soft_telecine", "decimate": "deinterlaced_telecine",
        "bob": "interlaced", "ivtc": "hard_telecine", "hybrid": "mixed"}
ORDER = {"none": "progressive", "ignore_rff": "progressive", "decimate": "progressive",
         "bob": "tff", "ivtc": "tff", "hybrid": "tff"}


def _plan(stream: dict[str, object], action: str, fps: str) -> Recipe:
    return make_recipe(**{**stream, "plan.action": action, "plan.output_fps": fps,
                          "cadence.kind": KIND[action], "cadence.field_order": ORDER[action]})


@pytest.mark.parametrize(("stream", "action", "fps"), [
    (NTSC, "none", "30000/1001"), (NTSC, "ignore_rff", "24000/1001"),
    (NTSC, "decimate", "24000/1001"), (NTSC, "bob", "60000/1001"),
    (NTSC, "ivtc", "24000/1001"), (NTSC, "hybrid", "24000/1001"),
    (PAL, "none", "25/1"), (PAL, "bob", "50/1"), (PAL, "ivtc", "25/1"),
])
def test_output_fps_that_fits_the_action_and_the_stream(stream: dict[str, object], action: str,
                                                        fps: str) -> None:
    assert _plan(stream, action, fps).plan.output_fps == fps


@pytest.mark.parametrize(("stream", "action", "fps", "why"), [
    (NTSC, "bob", "30000/1001", "bob doubles"),  # would double the duration, found only at mux
    (NTSC, "none", "24000/1001", "none keeps"),
    (NTSC, "ignore_rff", "30000/1001", "ignore_rff"),
    (NTSC, "decimate", "30000/1001", "decimate drops"),
    (NTSC, "ivtc", "30000/1001", "NTSC ivtc"),
    (NTSC, "hybrid", "30000/1001", "NTSC hybrid"),
    (PAL, "bob", "25/1", "bob doubles"),
    (PAL, "none", "50/1", "none keeps"),
])
def test_output_fps_that_does_not_fit_is_rejected_with_the_reason(
        stream: dict[str, object], action: str, fps: str, why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        _plan(stream, action, fps)


def test_manual_takes_any_rate() -> None:
    recipe = make_recipe(**{"plan.action": "manual", "plan.output_fps": "30000/1001",
                            "cadence.kind": "mixed"})
    assert recipe.plan.output_fps == "30000/1001"


@pytest.mark.parametrize(("field", "value"), [("plan.sharpen", 0.5),
                                              ("plan.letterbox_crop", True)])
def test_fields_nothing_reads_in_v1_reject_non_defaults_naming_v2(field: str,
                                                                  value: object) -> None:
    with pytest.raises(ValidationError, match=f"{field}.*v2"):
        make_recipe(**{field: value})
    assert make_recipe().plan.sharpen == 0.0 and make_recipe().plan.letterbox_crop is False
