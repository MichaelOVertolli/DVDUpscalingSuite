"""Pass 1: metadata=print parse, per-frame table, statistics, segments, the summary trap."""

from __future__ import annotations

import pytest

from dvdup.stages.classify.idet import (
    IdetRow,
    interlaced_segments,
    parse_idet_summary,
    parse_metadata_print,
    pass1_stats,
    read_idet_csv,
)
from tests.helpers import PRIVATE_TITLES, PUBLIC_TITLES, read_json

PRINT = """frame:0    pts:0       pts_time:0
lavfi.idet.repeated.current_frame=neither
lavfi.idet.single.current_frame=undetermined
lavfi.idet.multiple.current_frame=undetermined
frame:1    pts:1001    pts_time:0.0333667
lavfi.idet.repeated.current_frame=top
lavfi.idet.single.current_frame=tff
lavfi.idet.multiple.current_frame=tff
lavfi.idet.repeated.neither=1.00
frame:2    pts:2002    pts_time:0.0667333
lavfi.idet.single.current_frame=progressive
lavfi.idet.multiple.current_frame=bff
lavfi.idet.repeated.current_frame=bottom
"""


def test_metadata_print_parse() -> None:
    rows = list(parse_metadata_print(PRINT.splitlines()))
    assert rows == [
        IdetRow(0, "0", "undetermined", "undetermined", "neither"),
        IdetRow(1, "0.0333667", "tff", "tff", "top"),
        IdetRow(2, "0.0667333", "progressive", "bff", "bottom"),
    ]


def test_statistics_on_a_constructed_table() -> None:
    rows = [IdetRow(i, str(i / 10), "x", m, r) for i, (m, r) in enumerate(
        [("tff", "top"), ("tff", "neither"), ("bff", "bottom"), ("progressive", "neither"),
         ("undetermined", "neither"), ("tff", "neither"), ("progressive", "neither"),
         ("progressive", "neither"), ("progressive", "neither"), ("progressive", "neither")])]
    stats = pass1_stats(rows)
    assert stats.interlaced_percent == 40.0
    assert stats.repeated_percent == 20.0
    assert stats.field_order_consistency == 0.75
    assert (stats.multi_tff, stats.multi_bff, stats.dominant_order) == (3, 1, "tff")


def test_order_tie_is_tff_and_no_combing_has_no_consistency() -> None:
    rows = [IdetRow(0, "0", "", "tff", ""), IdetRow(1, "0.1", "", "bff", "")]
    assert pass1_stats(rows).dominant_order == "tff"
    flat = pass1_stats([IdetRow(0, "0", "", "progressive", "neither")])
    assert flat.field_order_consistency is None and flat.interlaced_percent == 0.0


def test_interlaced_segments_buckets_and_merge() -> None:
    # 1-s pts buckets: 0 s clean, 1-2 s combed (merged), 3 s 50% (counts), 4 s 25%, 5 s combed
    def frames(second: int, combed: int, total: int = 4) -> list[IdetRow]:
        return [IdetRow(0, str(second + k / total), "", "tff" if k < combed else "progressive",
                        "") for k in range(total)]

    rows = [*frames(0, 0), *frames(1, 4), *frames(2, 3), *frames(3, 2), *frames(4, 1),
            *frames(5, 4)]
    rows = [IdetRow(i, r.pts_time, r.single, r.multiple, r.repeated) for i, r in enumerate(rows)]
    segs = interlaced_segments(rows)
    assert [(s.start_s, s.end_s, s.start_frame, s.end_frame) for s in segs] == [
        (1.0, 4.0, 4, 16), (5.0, 6.0, 20, 24)]


ZEROED_FIRST = """[Parsed_idet_0 @ 0x1] Repeated Fields: Neither:     0 Top:     0 Bottom:     0
[Parsed_idet_0 @ 0x1] Single frame detection: TFF:     0 BFF:     0 Progressive:     0 Undetermined:     0
[Parsed_idet_0 @ 0x1] Multi frame detection: TFF:     0 BFF:     0 Progressive:     0 Undetermined:     0
[Parsed_idet_0 @ 0x2] Repeated Fields: Neither:   900 Top:    50 Bottom:    50
[Parsed_idet_0 @ 0x2] Single frame detection: TFF:   600 BFF:     1 Progressive:   300 Undetermined:    99
[Parsed_idet_0 @ 0x2] Multi frame detection: TFF:   700 BFF:     2 Progressive:   290 Undetermined:     8
"""


def test_summary_parser_takes_the_last_block() -> None:
    s = parse_idet_summary(ZEROED_FIRST)
    assert s["repeated"] == {"neither": 900, "top": 50, "bottom": 50}
    assert s["multiple"] == {"tff": 700, "bff": 2, "progressive": 290, "undetermined": 8}
    assert s["single"]["tff"] == 600


SLUGS = ["deinterlaced_telecine-a", "hard_telecine-a", "hard_telecine-b", "interlaced-a",
         "mixed-a", "progressive-a", "soft_telecine-a"]


@pytest.mark.private_fixtures
def test_real_capture_parses_to_the_published_pass1_evidence() -> None:
    assert sorted(p.name for p in PRIVATE_TITLES.iterdir()) == SLUGS
    for slug in SLUGS:
        rows = read_idet_csv(PRIVATE_TITLES / slug / "idet.csv.gz")
        summary = read_json(PUBLIC_TITLES / slug / "summary.json")
        ev = summary["evidence"]
        stats = pass1_stats(rows)
        assert len(rows) == summary["frames"]["pass1"], slug
        assert stats.interlaced_percent == ev["interlaced_percent"], slug
        assert stats.repeated_percent == ev["repeated_percent"], slug
        assert stats.field_order_consistency == ev["field_order_consistency"], slug
        assert stats.dominant_order == summary["field_order"]["dominant"], slug
        assert [s.model_dump() for s in interlaced_segments(rows)] == ev["interlaced_segments"]
        # the real double-summary trap: a zeroed first block, then the real one
        text = (PRIVATE_TITLES / slug / "idet_summary.txt").read_text(encoding="utf-8")
        assert text.count("Multi frame detection") == 2
        last = parse_idet_summary(text)["multiple"]
        assert (last["tff"], last["bff"]) == (stats.multi_tff, stats.multi_bff), slug
