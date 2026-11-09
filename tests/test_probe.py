"""Stage 1: lsdvd parse, NTSC duration correction, dedupe, play-all, too_short, multi-angle."""

from __future__ import annotations

from pathlib import Path

import pytest

from dvdup.stages.probe import classify_titles, parse_lsdvd
from tests.helpers import DISCS


def _titles(slug: str) -> dict[int, object]:
    data = parse_lsdvd((DISCS / slug / "lsdvd.yaml").read_text(encoding="utf-8"))
    return {t.ix: t for t in classify_titles(data, too_short_s=60.0)}


ALL_DISCS = ["film-a", "film-b", "music-a", "tv-a", "tv-b"]


def test_every_title_is_present_with_a_reason_or_kept() -> None:
    assert sorted(p.name for p in DISCS.iterdir()) == ALL_DISCS
    for slug in ALL_DISCS:
        data = parse_lsdvd((DISCS / slug / "lsdvd.yaml").read_text(encoding="utf-8"))
        titles = classify_titles(data, too_short_s=60.0)
        assert [t.ix for t in titles] == [t["ix"] for t in data["track"]]
        for t in titles:
            assert t.kept or t.rejected_reason is not None, (slug, t.ix)
            assert not (t.kept and t.rejected_reason is not None), (slug, t.ix)


def test_ntsc_duration_is_scaled_by_1001_over_1000() -> None:
    t = _titles("film-a")[1]
    assert t.length == pytest.approx(8173.3)
    assert t.duration_s == pytest.approx(8173.3 * 1001 / 1000)


def test_pal_duration_is_unchanged() -> None:
    text = _HAND.replace("'fps' : 29.97", "'fps' : 25.00").replace("'NTSC'", "'PAL'")
    t = classify_titles(parse_lsdvd(text), too_short_s=60.0)[0]
    assert t.duration_s == t.length == pytest.approx(120.0)


def test_duplicates_keep_the_title_with_more_chapters() -> None:
    t = _titles("film-a")
    assert t[13].kept
    assert {n: t[n].duplicate_of for n in (1, 14, 15)} == {1: 13, 14: 13, 15: 13}
    assert all(t[n].rejected_reason == "duplicate_of" for n in (1, 14, 15))
    assert t[6].kept  # same duration and cells, different size: not a duplicate
    assert (t[22].duplicate_of, t[23].duplicate_of, t[24].duplicate_of) == (19, 20, 21)


def test_same_duration_different_content_both_kept() -> None:
    t = _titles("music-a")
    assert t[11].length == t[19].length == pytest.approx(115.033)
    assert t[11].kept and t[19].kept


def test_play_all_is_rejected() -> None:
    tv = _titles("tv-b")
    assert tv[5].rejected_reason == "play_all"
    assert all(tv[n].kept for n in (1, 2, 3, 4))
    film = _titles("film-b")
    assert film[13].rejected_reason == "play_all"
    assert film[4].kept  # its duration is a sum of other titles, but they share no cells


def test_too_short() -> None:
    t = _titles("film-a")
    assert t[2].rejected_reason == "too_short"
    assert not t[2].kept


def test_kept_titles_keep_disc_order() -> None:
    kept = [n for n, t in _titles("tv-b").items() if t.kept]  # type: ignore[attr-defined]
    assert kept == sorted(kept)
    assert kept[:4] == [1, 2, 3, 4]


_HAND = """lsdvd = {
  'device' : 'hand',
  'title' : 'hand',
  'track' : [
    {
      'ix' : 1,
      'length' : 120.000,
      'vts' : 1,
      'ttn' : 1,
      'fps' : 29.97,
      'format' : 'NTSC',
      'aspect' : '4/3',
      'width' : 720,
      'height' : 480,
      'angles' : 3,
      'audio' : [],
      'chapter' : [{'ix' : 1, 'length' : 120.0, 'startcell' : 1}],
      'cell' : [{'ix' : 1, 'length' : 120.0, 'first_sector' : 0, 'last_sector' : 999}],
      'subp' : [],
    },
  ],
  'longest_track' : 1,
}
"""


def test_multi_angle_is_kept_for_review() -> None:
    t = classify_titles(parse_lsdvd(_HAND), too_short_s=60.0)[0]
    assert t.kept and t.needs_review and t.angles == 3
    assert t.rejected_reason is None


def test_lsdvd_text_must_be_the_dict_literal(tmp_path: Path) -> None:
    with pytest.raises(Exception, match="lsdvd"):
        parse_lsdvd("garbage")


def test_a_track_without_its_length_is_a_clear_error() -> None:
    from dvdup.errors import DvdupError

    data = parse_lsdvd("lsdvd = {'track': [{'ix': 1, 'fps': 29.97}]}")
    with pytest.raises(Exception) as info:
        classify_titles(data, too_short_s=60.0)
    assert isinstance(info.value, DvdupError), repr(info.value)
    assert "lsdvd" in str(info.value) and "'length'" in str(info.value)
