"""Pass 2: table parse, residual segments, run-length histogram, near-duplicates, the
duplicate-period score."""

from __future__ import annotations

import pytest

from dvdup.stages.classify.match import (
    MatchRow,
    duplicate_period_score,
    near_duplicates,
    pass2_stats,
    read_match_csv,
    residual_segments,
    run_length_histogram,
)
from tests.helpers import PRIVATE_TITLES, PUBLIC_TITLES, read_json


def test_residual_segments_merge_gaps_and_pad() -> None:
    fps = 30000 / 1001
    n = 30 * 30  # 30 s
    combed = [0] * n
    for second in (2, 4, 10):  # 2 and 4 merge across a 1-s gap; 10 stays apart
        start = int(second * fps) + 1
        for k in range(start, start + 10):
            combed[k] = 1
    segs = residual_segments(combed)
    assert [(s.start_s, s.end_s) for s in segs] == [(1.5, 5.5), (9.5, 11.5)]
    assert segs[0].start_frame == 45 and segs[0].end_frame == 165


def test_segment_padding_is_clamped_to_the_title() -> None:
    combed = [1] * 30 + [0] * 60
    (seg,) = residual_segments(combed)
    assert seg.start_s == 0.0 and seg.start_frame == 0


def test_run_length_histogram() -> None:
    assert run_length_histogram([1, 1, 0, 1, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1]) == {
        "1": 2, "2": 1, "10": 1}
    assert list(run_length_histogram([1] * 10 + [0] + [1] * 2)) == ["2", "10"]


def test_near_duplicate_boundary_is_inclusive() -> None:
    assert near_duplicates([100, 30, 100], 0.3) == [False, True, False]
    assert near_duplicates([100, 31, 100], 0.3) == [False, False, False]
    # the larger neighbour counts
    assert near_duplicates([100, 30, 10], 0.3) == [False, True, False]


def test_first_and_last_frames_never_qualify() -> None:
    assert near_duplicates([0, 100, 0], 0.3) == [False, False, False]


def test_one_in_two_repeats() -> None:
    td = [1000, 0] * 500
    nd = near_duplicates(td, 0.3)
    assert sum(nd) / len(nd) == pytest.approx(0.5, abs=0.002)
    assert duplicate_period_score(nd) == 0.0


def test_one_in_five_duplicates() -> None:
    td = [1000, 1000, 1000, 5, 1000] * 200
    nd = near_duplicates(td, 0.3)
    assert duplicate_period_score(nd) == pytest.approx(1.0, abs=0.01)


def test_duplicate_period_score_uses_full_windows_only() -> None:
    assert duplicate_period_score([True, False, False, False, False, True, False]) == 1.0
    assert duplicate_period_score([True, False]) is None


def test_stats_without_field_matching_leave_residual_empty() -> None:
    rows = [MatchRow(i, None, None, None, 0, 0, 1000 if i % 5 else 5) for i in range(50)]
    stats = pass2_stats(rows, field_matching=False, near_dup_ratio=0.3)
    assert stats.residual_percent is None and stats.residual_segments == []
    assert stats.duplicate_period_score == pytest.approx(0.9)


SLUGS = ["deinterlaced_telecine-a", "hard_telecine-a", "hard_telecine-b", "interlaced-a",
         "mixed-a", "progressive-a", "soft_telecine-a"]


@pytest.mark.private_fixtures
def test_real_tables_give_the_published_pass2_evidence() -> None:
    assert sorted(p.name for p in PRIVATE_TITLES.iterdir()) == SLUGS
    for slug in SLUGS:
        rows = read_match_csv(PRIVATE_TITLES / slug / "match.csv.gz")
        summary = read_json(PUBLIC_TITLES / slug / "summary.json")
        ev = summary["evidence"]
        stats = pass2_stats(rows, field_matching=True,
                            near_dup_ratio=summary["rules"]["near_dup_ratio"])
        assert len(rows) == summary["frames"]["pass2"], slug
        assert stats.residual_percent == ev["residual_percent"], slug
        assert [s.model_dump() for s in stats.residual_segments] == ev["residual_segments"]
        assert stats.combed_run_length_histogram == ev["combed_run_length_histogram"], slug
        assert stats.duplicate_period_score == ev["duplicate_period_score"], slug
        assert stats.near_duplicate_percent == ev["near_duplicate_percent"], slug
