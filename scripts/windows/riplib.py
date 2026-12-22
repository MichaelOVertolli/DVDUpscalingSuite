"""Pure helpers for the Windows ISO tooling (plan D15), plus the thin CLI the PowerShell scripts call.

Stdlib only. The PowerShell scripts run it as

    uv run --no-project --python 3.12 python -I scripts/windows/riplib.py <command> ...

Every decision (PVD parsing, ddrescue totals, the rip gates, key-cache comparison, the triage
verdict) lives in the functions below; the PowerShell side only runs tools and passes files in.
Commands print JSON (or, for `triage`, one line) on stdout and exit 1 on a failed gate or bad input.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import struct
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

SECTOR = 2048
PVD_OFFSET = 16 * SECTOR

# The five ddrescue block states, keyed by the mapfile status character.
MAP_STATUS = {
    "+": "rescued",
    "?": "non_tried",
    "*": "non_trimmed",
    "/": "non_scraped",
    "-": "bad_sector",
}
UNRESCUED = ("non_tried", "non_trimmed", "non_scraped", "bad_sector")

# Triage thresholds (plan Unit 1 step 0). Hints for picking discs, not the classifier.
SOFT_RFF_MIN_PCT = 30.0
PROGRESSIVE_RFF_MAX_PCT = 5.0
INTERLACED_MIN_PCT = 5.0
HARD_REPEATED_MIN_PCT = 10.0


# --- ISO 9660 primary volume descriptor --------------------------------------------------------


@dataclass(frozen=True)
class Pvd:
    label: str
    serial: str
    volume_bytes: int


def parse_pvd(sector16: bytes) -> Pvd:
    """Parse sector 16 of a disc or image: volume label, creation-date serial, volume size.

    The serial is the 16-character volume creation date at offset 813, the field libdvdcss uses in
    its key-cache directory name. The volume size is the little-endian uint32 at offset 80 x 2048.
    """
    if len(sector16) < SECTOR:
        raise ValueError(f"PVD sector is {len(sector16)} bytes, expected {SECTOR}")
    if sector16[0] != 1 or sector16[1:6] != b"CD001":
        raise ValueError("sector 16 is not an ISO 9660 primary volume descriptor")
    label = sector16[40:72].decode("ascii", "replace").strip(" \x00")
    serial = sector16[813:829].decode("ascii", "replace")
    blocks = struct.unpack_from("<I", sector16, 80)[0]
    return Pvd(label=label, serial=serial, volume_bytes=blocks * SECTOR)


def image_cache_dirname(label: str, serial: str) -> str:
    """The key-cache directory name libdvdcss looks up for an image file (zero disc key)."""
    return f"{label}-{serial}-0000000000"


_STEM_DISALLOWED = re.compile(r"[^A-Za-z0-9 ._'()&,-]")


def safe_stem(name: str) -> str:
    """A file stem from a volume label or a user-given name, with the dvdup filename whitelist.

    Characters outside ``[A-Za-z0-9 ._'()&,-]`` become ``_``; runs of spaces collapse; leading
    ``-``/``.`` and trailing ``.``/space are stripped; at most 200 characters; never empty.
    """
    stem = _STEM_DISALLOWED.sub("_", name)
    stem = re.sub(" +", " ", stem).strip()
    stem = stem.lstrip("-. ")
    stem = stem[:200].rstrip(". ")
    if not stem:
        raise ValueError(f"{name!r} leaves no usable file name")
    return stem


GENERIC_LABELS = frozenset({"DVD_VIDEO", "DVDVIDEO", "DVD", "VIDEO_TS", "DISC"})


def is_generic_label(label: str) -> bool:
    """True for a volume label that does not name the disc: an authoring tool's default (any case)
    or one that `safe_stem` cannot turn into a file name. Such a disc needs ``-Name``."""
    if label.strip().upper() in GENERIC_LABELS:
        return True
    try:
        safe_stem(label)
    except ValueError:
        return True
    return False


# --- ddrescue ----------------------------------------------------------------------------------

_T_LINE = re.compile(
    r"^\s*(non-tried|rescued|non-trimmed|non-scraped|bad-sector):\s*(\d+)\s*"
    r"(B|[kMGTPEZYRQ]B|[KMGTPEZYRQ]iB)\s*,",
    re.MULTILINE,
)
_SI = "kMGTPEZYRQ"
_BINARY = "KMGTPEZYRQ"


def _unit_bytes(unit: str) -> int:
    if unit == "B":
        return 1
    if unit.endswith("iB"):
        return int(1024 ** (_BINARY.index(unit[0]) + 1))
    return int(1000 ** (_SI.index(unit[0]) + 1))


def parse_ddrescuelog_t(text: str) -> dict[str, int]:
    """Parse `ddrescuelog -t` output into byte totals.

    ddrescuelog rounds to the display unit (8393 MB), so these totals are for display; zero is
    still exact, but the gates use the mapfile's exact sizes (`parse_mapfile`).
    """
    totals: dict[str, int] = {}
    for match in _T_LINE.finditer(text):
        key = match.group(1).replace("-", "_")
        totals[key] = int(match.group(2)) * _unit_bytes(match.group(3))
    missing = [key for key in ("rescued", *UNRESCUED) if key not in totals]
    if missing:
        raise ValueError(f"ddrescuelog -t output lacks {', '.join(missing)}")
    return totals


@dataclass(frozen=True)
class MapBlock:
    pos: int
    size: int
    status: str


@dataclass(frozen=True)
class Mapfile:
    current_status: str
    blocks: tuple[MapBlock, ...]


def parse_mapfile(text: str) -> Mapfile:
    """Parse a GNU ddrescue mapfile: comment lines, the current-status line, then the blocks.

    Blocks must be contiguous from position 0 with a known status, as ddrescue writes them.
    """
    data = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not data:
        raise ValueError("mapfile has no status line")
    status_fields = data[0].split()
    if len(status_fields) not in (2, 3) or len(status_fields[1]) != 1:
        raise ValueError(f"bad mapfile status line: {data[0]!r}")
    int(status_fields[0], 0)
    blocks: list[MapBlock] = []
    expected = 0
    for line in data[1:]:
        fields = line.split()
        if len(fields) != 3:
            raise ValueError(f"bad mapfile block line: {line!r}")
        pos, size, status = int(fields[0], 0), int(fields[1], 0), fields[2]
        if status not in MAP_STATUS:
            raise ValueError(f"unknown block status {status!r} in {line!r}")
        if pos != expected or size <= 0:
            raise ValueError(f"mapfile block {line!r} does not follow position {expected:#x}")
        blocks.append(MapBlock(pos=pos, size=size, status=status))
        expected = pos + size
    if not blocks:
        raise ValueError("mapfile has no blocks")
    return Mapfile(current_status=status_fields[1], blocks=tuple(blocks))


def map_totals(mapfile: Mapfile) -> dict[str, int]:
    """Exact bytes per ddrescue state."""
    totals = dict.fromkeys(MAP_STATUS.values(), 0)
    for block in mapfile.blocks:
        totals[MAP_STATUS[block.status]] += block.size
    return totals


def rip_gates(
    totals: Mapping[str, int],
    *,
    file_bytes: int,
    pvd_bytes: int,
    last_sector_nonzero: bool,
    first_nonzero_trailing_sector: int | None,
    udf_partition_end: int | None = None,
    udf_last_sector_nonzero: bool = False,
    volume_slack_sectors: int = 0,
) -> list[str]:
    """The final rip gates; returns one ``"<gate>: <detail>"`` line per failed gate.

    A short image fails. Bytes past the PVD volume pass only if they are all zero: a drive may
    report a capacity a few sectors beyond the volume and return zeros there (a test disc, 2026-11-03:
    16 zero sectors after the UDF anchor in the volume's last sector). Any non-zero byte there
    fails, named by ``first_nonzero_trailing_sector`` (absolute sector number; see `scan_tail`).

    The PVD volume's last sector must hold data, unless the volume is declared longer than its UDF
    partition and that slack is blank (a 1997 disc, 2026-12-21: one zero sector after the
    partition). Then it passes only if ``udf_partition_end`` (one past the partition's last sector,
    see `udf_partition_end`) is known and inside the volume, the partition's last sector is non-zero
    (``udf_last_sector_nonzero``), and all ``volume_slack_sectors`` from there to the volume's end
    are zero (see `count_zero_sectors`).
    """
    failures = [f"{key}: {totals[key]} B not rescued" for key in UNRESCUED if totals[key]]
    if file_bytes < pvd_bytes:
        failures.append(f"size: image is {file_bytes} B, the PVD says {pvd_bytes} B")
    if first_nonzero_trailing_sector is not None:
        failures.append(
            f"trailing: sector {first_nonzero_trailing_sector} past the PVD volume "
            f"({pvd_bytes // SECTOR} sectors) is not all zero"
        )
    if not last_sector_nonzero:
        pvd_sectors = pvd_bytes // SECTOR
        if udf_partition_end is None:
            failures.append("last_sector: the image's last PVD sector is missing or all zero")
        elif not (
            udf_partition_end < pvd_sectors
            and udf_last_sector_nonzero
            and volume_slack_sectors == pvd_sectors - udf_partition_end
        ):
            failures.append(
                "last_sector: the image's last PVD sector is all zero and the UDF partition "
                f"(last sector {udf_partition_end - 1}) does not explain it"
            )
    return failures


@dataclass(frozen=True)
class Tail:
    sectors: int
    zero_sectors: int
    first_nonzero_sector: int | None


def scan_tail(path: Path, volume_bytes: int) -> Tail:
    """Scan an image past ``volume_bytes`` (the PVD volume) sector by sector.

    Returns the number of trailing sectors (a final partial sector counts), how many of them are
    all zero, and the absolute number of the first sector holding a non-zero byte (or None).
    """
    sectors = zero_sectors = 0
    first_nonzero: int | None = None
    with path.open("rb") as f:
        f.seek(volume_bytes)
        sector_no = volume_bytes // SECTOR
        while chunk := f.read(SECTOR):
            if any(chunk):
                if first_nonzero is None:
                    first_nonzero = sector_no
            else:
                zero_sectors += 1
            sectors += 1
            sector_no += 1
    return Tail(sectors=sectors, zero_sectors=zero_sectors, first_nonzero_sector=first_nonzero)


# ECMA-167 descriptor tag identifiers (3/7.2.1) and the anchor's fixed location (3/8.4.2.1).
UDF_AVDP_SECTOR = 256
UDF_TAG_AVDP = 2
UDF_TAG_PARTITION = 5
UDF_TAG_TERMINATING = 8


def udf_partition_end(path: Path) -> int | None:
    """One past the last sector of an image's UDF partition, or None if it cannot be found.

    Reads the Anchor Volume Descriptor Pointer at sector 256 (tag identifier: uint16 LE at byte 0),
    takes its main volume descriptor sequence extent (length uint32 LE at byte 16, location at 20;
    ECMA-167 3/10.2) and walks it to the first Partition Descriptor (3/10.5): partition starting
    location uint32 LE at byte 188, length at 192. A Terminating Descriptor, the extent's end or a
    short read stops the walk.
    """
    anchor = _read_sector(path, UDF_AVDP_SECTOR * SECTOR)
    if len(anchor) < SECTOR or struct.unpack_from("<H", anchor, 0)[0] != UDF_TAG_AVDP:
        return None
    vds_length, vds_location = struct.unpack_from("<II", anchor, 16)
    for sector_no in range(vds_location, vds_location + -(-vds_length // SECTOR)):
        descriptor = _read_sector(path, sector_no * SECTOR)
        if len(descriptor) < SECTOR:
            return None
        tag = struct.unpack_from("<H", descriptor, 0)[0]
        if tag == UDF_TAG_TERMINATING:
            return None
        if tag == UDF_TAG_PARTITION:
            start, length = struct.unpack_from("<II", descriptor, 188)
            return int(start + length)
    return None


def count_zero_sectors(path: Path, start_sector: int, stop_sector: int) -> int:
    """How many of the sectors ``start_sector .. stop_sector - 1`` are all zero (a missing or short
    sector is not)."""
    zero = 0
    with path.open("rb") as f:
        f.seek(start_sector * SECTOR)
        for _ in range(start_sector, stop_sector):
            chunk = f.read(SECTOR)
            zero += len(chunk) == SECTOR and not any(chunk)
    return zero


@dataclass(frozen=True)
class Vob:
    name: str
    lba: int
    size: int


def unrescued_vobs(mapfile: Mapfile, vobs: Iterable[Vob]) -> list[str]:
    """Names of the VOBs whose extent overlaps any block ddrescue has not rescued."""
    bad = [block for block in mapfile.blocks if block.status != "+"]
    hit: list[str] = []
    for vob in vobs:
        start, end = vob.lba * SECTOR, vob.lba * SECTOR + vob.size
        overlaps = vob.size and any(b.pos < end and b.pos + b.size > start for b in bad)
        if overlaps and vob.name not in hit:
            hit.append(vob.name)
    return hit


def unrescued_ranges(mapfile: Mapfile) -> list[tuple[int, int]]:
    """Inclusive 2048-byte sector ranges of every mapfile block ddrescue has not rescued.

    One range per non-``+`` block, in mapfile order; a block that ends inside a sector (the image's
    end) includes that partial sector.
    """
    return [
        (block.pos // SECTOR, (block.pos + block.size - 1) // SECTOR)
        for block in mapfile.blocks
        if block.status != "+"
    ]


# --- key cache ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class KeyCopyPlan:
    copy: tuple[str, ...]
    identical: tuple[str, ...]
    conflicts: tuple[str, ...]
    extra: tuple[str, ...]


def plan_key_copy(source: Mapping[str, bytes], destination: Mapping[str, bytes]) -> KeyCopyPlan:
    """Compare a fresh key cache with an archived one (relative path -> bytes).

    Missing files are copied; byte-identical ones are left alone; a differing file is a conflict and
    is never overwritten; files only in the destination are reported as extra.
    """
    return KeyCopyPlan(
        copy=tuple(sorted(k for k in source if k not in destination)),
        identical=tuple(sorted(k for k in source if destination.get(k) == source[k])),
        conflicts=tuple(
            sorted(k for k in source if k in destination and destination[k] != source[k])
        ),
        extra=tuple(sorted(k for k in destination if k not in source)),
    )


@dataclass(frozen=True)
class KeyFailures:
    tolerable: bool
    failed_vobs: tuple[str, ...]
    reason: str | None


_TITLE_PART = re.compile(r"VTS_(\d\d)_(\d)\.VOB")


def key_failures(vobs: Iterable[Mapping[str, object]]) -> KeyFailures:
    """Whether an auth run's failed key seeks (``dvdcss_keys.py`` ``vobs``, ``key: "failed"``) still
    leave every title set decryptable, for a partial rip (``rip_disc.ps1 -AllowBadSectors``).

    Tolerable only if every failed VOB is a title part ``VTS_nn_k.VOB`` with ``k >= 2`` whose title
    set's ``VTS_nn_1.VOB`` key is ``ok``: the parts of a title set share one title key, and a key
    seek on a later part fails when its first sector is unreadable. A failed menu VOB (``_0``,
    ``VIDEO_TS.VOB``) or first part (``_1``) is not tolerable. ``reason`` names the first VOB that
    breaks the rule (None when nothing failed).
    """
    vobs = list(vobs)
    ok = {vob["name"] for vob in vobs if vob.get("key") == "ok"}
    failed = tuple(str(vob["name"]) for vob in vobs if vob.get("key") == "failed")
    if not failed:
        return KeyFailures(tolerable=True, failed_vobs=(), reason=None)
    for name in failed:
        match = _TITLE_PART.fullmatch(name)
        if not match or int(match.group(2)) < 2:
            return KeyFailures(False, failed, f"{name} is not part 2-9 of a title set")
        first_part = f"VTS_{match.group(1)}_1.VOB"
        if first_part not in ok:
            return KeyFailures(False, failed, f"{name}: {first_part} has no ok key")
    reason = "each failed VOB is part 2-9 of a title set whose VTS_nn_1.VOB key is ok"
    return KeyFailures(tolerable=True, failed_vobs=failed, reason=reason)


# --- triage ------------------------------------------------------------------------------------


MAX_TITLES = 99


def parse_title_count(vmgi: bytes) -> int:
    """Number of titles on a DVD-Video disc, from VIDEO_TS.IFO (never CSS-scrambled).

    The TT_SRPT start sector is the big-endian uint32 at VMGI offset 0xC4 (relative to the IFO's
    start); the table's first field is the big-endian uint16 title count.
    """
    if vmgi[:12] != b"DVDVIDEO-VMG":
        raise ValueError("not a VMGI (VIDEO_TS.IFO): the identifier is not DVDVIDEO-VMG")
    if len(vmgi) < 0xC8:
        raise ValueError(f"VMGI is {len(vmgi)} bytes, too short for the TT_SRPT pointer")
    offset = struct.unpack_from(">I", vmgi, 0xC4)[0] * SECTOR
    if len(vmgi) < offset + 2:
        raise ValueError(f"VMGI is {len(vmgi)} bytes, TT_SRPT starts at byte {offset}")
    count = int(struct.unpack_from(">H", vmgi, offset)[0])
    if not 1 <= count <= MAX_TITLES:
        raise ValueError(f"TT_SRPT title count {count} is outside 1..{MAX_TITLES}")
    return count


@dataclass(frozen=True)
class Prior:
    frames: int
    rff_pct: float
    prog_pct: float


def summarize_prior(text: str) -> Prior:
    """Summarize ffprobe ``-show_entries frame=interlaced_frame,top_field_first,repeat_pict
    -of compact=p=0`` output: share of frames with repeat_pict > 0 and with interlaced_frame = 0."""
    frames = rff = progressive = 0
    for line in text.splitlines():
        fields = dict(part.split("=", 1) for part in line.strip().split("|") if "=" in part)
        if "repeat_pict" not in fields or "interlaced_frame" not in fields:
            continue
        frames += 1
        rff += int(fields["repeat_pict"]) > 0
        progressive += fields["interlaced_frame"] == "0"
    if not frames:
        raise ValueError("ffprobe output has no frames")
    return Prior(frames=frames, rff_pct=100.0 * rff / frames, prog_pct=100.0 * progressive / frames)


@dataclass(frozen=True)
class IdetStats:
    frames: int
    tff: int
    bff: int
    repeated: int

    @property
    def interlaced_pct(self) -> float:
        return 100.0 * (self.tff + self.bff) / self.frames if self.frames else 0.0

    @property
    def repeated_pct(self) -> float:
        return 100.0 * self.repeated / self.frames if self.frames else 0.0


def summarize_idet(text: str) -> IdetStats:
    """Sum ffmpeg ``idet,metadata=mode=print`` per-frame verdicts (never the end-of-run summary)."""
    frames = tff = bff = repeated = 0
    for line in text.splitlines():
        key, _, value = line.strip().partition("=")
        if key == "lavfi.idet.multiple.current_frame":
            frames += 1
            tff += value == "tff"
            bff += value == "bff"
        elif key == "lavfi.idet.repeated.current_frame":
            repeated += value in ("top", "bottom")
    if not frames:
        raise ValueError("idet output has no per-frame verdicts")
    return IdetStats(frames=frames, tff=tff, bff=bff, repeated=repeated)


def triage_verdict(rff_pct: float, prog_pct: float, idet: IdetStats) -> str:
    """A pre-rip hint from the ffprobe prior and idet pass 1 (plan Unit 1 step 0 rules).

    ``prog_pct`` is reported next to the verdict; none of the rules uses it.
    """
    if idet.interlaced_pct >= INTERLACED_MIN_PCT:
        if idet.repeated_pct >= HARD_REPEATED_MIN_PCT:
            return "hard_telecine-like"
        return "interlaced-like"
    if rff_pct >= SOFT_RFF_MIN_PCT:
        return "soft_telecine"
    if rff_pct < PROGRESSIVE_RFF_MAX_PCT:
        return "progressive"
    return "unclear"


# --- CLI ---------------------------------------------------------------------------------------


def _print_json(obj: object) -> None:
    print(json.dumps(obj, indent=2))


def _read_sector(path: Path, offset: int) -> bytes:
    with path.open("rb") as f:
        f.seek(offset)
        return f.read(SECTOR)


def _cmd_pvd(args: argparse.Namespace) -> int:
    pvd = parse_pvd(_read_sector(Path(args.path), args.offset))
    generic = is_generic_label(pvd.label)
    if args.name:
        stem: str | None = safe_stem(args.name)
    else:
        stem = None if generic else safe_stem(pvd.label)
    _print_json(
        {
            **asdict(pvd),
            "image_cache_dirname": image_cache_dirname(pvd.label, pvd.serial),
            "generic_label": generic,
            "stem": stem,
        }
    )
    return 0


def _cmd_title_count(args: argparse.Namespace) -> int:
    _print_json({"titles": parse_title_count(Path(args.path).read_bytes())})
    return 0


def _cmd_ddrescuelog_t(args: argparse.Namespace) -> int:
    _print_json(parse_ddrescuelog_t(Path(args.path).read_text(encoding="utf-8", errors="replace")))
    return 0


def _cmd_gates(args: argparse.Namespace) -> int:
    iso = Path(args.iso)
    mapfile = parse_mapfile(Path(args.map).read_text(encoding="utf-8"))
    totals = map_totals(mapfile)
    file_bytes = iso.stat().st_size
    last_sector_nonzero = False
    if args.pvd_bytes >= SECTOR and file_bytes >= args.pvd_bytes:
        last_sector_nonzero = any(_read_sector(iso, args.pvd_bytes - SECTOR))
    tail = scan_tail(iso, args.pvd_bytes)
    # A blank last PVD sector may be slack past the UDF partition (see rip_gates).
    udf_end = udf_partition_end(iso)
    pvd_sectors = args.pvd_bytes // SECTOR
    udf_last_sector_nonzero = False
    volume_slack_sectors = 0
    if (
        file_bytes >= args.pvd_bytes
        and not last_sector_nonzero
        and udf_end is not None
        and 0 < udf_end < pvd_sectors
    ):
        udf_last_sector_nonzero = any(_read_sector(iso, (udf_end - 1) * SECTOR))
        volume_slack_sectors = count_zero_sectors(iso, udf_end, pvd_sectors)
    vobs: list[Vob] = []
    if args.keys_json:
        keys = json.loads(Path(args.keys_json).read_text(encoding="utf-8"))
        vobs = [Vob(name=v["name"], lba=v["lba"], size=v["size"]) for v in keys["vobs"]]
    failures = rip_gates(
        totals,
        file_bytes=file_bytes,
        pvd_bytes=args.pvd_bytes,
        last_sector_nonzero=last_sector_nonzero,
        first_nonzero_trailing_sector=tail.first_nonzero_sector,
        udf_partition_end=udf_end,
        udf_last_sector_nonzero=udf_last_sector_nonzero,
        volume_slack_sectors=volume_slack_sectors,
    )
    _print_json(
        {
            "ok": not failures,
            "failures": failures,
            "totals": totals,
            "mapfile_status": mapfile.current_status,
            "file_bytes": file_bytes,
            "pvd_bytes": args.pvd_bytes,
            "last_sector_nonzero": last_sector_nonzero,
            "trailing_sectors": tail.sectors,
            "trailing_zero_sectors": tail.zero_sectors,
            "first_nonzero_trailing_sector": tail.first_nonzero_sector,
            "udf_partition_end": udf_end,
            "volume_slack_sectors": volume_slack_sectors,
            "unrescued_vobs": unrescued_vobs(mapfile, vobs),
        }
    )
    return 1 if failures else 0


def _cmd_unrescued(args: argparse.Namespace) -> int:
    mapfile = parse_mapfile(Path(args.map).read_text(encoding="utf-8"))
    totals = map_totals(mapfile)
    _print_json(
        {
            "unrescued_bytes": sum(totals[key] for key in UNRESCUED),
            "unrescued_ranges": unrescued_ranges(mapfile),
        }
    )
    return 0


def _cmd_key_failures(args: argparse.Namespace) -> int:
    keys = json.loads(Path(args.keys_json).read_text(encoding="utf-8"))
    result = key_failures(keys["vobs"])
    _print_json(asdict(result))
    return 0 if result.tolerable else 1


def _tree(root: Path) -> dict[str, bytes]:
    if not root.is_dir():
        return {}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _cmd_copy_keys(args: argparse.Namespace) -> int:
    # The archived set is the title-key files plus original-cache-dir.txt. libdvdcss's
    # CACHEDIR.TAG is not a key file and is not archived (libdvdcss writes a fresh one anyway).
    cache_root, dest = Path(args.cache_root), Path(args.dest)
    # An unscrambled disc has no title keys: when the auth run says "scrambled": false, nothing is
    # archived. A missing field counts as scrambled.
    keys = _tree(cache_root / args.cache_dir)
    if not keys:
        auth: dict[str, object] = {}
        if args.keys_json:
            auth = json.loads(Path(args.keys_json).read_text(encoding="utf-8"))
        if auth.get("scrambled", True) is not False:
            raise ValueError(f"no key files in {cache_root / args.cache_dir}")
        empty = KeyCopyPlan(copy=(), identical=(), conflicts=(), extra=())
        _print_json({**asdict(empty), "key_files": 0, "dest": None, "skipped": "unscrambled"})
        return 0
    source = {f"{args.image_dirname}/{name}": data for name, data in keys.items()}
    source["original-cache-dir.txt"] = f"{args.cache_dir}\n".encode()
    plan = plan_key_copy(source, _tree(dest))
    if not plan.conflicts:
        for rel in plan.copy:
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as f:  # never overwrite
                f.write(source[rel])
    _print_json({**asdict(plan), "key_files": len(keys), "dest": str(dest)})
    return 1 if plan.conflicts else 0


_TRIAGE_FIELDS = [
    "timestamp", "label", "serial", "title", "duration_s", "prior_frames", "rff_pct", "prog_pct",
    "idet_frames", "idet_interlaced_pct", "idet_repeated_pct", "verdict",
]  # fmt: skip


def _cmd_triage(args: argparse.Namespace) -> int:
    prior = summarize_prior(Path(args.prior).read_text(encoding="utf-8", errors="replace"))
    idet_text = "\n".join(Path(p).read_text(encoding="utf-8", errors="replace") for p in args.idet)
    idet = summarize_idet(idet_text)
    verdict = triage_verdict(prior.rff_pct, prior.prog_pct, idet)
    row = {
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "label": args.label,
        "serial": args.serial,
        "title": args.title,
        "duration_s": f"{args.duration:.1f}",
        "prior_frames": prior.frames,
        "rff_pct": f"{prior.rff_pct:.1f}",
        "prog_pct": f"{prior.prog_pct:.1f}",
        "idet_frames": idet.frames,
        "idet_interlaced_pct": f"{idet.interlaced_pct:.2f}",
        "idet_repeated_pct": f"{idet.repeated_pct:.2f}",
        "verdict": verdict,
    }
    print(
        f"{args.label} title {args.title} ({args.duration / 60:.1f} min): {verdict} | "
        f"rff {row['rff_pct']}% prog {row['prog_pct']}% ({prior.frames} frames) | "
        f"idet interlaced {row['idet_interlaced_pct']}% repeated {row['idet_repeated_pct']}% "
        f"({idet.frames} frames)"
    )
    if args.csv:
        csv_path = Path(args.csv)
        new = not csv_path.exists()
        with csv_path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=_TRIAGE_FIELDS)
            if new:
                writer.writeheader()
            writer.writerow(row)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="riplib.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("pvd", help="parse the PVD at --offset of a file (sector dump or image)")
    p.add_argument("path")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--name", help="stem override (still whitelisted)")
    p.set_defaults(func=_cmd_pvd)

    p = sub.add_parser("title-count", help="number of titles from a VIDEO_TS.IFO")
    p.add_argument("path")
    p.set_defaults(func=_cmd_title_count)

    p = sub.add_parser("ddrescuelog-t", help="parse saved `ddrescuelog -t` output")
    p.add_argument("path")
    p.set_defaults(func=_cmd_ddrescuelog_t)

    p = sub.add_parser("gates", help="final rip gates from the mapfile and the image")
    p.add_argument("--iso", required=True)
    p.add_argument("--map", required=True)
    p.add_argument("--pvd-bytes", type=int, required=True)
    p.add_argument("--keys-json", help="dvdcss_keys.py output, to name VOBs hit by bad blocks")
    p.set_defaults(func=_cmd_gates)

    p = sub.add_parser("unrescued", help="bytes and inclusive sectors ddrescue has not rescued")
    p.add_argument("--map", required=True)
    p.set_defaults(func=_cmd_unrescued)

    p = sub.add_parser(
        "key-failures", help="whether an auth run's failed key seeks leave every title set readable"
    )
    p.add_argument("--keys-json", required=True, help="dvdcss_keys.py output")
    p.set_defaults(func=_cmd_key_failures)

    p = sub.add_parser(
        "copy-keys", help="archive a key cache under its image name, never overwrite"
    )
    p.add_argument("--cache-root", required=True, help="the DVDCSS_CACHE directory")
    p.add_argument("--cache-dir", required=True, help="the <label>-<serial>-<diskkey> subdirectory")
    p.add_argument("--dest", required=True, help="<stem>.dvdcss")
    p.add_argument("--image-dirname", required=True)
    p.add_argument("--keys-json", help="dvdcss_keys.py output; scrambled: false allows no keys")
    p.set_defaults(func=_cmd_copy_keys)

    p = sub.add_parser("triage", help="pre-rip triage verdict; prints one line")
    p.add_argument("--prior", required=True)
    p.add_argument("--idet", required=True, action="append")
    p.add_argument("--label", required=True)
    p.add_argument("--serial", required=True)
    p.add_argument("--title", type=int, required=True)
    p.add_argument("--duration", type=float, required=True)
    p.add_argument("--csv")
    p.set_defaults(func=_cmd_triage)

    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (OSError, ValueError, KeyError) as exc:
        print(f"riplib.py {args.command}: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
