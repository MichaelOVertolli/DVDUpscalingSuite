"""Stage 0 checks that need no disc: ISO size gate, scrambled sectors, the CSS log."""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

import pytest

from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.stages.ingest import (
    check_iso_size,
    count_scrambled,
    css_key_source,
    ingest,
    scan_vobs,
)
from tests.fakes import FakeRunner, ok
from tests.helpers import read_json
from tests.iso9660 import build_iso


def _iso(tmp_path: Path, volume_sectors: int, extra: bytes) -> Path:
    iso = tmp_path / "x.iso"
    data = bytearray(volume_sectors * 2048)
    data[32768:32774] = b"\x01CD001"
    data[32768 + 80:32768 + 84] = struct.pack("<I", volume_sectors)
    iso.write_bytes(bytes(data) + extra)
    return iso


def test_iso_size_exact_and_zero_padded_pass(tmp_path: Path) -> None:
    assert check_iso_size(_iso(tmp_path, 20, b"")) == (20 * 2048, 20 * 2048, 0)
    assert check_iso_size(_iso(tmp_path, 20, b"\x00" * 4096)) == (22 * 2048, 20 * 2048, 2)


def test_iso_short_or_nonzero_tail_fails(tmp_path: Path) -> None:
    iso = _iso(tmp_path, 20, b"")
    iso.write_bytes(iso.read_bytes()[:-2048])
    with pytest.raises(DvdupError, match="short"):
        check_iso_size(iso)
    with pytest.raises(DvdupError, match="non-zero"):
        check_iso_size(_iso(tmp_path, 20, b"\x00" * 2047 + b"\x01"))


def _sector(stream_id: int, scrambling: int) -> bytes:
    s = bytearray(2048)
    s[0:4] = b"\x00\x00\x01\xba"
    s[0x11] = stream_id
    s[0x14] = scrambling << 4
    return bytes(s)


def test_scrambled_sector_count(tmp_path: Path) -> None:
    vob = tmp_path / "VTS_01_1.VOB"
    vob.write_bytes(_sector(0xE0, 0) + _sector(0xE0, 1) + _sector(0xBD, 3) + _sector(0xC3, 2)
                    + _sector(0xBE, 1) + b"\x00" * 2048)
    assert count_scrambled(vob) == 3


def test_css_log_sources() -> None:
    assert css_key_source("libdvdcss debug: key found in cache\n") == "cache"
    assert css_key_source("libdvdcss debug: cracking title key\nfound key\n") == "cracked"
    assert css_key_source("libdvdcss debug: no keys\n") == "unscrambled"
    with pytest.raises(DvdupError, match="Error cracking"):
        css_key_source("libdvdcss error: Error cracking CSS key for title 3\n")


def test_windows_rip_mapfile_beside_the_raw_iso_is_checked(tmp_path: Path) -> None:
    # rip_disc.ps1 writes <stem>.raw.iso next to <stem>.map (not <stem>.raw.map)
    iso = _iso(tmp_path, 20, b"").rename(tmp_path / "X.raw.iso")
    (tmp_path / "X.map").write_text("# Mapfile\n0x00000000 +\n0x00000000 0x00008000 +\n"
                                    "0x00008000 0x00000800 -\n0x00008800 0x00001000 +\n",
                                    encoding="utf-8")
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out", runner=FakeRunner())
    with pytest.raises(DvdupError, match="2048 bytes were never rescued"):
        ingest(ctx, iso)


DISC_FILES = {"VIDEO_TS.IFO": b"DVDVIDEO-VMG" + bytes(500), "VIDEO_TS.BUP": b"DVDVIDEO-VMG",
              "VTS_01_0.IFO": b"DVDVIDEO-VTS" + bytes(300), "VTS_01_1.VOB": bytes(2048)}


def _dvdbackup(files: dict[str, bytes] = DISC_FILES, *extra: Any) -> FakeRunner:
    """dvdbackup -M -i ISO -o OUT -n NAME -> OUT/NAME/VIDEO_TS with the disc's files."""
    def handler(tool: str, args: list[str], stdout: Path | None) -> Any:
        if tool != "dvdbackup":
            return None
        vts = Path(args[args.index("-o") + 1]) / args[args.index("-n") + 1] / "VIDEO_TS"
        vts.mkdir(parents=True)
        for name, data in files.items():
            (vts / name).write_bytes(data)
        return ok(args)

    return FakeRunner(handler, *extra)


def test_reingesting_an_iso_returns_before_dvdbackup(tmp_path: Path) -> None:
    from dvdup.stages.ingest import compute_disc_id

    plain = tmp_path / "plain" / "VIDEO_TS"
    plain.mkdir(parents=True)
    for name, data in DISC_FILES.items():
        (plain / name).write_bytes(data)
    iso = build_iso(tmp_path / "disc.iso", DISC_FILES)
    runner = _dvdbackup()
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out", runner=runner)
    first = ingest(ctx, iso)
    assert first == compute_disc_id(plain)
    assert ingest(ctx, iso) == first
    assert len(runner.calls_of("dvdbackup")) == 1
    assert list((tmp_path / "work" / "_incoming").iterdir()) == []


# ---- --allow-unrescued: a partial image (D29) ---------------------------------------------------

PACK = b"\x00\x00\x01\xba" + bytes(2044)
ZERO = bytes(2048)

# '-' at sector 16, '*' over sectors 18-20: 8192 bytes never rescued.
PARTIAL_MAP = ("# Mapfile\n0x00000000 +\n0x00000000 0x00008000 +\n0x00008000 0x00000800 -\n"
               "0x00008800 0x00000800 +\n0x00009000 0x00001800 *\n0x0000A800 0x00001000 +\n")

# A title VOB set with a hole at its sectors 1-2, and all-zero menu VOBs that are not scanned.
PARTIAL_FILES = {**DISC_FILES, "VIDEO_TS.VOB": ZERO, "VTS_01_0.VOB": ZERO * 2,
                 "VTS_01_1.VOB": PACK + ZERO * 2 + PACK}


def _partial_iso(tmp_path: Path) -> Path:
    iso = build_iso(tmp_path / "X.raw.iso", PARTIAL_FILES)
    (tmp_path / "X.map").write_text(PARTIAL_MAP, encoding="utf-8")
    return iso


def test_allow_unrescued_ingests_a_partial_iso_and_records_its_holes(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    iso = _partial_iso(tmp_path)
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out", runner=_dvdbackup(PARTIAL_FILES))
    disc_id = ingest(ctx, iso, allow_unrescued=True)
    facts = read_json(ctx.disc(disc_id).disc_json)
    assert facts["allow_unrescued"] is True
    assert facts["ddrescue_unrecovered_bytes"] == 8192
    assert facts["unrescued_sector_ranges"] == [[16, 16], [18, 20]]
    assert facts["vob_zero_runs"] == {"01": [[1, 2]]}
    err = capsys.readouterr().err
    assert "warning" in err and "8192 bytes" in err and "16\u201316, 18\u201320" in err


def test_allow_unrescued_changes_nothing_for_a_directory(tmp_path: Path) -> None:
    root = tmp_path / "disc" / "VIDEO_TS"
    root.mkdir(parents=True)
    for name, data in PARTIAL_FILES.items():
        (root / name).write_bytes(data)
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out", runner=FakeRunner())
    facts = read_json(ctx.disc(ingest(ctx, root.parent, allow_unrescued=True)).disc_json)
    assert facts["input_kind"] == "directory"
    assert [facts.get(k) for k in ("allow_unrescued", "unrescued_sector_ranges",
                                   "vob_zero_runs")] == [None, None, None]


def test_zero_run_scan_counts_a_title_set_across_its_parts(tmp_path: Path) -> None:
    vts = tmp_path / "VIDEO_TS"
    vts.mkdir()
    files = {"VIDEO_TS.VOB": ZERO, "VTS_01_0.VOB": ZERO * 3,
             "VTS_01_1.VOB": PACK + PACK + ZERO + ZERO, "VTS_01_2.VOB": ZERO + PACK + ZERO,
             "VTS_02_1.VOB": PACK + ZERO + ZERO + _sector(0xE0, 1)}
    for name, data in files.items():
        (vts / name).write_bytes(data)
    assert scan_vobs(vts, zero_runs=True) == (1, {"01": [(2, 4), (6, 6)], "02": [(1, 2)]})
    assert scan_vobs(vts, zero_runs=False) == (1, None)


def test_run_passes_allow_unrescued_to_ingest_and_lists_the_refused_title(
        tmp_path: Path) -> None:
    from dvdup.stages.run import run_disc

    lsdvd = ("lsdvd = {'track': [{'ix': 1, 'length': 120.0, 'vts': 1, 'fps': 29.97, "
             "'chapter': [{'ix': 1}], 'cell': [{'ix': 1, 'first_sector': 0, "
             "'last_sector': 3}]}]}\n")

    def lsdvd_handler(tool: str, args: list[str], stdout: Path | None) -> Any:
        return ok(args, lsdvd) if tool == "lsdvd" else None

    ctx = Context(work=tmp_path / "work", out=tmp_path / "out",
                  runner=_dvdbackup(PARTIAL_FILES, lsdvd_handler))
    results = run_disc(ctx, str(_partial_iso(tmp_path)), allow_unrescued=True)
    assert [(r.title, r.status) for r in results] == [(1, "refused")]
    assert "unrescued" in results[0].detail
