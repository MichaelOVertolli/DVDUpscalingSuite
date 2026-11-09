"""A minimal ISO 9660 image writer for tests: a PVD, a root directory and one VIDEO_TS directory
of plain files. No path tables beyond their pointers, no UDF: enough for Stage 0's own reader and
size gate, not for libdvdread."""

from __future__ import annotations

import struct
from pathlib import Path

SECTOR = 2048


def _both16(v: int) -> bytes:
    return struct.pack("<H", v) + struct.pack(">H", v)


def _both32(v: int) -> bytes:
    return struct.pack("<I", v) + struct.pack(">I", v)


def _record(name: bytes, extent: int, size: int, directory: bool) -> bytes:
    body = (bytes([0]) + _both32(extent) + _both32(size) + bytes(7)
            + bytes([2 if directory else 0, 0, 0]) + _both16(1) + bytes([len(name)]) + name)
    body += b"\x00" if len(body) % 2 == 0 else b""  # the record length (body + 1) is even
    return bytes([len(body) + 1]) + body


def _sectors(n: int) -> int:
    return max(1, -(-n // SECTOR))


def build_iso(path: Path, files: dict[str, bytes], label: str = "TEST_DISC") -> Path:
    """Write `files` (name -> bytes) into VIDEO_TS/ of a new image at `path`."""
    root_lba, vts_lba = 20, 21
    lba = 22
    entries = []
    for name in sorted(files):
        entries.append((name, lba, files[name]))
        lba += _sectors(len(files[name]))
    total = lba
    vts = (_record(b"\x00", vts_lba, SECTOR, True) + _record(b"\x01", root_lba, SECTOR, True)
           + b"".join(_record(f"{n};1".encode(), e, len(d), False) for n, e, d in entries))
    root = (_record(b"\x00", root_lba, SECTOR, True) + _record(b"\x01", root_lba, SECTOR, True)
            + _record(b"VIDEO_TS", vts_lba, SECTOR, True))
    assert len(vts) <= SECTOR
    pvd = bytearray(SECTOR)
    pvd[0:7] = b"\x01CD001\x01"
    pvd[40:72] = label.encode().ljust(32)
    pvd[80:88] = _both32(total)
    pvd[120:124] = _both16(1)
    pvd[124:128] = _both16(1)
    pvd[128:132] = _both16(SECTOR)
    pvd[156:156 + 34] = _record(b"\x00", root_lba, SECTOR, True)
    term = bytearray(SECTOR)
    term[0:7] = b"\xffCD001\x01"
    image = bytearray(total * SECTOR)
    image[16 * SECTOR:17 * SECTOR] = pvd
    image[17 * SECTOR:18 * SECTOR] = term
    image[root_lba * SECTOR:root_lba * SECTOR + len(root)] = root
    image[vts_lba * SECTOR:vts_lba * SECTOR + len(vts)] = vts
    for _, extent, data in entries:
        image[extent * SECTOR:extent * SECTOR + len(data)] = data
    path.write_bytes(bytes(image))
    return path
