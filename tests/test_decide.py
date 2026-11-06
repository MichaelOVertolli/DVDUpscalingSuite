"""Stage 4 decision procedure: one test per taxonomy row on the captured fixtures, the guards,
mixed -> always manual (D19 = C), the calibrated duplicate test, determinism, --verify-only."""

from __future__ import annotations

import copy
import shutil
from pathlib import Path
from typing import Any

import pytest

from dvdup.context import Context
from dvdup.errors import NeedsHumanError
from dvdup.models import Evidence, Segment, dump_recipe, load_recipe
from dvdup.stages.classify.decide import Decision, decide
from dvdup.thresholds import THRESHOLDS
from tests.helpers import (
    PRIVATE_TITLES,
    PUBLIC_TITLES,
    SLUGS,
    make_recipe,
    read_json,
    summary_evidence,
)


def _decide_fixture(slug: str) -> tuple[Decision, Evidence]:
    ev, order, frames = summary_evidence(slug)
    evidence = _evidence(ev, frames)
    # the soft-telecine early exit never reads pass 2, as in production
    return decide(evidence, dominant_order=order, standard="ntsc",
                  stream_fps="30000/1001"), evidence


def _evidence(ev: dict[str, Any], frames: int) -> Evidence:
    inside = sum(s["end_frame"] - s["start_frame"] for s in ev["residual_segments"])
    return Evidence.model_validate({**ev, "video_sourced_percent": round(100 * inside / frames, 3)})


def test_every_fixture_gets_its_labelled_class_and_action() -> None:
    assert sorted(p.name for p in PUBLIC_TITLES.iterdir()) == SLUGS
    for slug in SLUGS:
        label = read_json(PUBLIC_TITLES / slug / "label.json")
        d, _ = _decide_fixture(slug)
        assert (d.kind, d.action) == (label["kind"], label["action"]), slug


def test_soft_telecine_row() -> None:
    d, _ = _decide_fixture("soft_telecine-a")
    assert (d.kind, d.action, d.output_fps, d.rff, d.field_order) == (
        "soft_telecine", "ignore_rff", "24000/1001", False, "progressive")


def test_hard_telecine_rows() -> None:
    for slug in ("hard_telecine-a", "hard_telecine-b"):
        d, _ = _decide_fixture(slug)
        assert (d.kind, d.action, d.output_fps, d.rff) == (
            "hard_telecine", "ivtc", "24000/1001", True), slug
    assert _decide_fixture("hard_telecine-b")[0].field_order == "bff"


def test_interlaced_row() -> None:
    d, _ = _decide_fixture("interlaced-a")
    assert (d.kind, d.action, d.output_fps, d.field_order) == ("interlaced", "bob", "60000/1001",
                                                              "tff")


def test_deinterlaced_telecine_one_in_five_decimates() -> None:
    d, _ = _decide_fixture("deinterlaced_telecine-a")
    assert (d.kind, d.action, d.output_fps, d.field_order) == (
        "deinterlaced_telecine", "decimate", "24000/1001", "progressive")


def test_one_in_two_repeats_are_progressive_with_the_doubled_rate_reason() -> None:
    d, _ = _decide_fixture("progressive-a")
    assert (d.kind, d.action, d.output_fps) == ("progressive", "none", "30000/1001")
    assert "doubled" in d.reason


def test_calibrated_pair_and_its_margins() -> None:
    assert THRESHOLDS.near_dup_ratio == read_json(
        PUBLIC_TITLES / "progressive-a" / "summary.json")["rules"]["near_dup_ratio"]
    dtel, _, _ = summary_evidence("deinterlaced_telecine-a")
    prog, _, _ = summary_evidence("progressive-a")
    assert dtel["duplicate_period_score"] >= THRESHOLDS.duplicate_period_min
    assert prog["duplicate_period_score"] < THRESHOLDS.duplicate_period_min


def test_combed_title_above_the_score_cutoff_is_not_decimated() -> None:
    ev, _, _ = summary_evidence("hard_telecine-a")
    assert ev["duplicate_period_score"] >= THRESHOLDS.duplicate_period_min
    d, _ = _decide_fixture("hard_telecine-a")
    assert d.action == "ivtc"


def test_mixed_fixture_is_manual_with_segments_and_share() -> None:
    d, evidence = _decide_fixture("mixed-a")
    assert (d.kind, d.action, d.confidence) == ("mixed", "manual", 0.0)
    assert len(evidence.residual_segments) == 76
    assert evidence.video_sourced_percent == pytest.approx(14.035, abs=0.01)
    assert "v2" in d.reason and "per-range" in d.reason
    assert "override" in d.reason


def _base(**changes: Any) -> Evidence:
    ev: dict[str, Any] = {
        "flag_interlaced_percent": 100.0, "flag_rff_percent": 0.0, "flag_tff_percent": 100.0,
        "interlaced_percent": 99.0, "repeated_percent": 20.0, "field_order_consistency": 1.0,
        "interlaced_segments": [{"start_s": 0.0, "end_s": 600.0, "start_frame": 0,
                                 "end_frame": 17982}],
        "residual_percent": 0.0, "residual_segments": [], "combed_run_length_histogram": {},
        "duplicate_period_score": 0.8, "near_duplicate_percent": 20.0,
        "video_sourced_percent": 0.0}
    ev.update(changes)
    return Evidence.model_validate(ev)


def _seg(a: float, b: float) -> dict[str, Any]:
    return {"start_s": a, "end_s": b, "start_frame": round(a * 29.97), "end_frame": round(b * 29.97)}


@pytest.mark.parametrize("segments", [
    [_seg(575.0, 595.0)],  # one 20-s tail segment, 3% of the title: the old auto-hybrid case
    [_seg(0.5, 30.5)],  # a 30-s head segment
    [_seg(100.0, 112.0), _seg(300.0, 320.0)],  # mid-title
])
@pytest.mark.parametrize("residual", [0.5, 2.0, 8.0])
def test_mixed_never_becomes_hybrid_or_bob(segments: list[dict[str, Any]],
                                           residual: float) -> None:
    hist = {"1": 10, "5": 40}
    ev = _base(residual_percent=residual, residual_segments=segments,
               combed_run_length_histogram=hist, video_sourced_percent=1.0)
    d = decide(ev, dominant_order="tff", standard="ntsc", stream_fps="30000/1001")
    assert d.kind == "mixed" and d.action == "manual"


def test_ambiguous_when_combing_has_no_field_order() -> None:
    ev = _base(interlaced_percent=5.0, field_order_consistency=None)
    d = decide(ev, dominant_order="tff", standard="ntsc", stream_fps="30000/1001")
    assert (d.kind, d.action, d.confidence) == ("ambiguous", "manual", 0.0)


def test_ambiguous_when_field_order_flips() -> None:
    ev = _base(field_order_consistency=0.84)
    d = decide(ev, dominant_order="tff", standard="ntsc", stream_fps="30000/1001")
    assert (d.kind, d.action) == ("ambiguous", "manual")
    assert "field order" in d.reason
    assert decide(_base(field_order_consistency=0.85), dominant_order="tff", standard="ntsc",
                  stream_fps="30000/1001").kind == "hard_telecine"


def test_scattered_residual_between_bands_is_ambiguous() -> None:
    ev = _base(residual_percent=5.0, combed_run_length_histogram={"1": 90, "2": 10, "3": 1},
               residual_segments=[])
    d = decide(ev, dominant_order="tff", standard="ntsc", stream_fps="30000/1001")
    assert (d.kind, d.action) == ("ambiguous", "manual")


def test_hard_telecine_needs_repeated_fields_in_band() -> None:
    d = decide(_base(repeated_percent=5.0), dominant_order="tff", standard="ntsc",
               stream_fps="30000/1001")
    assert d.kind == "ambiguous"


def test_pal_two_two_row_untested() -> None:
    ev = _base(repeated_percent=0.0)
    d = decide(ev, dominant_order="tff", standard="pal", stream_fps="25/1")
    assert (d.kind, d.action, d.output_fps, d.detected_pattern) == ("hard_telecine", "ivtc",
                                                                     "25/1", "2:2")


def test_decide_is_deterministic() -> None:
    for slug in SLUGS:
        assert _decide_fixture(slug)[0] == _decide_fixture(slug)[0]


# ---- through the stage: tables on disk -> recipe.json -----------------------------------------

DISC = "0123456789abcdef"


def _title_with_tables(tmp_path: Path, slug: str) -> Context:
    from dvdup.models import TitleInfo, Titles, TrackInfo, dump_model

    ctx = Context(work=tmp_path / "work", out=tmp_path / "out")
    disc = ctx.disc(DISC)
    title = disc.title(1)
    title.analysis.mkdir(parents=True)
    for name in ("flags.json", "idet.csv.gz", "idet_summary.txt", "match.csv.gz"):
        shutil.copy(PRIVATE_TITLES / slug / name, title.analysis / name)
    (title.analysis / "frames.json").write_text(
        '{"first_pts_ms": 0.0, "frames_rff": 1000, "frames_coded": 1000}\n', encoding="utf-8")
    (title.analysis / "stream.json").write_text(
        '{"width": 720, "height": 480, "sar": "8:9", "dar": "4:3", '
        '"r_frame_rate": "30000/1001", "duration_s": 100.0}\n', encoding="utf-8")
    tracks = [TrackInfo(id=0, type="video", codec="MPEG-1/2"),
              TrackInfo(id=1, type="audio", codec="AC-3", lang="eng")]
    info = TitleInfo(ix=1, length=100, duration_s=100.1, fps=29.97, kept=True,
                     output_name="Fixture", tracks=tracks)
    disc.titles_json.write_text(dump_model(Titles(disc_id=DISC, titles=[info])),
                                encoding="utf-8")
    return ctx


@pytest.mark.private_fixtures
def test_verify_only_rewrites_a_byte_identical_recipe(tmp_path: Path) -> None:
    from dvdup.stages.classify.stage import classify_title

    ctx = _title_with_tables(tmp_path, "hard_telecine-b")
    first = classify_title(ctx, DISC, 1, verify_only=True)
    path = ctx.disc(DISC).title(1).recipe
    text = path.read_text(encoding="utf-8")
    assert (first.cadence.kind, first.plan.action) == ("hard_telecine", "ivtc")
    assert first.cadence.evidence.thresholds_version == THRESHOLDS.version
    ctx.force = True
    classify_title(ctx, DISC, 1, verify_only=True)
    assert path.read_text(encoding="utf-8") == text
    assert first.output_name == "Fixture"
    assert [a.id for a in first.tracks.audio] == [1] and first.tracks.audio[0].default


@pytest.mark.private_fixtures
def test_verify_only_on_mixed_writes_manual_and_exits_2(tmp_path: Path) -> None:
    from dvdup.stages.classify.stage import classify_title

    ctx = _title_with_tables(tmp_path, "mixed-a")
    with pytest.raises(NeedsHumanError, match="v2"):
        classify_title(ctx, DISC, 1, verify_only=True)
    recipe = load_recipe(ctx.disc(DISC).title(1).recipe)
    assert (recipe.cadence.kind, recipe.plan.action) == ("mixed", "manual")
    assert len(recipe.cadence.evidence.residual_segments) == 76
    assert recipe.cadence.evidence.video_sourced_percent == pytest.approx(14.035, abs=0.01)


@pytest.mark.private_fixtures
def test_override_hybrid_is_left_untouched(tmp_path: Path) -> None:
    from dvdup.stages.classify.stage import classify_title

    ctx = _title_with_tables(tmp_path, "mixed-a")
    path = ctx.disc(DISC).title(1).recipe
    path.parent.mkdir(parents=True, exist_ok=True)
    segs = [Segment(start_s=1.0, end_s=2.0, start_frame=30, end_frame=60).model_dump()]
    human = make_recipe(**{"disc_id": DISC, "cadence.kind": "mixed", "cadence.override": True,
                           "plan.action": "hybrid",
                           "cadence.evidence": copy.deepcopy(
                               {"residual_segments": segs})})
    path.write_text(dump_recipe(human), encoding="utf-8")
    before = path.read_bytes()
    ctx.force = True
    kept = classify_title(ctx, DISC, 1, verify_only=True)
    assert path.read_bytes() == before
    assert kept.plan.action == "hybrid"
