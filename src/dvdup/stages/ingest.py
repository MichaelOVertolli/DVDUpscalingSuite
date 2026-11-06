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


def compute_disc_id(video_ts: Path) -> str:
    """First 16 hex of sha256 over the VIDEO_TS/*.IFO files sorted by name, each prefixed with
    its name and length. IFOs are never CSS-scrambled, so the id is stable across rips."""
    ifos = sorted((p for p in video_ts.iterdir() if p.is_file() and p.name.upper().endswith(".IFO")),
                  key=lambda p: p.name.upper())
    if not ifos:
        raise DvdupError(f"no .IFO files in {video_ts}")
    h = hashlib.sha256()
    for p in ifos:
        data = p.read_bytes()
        h.update(f"{p.name.upper()}\n{len(data)}\n".encode())
        h.update(data)
    return h.hexdigest()[:16]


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


def count_scrambled(vob: Path) -> int:
    """Sectors that are still CSS-scrambled: a pack header 00 00 01 BA, a stream id E0, BD or
    C0-C7 at 0x11, and non-zero scrambling bits (byte 0x14 & 0x30)."""
    count = 0
    with vob.open("rb") as fh:
        while sector := fh.read(SECTOR):
            if (len(sector) > 0x14 and sector[:4] == b"\x00\x00\x01\xba"
                    and (sector[0x11] in (0xE0, 0xBD) or 0xC0 <= sector[0x11] <= 0xC7)
                    and sector[0x14] & 0x30):
                count += 1
    return count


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


def _ddrescue_unrecovered(mapfile: Path) -> int:
    """Bytes not marked '+' (finished) in a ddrescue mapfile."""
    bad = 0
    for line in mapfile.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*(0x[0-9A-Fa-f]+)\s+(0x[0-9A-Fa-f]+)\s+([?*/\-+])", line)
        if m and m.group(3) != "+":
            bad += int(m.group(2), 16)
    return bad


def _find_video_ts(root: Path) -> Path:
    for p in [root, *sorted(root.rglob("*"))]:
        if p.is_dir() and p.name.upper() == "VIDEO_TS" and (p / "VIDEO_TS.IFO").exists():
            return p
    raise DvdupError(f"no VIDEO_TS/VIDEO_TS.IFO under {root}")


def ingest(ctx: Context, source: Path, *, css_keys: Path | None = None,
           label: str | None = None) -> str:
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
        sibling_map = source.with_suffix(".map")
        if sibling_map.exists():
            bad = _ddrescue_unrecovered(sibling_map)
            facts["ddrescue_unrecovered_bytes"] = bad
            if bad:
                raise DvdupError(f"{sibling_map}: {bad} bytes were never rescued")
    elif source.is_dir():
        facts["input_kind"] = "directory"
    else:
        raise DvdupError(f"{source}: not a device, an ISO file or a directory")

    if iso is not None:
        size, pvd, zeros = check_iso_size(iso)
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

    scrambled = sum(count_scrambled(v) for v in sorted(video_ts.glob("*.VOB")))
    facts["scrambled_sectors"] = scrambled
    if scrambled:
        raise DvdupError(f"{scrambled} CSS-scrambled sectors remain in {video_ts}; the "
                         "decryption failed (dvdbackup can exit 0 with scrambled output)")

    disc_id = compute_disc_id(video_ts)
    disc = ctx.disc(disc_id)
    disc.path.mkdir(parents=True, exist_ok=True)
    target = ensure_inside(disc.video_ts, disc.path)
    if target.exists():
        if not ctx.force:
            ctx.say(f"disc {disc_id} is already ingested; --force re-copies it")
            shutil.rmtree(incoming)
            return disc_id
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
