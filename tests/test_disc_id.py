"""disc_id from the IFO files; the volume label at ISO offset 32808."""

from __future__ import annotations

import os
from pathlib import Path

from dvdup.stages.ingest import compute_disc_id, volume_label


def _ifos(root: Path, files: dict[str, bytes]) -> Path:
    vts = root / "VIDEO_TS"
    vts.mkdir(parents=True)
    for name, data in files.items():
        (vts / name).write_bytes(data)
    return vts


IFOS = {"VIDEO_TS.IFO": b"vmg" * 100, "VTS_01_0.IFO": b"vts1" * 50, "VTS_02_0.IFO": b"vts2"}


def test_disc_id_is_16_hex(tmp_path: Path) -> None:
    disc_id = compute_disc_id(_ifos(tmp_path, IFOS))
    assert len(disc_id) == 16
    int(disc_id, 16)


def test_disc_id_independent_of_file_creation_order(tmp_path: Path) -> None:
    a = _ifos(tmp_path / "a", IFOS)
    b = _ifos(tmp_path / "b", dict(reversed(list(IFOS.items()))))
    os.utime(b / "VTS_01_0.IFO", ns=(1, 1))
    assert compute_disc_id(a) == compute_disc_id(b)


def test_disc_id_ignores_vobs_and_bups_but_not_ifo_content(tmp_path: Path) -> None:
    a = _ifos(tmp_path / "a", IFOS)
    b = _ifos(tmp_path / "b", {**IFOS, "VTS_01_1.VOB": b"\x00" * 10, "VTS_01_0.BUP": b"x"})
    c = _ifos(tmp_path / "c", {**IFOS, "VTS_02_0.IFO": b"vts3"})
    assert compute_disc_id(a) == compute_disc_id(b)
    assert compute_disc_id(a) != compute_disc_id(c)


def test_name_and_length_are_part_of_the_hash(tmp_path: Path) -> None:
    # moving bytes between two files keeps the concatenation but changes the id
    a = _ifos(tmp_path / "a", {"VIDEO_TS.IFO": b"ab", "VTS_01_0.IFO": b"c"})
    b = _ifos(tmp_path / "b", {"VIDEO_TS.IFO": b"a", "VTS_01_0.IFO": b"bc"})
    assert compute_disc_id(a) != compute_disc_id(b)


def _iso_header(tmp_path: Path, label: bytes) -> Path:
    iso = tmp_path / "disc.iso"
    data = bytearray(32768 + 2048)
    data[32768:32774] = b"\x01CD001"
    data[32808:32808 + len(label)] = label
    iso.write_bytes(bytes(data))
    return iso


def test_label_at_offset_32808(tmp_path: Path) -> None:
    label = b"THE_DISC_LABEL".ljust(32, b" ")
    assert volume_label(_iso_header(tmp_path, label)) == "THE_DISC_LABEL"


def test_bad_label_bytes_are_replaced(tmp_path: Path) -> None:
    label = b"BAD\xff\xfeLABEL".ljust(32, b" ")
    assert volume_label(_iso_header(tmp_path, label)) == "BAD��LABEL"
