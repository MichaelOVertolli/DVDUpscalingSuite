"""A minimal sparse UDF disc image for tests: an anchor (AVDP) at sector 256, a main volume
descriptor sequence holding a Partition Descriptor and a Terminating Descriptor, and chosen
non-zero sectors. Only the fields `riplib.udf_partition_end` reads are filled in (ECMA-167 3/7.2
tag identifier, 3/10.2 main VDS extent, 3/10.5 partition start and length); no checksums, no
file system. Every other sector is zero."""

from __future__ import annotations

import struct
from collections.abc import Iterable
from pathlib import Path

SECTOR = 2048
AVDP_SECTOR = 256
VDS_SECTOR = 32
VDS_LENGTH = 16 * SECTOR

TAG_PRIMARY_VD = 1
TAG_AVDP = 2
TAG_PARTITION = 5
TAG_TERMINATING = 8


def _descriptor(tag: int) -> bytearray:
    sector = bytearray(SECTOR)
    struct.pack_into("<H", sector, 0, tag)
    return sector


def write_udf_image(
    path: Path,
    *,
    sectors: int,
    partition_start: int,
    partition_length: int,
    nonzero: Iterable[int] = (),
    avdp: bool = True,
) -> Path:
    """Write a ``sectors``-long sparse image whose UDF partition covers
    ``partition_start .. partition_start + partition_length - 1``; each sector in ``nonzero`` gets
    one non-zero byte (in its last byte, so a check must read the whole sector)."""
    with path.open("wb") as f:
        f.truncate(sectors * SECTOR)
        f.seek(VDS_SECTOR * SECTOR)
        f.write(_descriptor(TAG_PRIMARY_VD))
        partition = _descriptor(TAG_PARTITION)
        struct.pack_into("<II", partition, 188, partition_start, partition_length)
        f.write(partition)
        f.write(_descriptor(TAG_TERMINATING))
        if avdp:
            anchor = _descriptor(TAG_AVDP)
            struct.pack_into("<II", anchor, 16, VDS_LENGTH, VDS_SECTOR)
            f.seek(AVDP_SECTOR * SECTOR)
            f.write(anchor)
        for sector in nonzero:
            f.seek(sector * SECTOR + SECTOR - 1)
            f.write(b"\x01")
    return path
