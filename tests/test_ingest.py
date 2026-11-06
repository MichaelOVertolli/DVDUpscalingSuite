"""Stage 0 checks that need no disc: ISO size gate, scrambled sectors, the CSS log."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from dvdup.errors import DvdupError
from dvdup.stages.ingest import check_iso_size, count_scrambled, css_key_source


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
