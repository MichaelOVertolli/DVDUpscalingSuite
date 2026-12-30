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


# ---- rejected_reason "unrescued": cells overlapping a hole of a partial image (D29) ------------

# tv-b's VTS 1: title 1 ends at sector 943190, title 2 starts at 943191, play-all title 5 spans
# both; title 8 is VTS 4's only title (cells from sector 0).
TV_B_RUNS = {"01": [(943191, 943200)], "04": [(0, 0)]}


def test_titles_overlapping_unread_sectors_are_refused() -> None:
    data = parse_lsdvd((DISCS / "tv-b" / "lsdvd.yaml").read_text(encoding="utf-8"))
    t = {x.ix: x for x in classify_titles(data, too_short_s=60.0, zero_runs=TV_B_RUNS)}
    assert {n for n, x in t.items() if x.rejected_reason == "unrescued"} == {2, 5, 8}
    assert not any(t[n].kept for n in (2, 5, 8))
    assert t[1].kept  # its cells end one sector before the run
    assert t[3].kept and t[4].kept


def test_without_zero_runs_nothing_changes() -> None:
    data = parse_lsdvd((DISCS / "tv-b" / "lsdvd.yaml").read_text(encoding="utf-8"))
    before = classify_titles(data, too_short_s=60.0)
    assert classify_titles(data, too_short_s=60.0, zero_runs={}) == before
    assert classify_titles(data, too_short_s=60.0, zero_runs=None) == before


def _track(ix: int, chapters: int, first: int, last: int) -> str:
    chapter = ", ".join(f"{{'ix': {n}}}" for n in range(1, chapters + 1))
    return (f"{{'ix': {ix}, 'length': 120.0, 'vts': 1, 'fps': 29.97, 'chapter': [{chapter}], "
            f"'cell': [{{'ix': 1, 'first_sector': {first}, 'last_sector': {last}}}]}}")


# Title 2 is a copy of title 1 elsewhere in the VTS (same length, cell count and size; fewer
# chapters), so without a hole it is title 1's duplicate.
_COPIES = f"lsdvd = {{'track': [{_track(1, 3, 0, 999)}, {_track(2, 1, 1000, 1999)}]}}"


def test_a_duplicate_of_a_refused_title_is_judged_against_kept_titles_only() -> None:
    data = parse_lsdvd(_COPIES)
    plain = classify_titles(data, too_short_s=60.0)
    assert [(x.kept, x.duplicate_of) for x in plain] == [(True, None), (False, 1)]
    t = classify_titles(data, too_short_s=60.0, zero_runs={"01": [(10, 10)]})
    assert [(x.kept, x.rejected_reason, x.duplicate_of) for x in t] == [
        (False, "unrescued", None), (True, None, None)]


def test_probe_prints_one_line_per_refused_title(tmp_path: Path,
                                                capsys: pytest.CaptureFixture[str]) -> None:
    from dvdup.context import Context
    from dvdup.models import Titles
    from dvdup.stages.probe import probe
    from tests.disc_json import write_zero_runs
    from tests.fakes import FakeRunner, ok

    text = (DISCS / "tv-b" / "lsdvd.yaml").read_text(encoding="utf-8")
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out",
                  runner=FakeRunner(lambda tool, args, stdout: ok(args, text)))
    disc_id = "0123456789abcdef"
    ctx.disc(disc_id).video_ts.mkdir(parents=True)
    write_zero_runs(ctx.disc(disc_id).disc_json, disc_id, TV_B_RUNS)
    titles = probe(ctx, disc_id)
    out = capsys.readouterr().out.splitlines()
    tail = "(ingested with --allow-unrescued)"
    assert [line for line in out if "refused" in line] == [
        f"title 2: refused, its cells overlap unread sectors 943191\u2013943200 of VTS_01 {tail}",
        f"title 5: refused, its cells overlap unread sectors 943191\u2013943200 of VTS_01 {tail}",
        f"title 8: refused, its cells overlap unread sectors 0\u20130 of VTS_04 {tail}",
    ]
    saved = Titles.model_validate_json(ctx.disc(disc_id).titles_json.read_text(encoding="utf-8"))
    assert saved == titles
    assert [x.ix for x in saved.titles if x.rejected_reason == "unrescued"] == [2, 5, 8]


# ---- integration: dvdauthor VIDEO_TS, real lsdvd ----------------------------------------------


def _nav_pack_lbn(vob: bytes, sector: int) -> int | None:
    """A NAV pack's own logical block number (DSI nv_pck_lbn, relative to the title VOB set), or
    None when `sector` is not a NAV pack (pack header, system header, PCI, then DSI at 0x400)."""
    s = vob[sector * 2048:(sector + 1) * 2048]
    if (s[:4], s[14:18], s[0x26:0x2A], s[0x400:0x404], s[0x406]) != (
            b"\x00\x00\x01\xba", b"\x00\x00\x01\xbb", b"\x00\x00\x01\xbf",
            b"\x00\x00\x01\xbf", 1):
        return None
    return int.from_bytes(s[0x40B:0x40F], "big")


@pytest.mark.integration
def test_lsdvd_cells_count_from_the_title_vob_set_and_a_hole_refuses_its_title(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    import dataclasses

    from dvdup.context import Context
    from dvdup.stages import probe as probe_mod
    from dvdup.stages.ingest import ingest, scan_vobs
    from tests.disc_json import write_zero_runs
    from tests.dvd_structure import build_one_titleset

    monkeypatch.setattr(probe_mod, "THRESHOLDS",
                        dataclasses.replace(probe_mod.THRESHOLDS, too_short_s=1.0))
    root = build_one_titleset(tmp_path / "disc", [4.0, 5.0])
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out")
    disc_id = ingest(ctx, root)
    disc = ctx.disc(disc_id)
    assert [t.kept for t in probe_mod.probe(ctx, disc_id).titles] == [True, True]

    # The alignment: lsdvd's cells, in sectors of the title VOB set (one part here).
    data = probe_mod.parse_lsdvd((disc.path / "lsdvd.txt").read_text(encoding="utf-8"))
    cells = {int(t["ix"]): [(int(c["first_sector"]), int(c["last_sector"])) for c in t["cell"]]
             for t in data["track"]}
    assert sorted(cells) == [1, 2]
    parts = sorted(disc.video_ts.glob("VTS_01_[1-9].VOB"))
    assert [p.name for p in parts] == ["VTS_01_1.VOB"]
    vob = parts[0].read_bytes()
    assert cells[1][0][0] == 0
    assert cells[2][0][0] == cells[1][-1][1] + 1
    assert cells[2][-1][1] == len(vob) // 2048 - 1
    starts = [a for t in (1, 2) for a, _ in cells[t]]
    assert len(starts) == 4
    assert [_nav_pack_lbn(vob, a) for a in starts] == starts

    # A hole strictly inside title 2, starting one sector after its first: title 1 ends two
    # sectors before it.
    first = cells[2][0][0] + 1
    hole = (first, first + 2)
    assert cells[2][0][0] < hole[0] and hole[1] < cells[2][0][1]
    data_with_hole = bytearray(vob)
    data_with_hole[hole[0] * 2048:(hole[1] + 1) * 2048] = bytes((hole[1] - hole[0] + 1) * 2048)
    parts[0].write_bytes(bytes(data_with_hole))
    scrambled, runs = scan_vobs(disc.video_ts, zero_runs=True)
    assert (scrambled, runs) == (0, {"01": [hole]})
    assert runs is not None
    write_zero_runs(disc.disc_json, disc_id, runs)

    ctx.force = True
    capsys.readouterr()
    titles = probe_mod.probe(ctx, disc_id).titles
    assert [(t.ix, t.kept, t.rejected_reason) for t in titles] == [
        (1, True, None), (2, False, "unrescued")]
    assert (f"title 2: refused, its cells overlap unread sectors {hole[0]}\u2013{hole[1]} of "
            "VTS_01 (ingested with --allow-unrescued)") in capsys.readouterr().out
