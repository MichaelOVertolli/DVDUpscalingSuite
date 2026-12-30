"""Stage 0: device, ISO or VIDEO_TS directory -> work/{disc_id}/VIDEO_TS + disc.json.

ddrescue (device) and dvdbackup (ISO) need a disc or a CSS image, so the tests drive them through
a fake runner; the checks around them (ISO size, scrambled sectors, the CSS log) are plain code.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import struct
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from dvdup import __version__
from dvdup.context import Context, timestamp
from dvdup.errors import DvdupError
from dvdup.models import Disc, dump_model
from dvdup.names import safe_name
from dvdup.paths import ensure_inside
from dvdup.stamps import sha256_file
from dvdup.tools import CallLog

SECTOR = 2048
PVD_OFFSET = 32768
LABEL_OFFSET = 32808
LABEL_LEN = 32


def _disc_id_of(ifos: list[tuple[str, bytes]]) -> str:
    h = hashlib.sha256()
    for name, data in sorted(ifos, key=lambda f: f[0]):
        h.update(f"{name}\n{len(data)}\n".encode())
        h.update(data)
    return h.hexdigest()[:16]


def compute_disc_id(video_ts: Path) -> str:
    """First 16 hex of sha256 over the VIDEO_TS/*.IFO files sorted by name, each prefixed with
    its name and length. IFOs are never CSS-scrambled, so the id is stable across rips."""
    ifos = [(p.name.upper(), p.read_bytes()) for p in video_ts.iterdir()
            if p.is_file() and p.name.upper().endswith(".IFO")]
    if not ifos:
        raise DvdupError(f"no .IFO files in {video_ts}")
    return _disc_id_of(ifos)


def _iso_dir(fh: BinaryIO, extent: int, size: int) -> list[tuple[str, int, int, bool]]:
    """ISO 9660 directory records -> (name, extent, size, is_dir); '.' and '..' skipped."""
    out = []
    fh.seek(extent * SECTOR)
    data = fh.read(size)
    pos = 0
    while pos < len(data):
        length = data[pos]
        if length == 0:  # records never cross a sector: skip to the next one
            pos = (pos // SECTOR + 1) * SECTOR
            continue
        rec = data[pos:pos + length]
        name_len = rec[32]
        raw = rec[33:33 + name_len]
        if raw not in (b"\x00", b"\x01"):
            name = raw.decode("ascii", errors="replace").split(";", 1)[0].upper()
            out.append((name, struct.unpack_from("<I", rec, 2)[0],
                        struct.unpack_from("<I", rec, 10)[0], bool(rec[25] & 2)))
        pos += length
    return out


def iso_disc_id(iso: Path) -> str | None:
    """The disc id read from the image's own ISO 9660 VIDEO_TS/*.IFO files, with no decryption
    (IFOs are never scrambled), so a disc already ingested is found before the sha256, dvdbackup
    and the scrambled-sector scan. None when the image has no readable ISO 9660 VIDEO_TS."""
    try:
        with iso.open("rb") as fh:
            fh.seek(PVD_OFFSET)
            pvd = fh.read(SECTOR)
            if len(pvd) < 190 or pvd[1:6] != b"CD001":
                return None
            root = pvd[156:190]
            entries = _iso_dir(fh, struct.unpack_from("<I", root, 2)[0],
                               struct.unpack_from("<I", root, 10)[0])
            vts = next((e for e in entries if e[0] == "VIDEO_TS" and e[3]), None)
            if vts is None:
                return None
            ifos = []
            for name, extent, size, is_dir in _iso_dir(fh, vts[1], vts[2]):
                if not is_dir and name.endswith(".IFO"):
                    fh.seek(extent * SECTOR)
                    data = fh.read(size)
                    if len(data) != size:
                        return None
                    ifos.append((name, data))
    except (OSError, struct.error, IndexError):
        return None
    return _disc_id_of(ifos) if ifos else None


def volume_label(iso: Path) -> str | None:
    """The 32-byte volume identifier at offset 32808, UTF-8 with replacement, stripped. For
    humans only (disc.json); never used as a path without safe_name."""
    with iso.open("rb") as fh:
        fh.seek(LABEL_OFFSET)
        raw = fh.read(LABEL_LEN)
    text = raw.decode("utf-8", errors="replace").strip(" \x00")
    return text or None


def check_iso_size(iso: Path) -> tuple[int, int, int]:
    """(iso_bytes, pvd_bytes, trailing_zero_sectors). A short ISO fails; a longer one passes only
    if every byte past the PVD volume is zero (drive-capacity padding)."""
    size = iso.stat().st_size
    with iso.open("rb") as fh:
        fh.seek(PVD_OFFSET)
        pvd = fh.read(SECTOR)
        if len(pvd) < 84 or pvd[1:6] != b"CD001":
            raise DvdupError(f"{iso}: no ISO 9660 primary volume descriptor at {PVD_OFFSET}")
        volume = struct.unpack_from("<I", pvd, 80)[0] * SECTOR
        if size < volume:
            raise DvdupError(f"{iso}: the image is short: {size} bytes, PVD volume {volume} bytes")
        fh.seek(volume)
        offset = volume
        while chunk := fh.read(SECTOR * 512):
            nz = next((i for i, b in enumerate(chunk) if b), None)
            if nz is not None:
                raise DvdupError(f"{iso}: non-zero byte at {offset + nz}, past the PVD volume "
                                 f"({volume} bytes)")
            offset += len(chunk)
    return size, volume, (size - volume) // SECTOR


ZERO_SECTOR = bytes(SECTOR)
TITLE_VOB_RE = re.compile(r"^VTS_(\d\d)_([1-9])\.VOB$")


def _scrambled(sector: bytes) -> bool:
    return (len(sector) > 0x14 and sector[:4] == b"\x00\x00\x01\xba"
            and (sector[0x11] in (0xE0, 0xBD) or 0xC0 <= sector[0x11] <= 0xC7)
            and bool(sector[0x14] & 0x30))


def count_scrambled(vob: Path) -> int:
    """Sectors that are still CSS-scrambled: a pack header 00 00 01 BA, a stream id E0, BD or
    C0-C7 at 0x11, and non-zero scrambling bits (byte 0x14 & 0x30)."""
    count = 0
    with vob.open("rb") as fh:
        while sector := fh.read(SECTOR):
            count += _scrambled(sector)
    return count


def scan_vobs(video_ts: Path, *,
              zero_runs: bool) -> tuple[int, dict[str, list[tuple[int, int]]] | None]:
    """One pass over every VOB: (scrambled sectors, zero runs). With `zero_runs`, the all-zero
    sectors of each title VOB set (VTS_nn_1..9.VOB read as one sequence) are returned as
    inclusive runs counted from the set's first sector, keyed "nn"; menu VOBs are not scanned for
    holes. Every sector of a DVD-Video VOB is a pack that starts 00 00 01 BA, so an all-zero one
    is a hole left by an unread band of a partial image (D29)."""
    scrambled = 0
    runs: dict[str, list[tuple[int, int]]] = {}
    offsets: dict[str, int] = {}
    for vob in sorted(video_ts.glob("*.VOB")):
        m = TITLE_VOB_RE.match(vob.name.upper()) if zero_runs else None
        sector_no = offsets.get(m.group(1), 0) if m else 0
        with vob.open("rb") as fh:
            while sector := fh.read(SECTOR):
                scrambled += _scrambled(sector)
                if m and sector == ZERO_SECTOR:
                    found = runs.setdefault(m.group(1), [])
                    if found and found[-1][1] == sector_no - 1:
                        found[-1] = (found[-1][0], sector_no)
                    else:
                        found.append((sector_no, sector_no))
                sector_no += 1
        if m:
            offsets[m.group(1)] = sector_no
    return scrambled, runs if zero_runs else None


def css_key_source(log_text: str) -> str:
    """libdvdcss (DVDCSS_VERBOSE=2) log -> cache | cracked | unscrambled; any 'Error cracking'
    fails the stage."""
    if "Error cracking" in log_text:
        raise DvdupError("libdvdcss reported 'Error cracking' a CSS key; the rip is not usable")
    if "cracking title key" in log_text:
        return "cracked"
    if "key found in cache" in log_text:
        return "cache"
    return "unscrambled"


def _ddrescue_unrescued_blocks(mapfile: Path) -> list[tuple[int, int]]:
    """(position, size) in bytes of every block not marked '+' (finished) in a ddrescue
    mapfile."""
    blocks = []
    for line in mapfile.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*(0x[0-9A-Fa-f]+)\s+(0x[0-9A-Fa-f]+)\s+([?*/\-+])", line)
        if m and m.group(3) != "+":
            blocks.append((int(m.group(1), 16), int(m.group(2), 16)))
    return blocks


def _ddrescue_unrecovered(mapfile: Path) -> int:
    """Bytes not marked '+' (finished) in a ddrescue mapfile."""
    return sum(size for _, size in _ddrescue_unrescued_blocks(mapfile))


def unrescued_sector_ranges(mapfile: Path) -> list[tuple[int, int]]:
    """Inclusive 2048-byte sector ranges of the mapfile's non-'+' blocks, one per block."""
    return [(pos // SECTOR, (pos + size - 1) // SECTOR)
            for pos, size in _ddrescue_unrescued_blocks(mapfile) if size]


def _ranges_text(ranges: list[tuple[int, int]]) -> str:
    return ", ".join(f"{a}\u2013{b}" for a, b in ranges)


def sibling_mapfiles(iso: Path) -> list[Path]:
    """ddrescue mapfiles that may sit beside `iso`: `<name>.map` for `X.iso`, and also `X.map`
    for `X.raw.iso` (the name scripts/windows/rip_disc.ps1 writes)."""
    maps = [iso.with_suffix(".map")]
    if iso.name.lower().endswith(".raw.iso"):
        maps.append(iso.with_name(iso.name[:-len(".raw.iso")] + ".map"))
    return maps


def _find_video_ts(root: Path) -> Path:
    for p in [root, *sorted(root.rglob("*"))]:
        if p.is_dir() and p.name.upper() == "VIDEO_TS" and (p / "VIDEO_TS.IFO").exists():
            return p
    raise DvdupError(f"no VIDEO_TS/VIDEO_TS.IFO under {root}")


def _already_ingested(ctx: Context, disc_id: str, incoming: Path) -> bool:
    if ctx.force or not ctx.disc(disc_id).video_ts.exists():
        return False
    ctx.say(f"disc {disc_id} is already ingested; --force re-copies it")
    shutil.rmtree(incoming)
    return True


def ingest(ctx: Context, source: Path, *, css_keys: Path | None = None,
           label: str | None = None, allow_unrescued: bool = False) -> str:
    """Rip or copy `source` into the work directory; returns the disc id."""
    incoming = ctx.workdir.incoming / timestamp()
    incoming.mkdir(parents=True, exist_ok=False)
    log = CallLog([incoming / "pipeline.log"])
    facts: dict[str, object] = {}
    iso: Path | None = None
    if source.is_block_device():
        iso = incoming / "disc.iso"
        mapfile = incoming / "disc.iso.map"
        ctx.runner.run("ddrescue", ["-b", "2048", "-n", str(source), str(iso), str(mapfile)],
                       log=log)
        ctx.runner.run("ddrescue", ["-b", "2048", "-d", "-r", "3", str(source), str(iso),
                                    str(mapfile)], log=log)
        facts["ddrescue_unrecovered_bytes"] = _ddrescue_unrecovered(mapfile)
        facts["input_kind"] = "device"
        facts["drive"] = str(source)
    elif source.is_file():
        iso = source
        facts["input_kind"] = "iso"
        for sibling_map in sibling_mapfiles(source):
            if not sibling_map.exists():
                continue
            bad = _ddrescue_unrecovered(sibling_map)
            facts["ddrescue_unrecovered_bytes"] = bad
            if bad and not allow_unrescued:
                raise DvdupError(f"{sibling_map}: {bad} bytes were never rescued")
            if bad:
                ranges = unrescued_sector_ranges(sibling_map)
                facts.update(allow_unrescued=True, unrescued_sector_ranges=ranges)
                ctx.say(f"warning: {sibling_map}: {bad} bytes were never rescued, in sectors "
                        f"{_ranges_text(ranges)}; ingesting anyway (--allow-unrescued): probe "
                        "refuses every title whose cells overlap the unread sectors")
            break
    elif source.is_dir():
        facts["input_kind"] = "directory"
    else:
        raise DvdupError(f"{source}: not a device, an ISO file or a directory")

    # The disc id first (from the IFOs, which are never scrambled): a disc already in --work
    # returns here, before the sha256, dvdbackup and the scrambled-sector scan.
    if iso is not None:
        size, pvd, zeros = check_iso_size(iso)
        early_id = iso_disc_id(iso)
    else:
        early_id = compute_disc_id(_find_video_ts(source))
    if early_id is not None and _already_ingested(ctx, early_id, incoming):
        return early_id

    if iso is not None:
        facts.update(iso_bytes=size, iso_pvd_bytes=pvd, iso_trailing_zero_sectors=zeros,
                     iso_sha256=sha256_file(iso))
        vol = volume_label(iso)
        facts["label"] = vol
        name = safe_name(label or vol or "DVD")
        out = incoming / "backup"
        env = {"DVDCSS_VERBOSE": "2"}
        if css_keys is not None:
            cache = incoming / "dvdcss"
            shutil.copytree(css_keys, cache / css_keys.name)
            env["DVDCSS_CACHE"] = str(cache)
        run = ctx.runner.run("dvdbackup", ["-M", "-i", str(iso), "-o", str(out), "-n", name],
                             log=log, env=env)
        facts["css_keys"] = css_key_source(run.stderr_text + run.text)
        video_ts = _find_video_ts(out)
    else:
        video_ts = _find_video_ts(source)
        facts["label"] = label or source.name

    scrambled, zero_runs = scan_vobs(video_ts, zero_runs=bool(facts.get("allow_unrescued")))
    facts["scrambled_sectors"] = scrambled
    if zero_runs is not None:
        facts["vob_zero_runs"] = zero_runs
    if scrambled:
        raise DvdupError(f"{scrambled} CSS-scrambled sectors remain in {video_ts}; the "
                         "decryption failed (dvdbackup can exit 0 with scrambled output)")

    disc_id = compute_disc_id(video_ts)
    if _already_ingested(ctx, disc_id, incoming):
        return disc_id
    disc = ctx.disc(disc_id)
    disc.path.mkdir(parents=True, exist_ok=True)
    target = ensure_inside(disc.video_ts, disc.path)
    if target.exists():
        shutil.rmtree(target)
    if facts["input_kind"] == "directory":
        shutil.copytree(video_ts, target)
    else:
        shutil.move(str(video_ts), str(target))
    if iso is not None and facts["input_kind"] == "device":
        shutil.move(str(iso), str(disc.iso))
        shutil.move(str(incoming / "disc.iso.map"), str(disc.iso_map))
    info = Disc(disc_id=disc_id, date=datetime.now(UTC).isoformat(timespec="seconds"),
                dvdup_version=__version__, source_path=os.fspath(source),
                **facts)  # type: ignore[arg-type]
    disc.disc_json.write_text(dump_model(info), encoding="utf-8")
    with disc.pipeline_log.open("a", encoding="utf-8") as fh:
        fh.write((incoming / "pipeline.log").read_text(encoding="utf-8")
                 if (incoming / "pipeline.log").exists() else "")
    shutil.rmtree(incoming, ignore_errors=True)
    return disc_id
