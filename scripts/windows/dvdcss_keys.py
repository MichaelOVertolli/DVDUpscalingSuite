"""Authenticate a DVD drive with libdvdcss and cache the title key of every VOB (plan D15, step 1).

Usage (Windows, no admin):

    uv run --no-project --python 3.12 python -I scripts/windows/dvdcss_keys.py F:

Uses the MSYS2 UCRT64 builds of libdvdcss and libdvdread through ctypes, from
``C:\\msys64\\ucrt64\\bin`` (override with ``DVDUP_MSYS2_BIN``). ``DVDCSS_CACHE`` is set to a fresh
temporary directory, so the cache it leaves holds this disc's keys only. libdvdread's
``UDFFindFile`` gives each VOB's start LBA; ``dvdcss_seek(lba, DVDCSS_SEEK_KEY)`` makes libdvdcss
fetch and cache that title's key. Opening the drive also authenticates it, and on the drives tested
the authenticated state outlives this process, so a raw imager run straight afterwards reads the
scrambled sectors too.

Prints JSON on stdout: drive, label, serial, the VOB list (name, LBA, size, key result), the cache
directory produced and the library versions. libdvdcss messages go to stderr (``DVDCSS_VERBOSE``,
default 1). Exit 1 if the drive cannot be opened or any key seek fails.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir from sys.path

import riplib

DEFAULT_MSYS2_BIN = r"C:\msys64\ucrt64\bin"
DVDCSS_SEEK_KEY = 2
VOB_NAMES = ["VIDEO_TS.VOB"] + [f"VTS_{t:02d}_{p}.VOB" for t in range(1, 100) for p in range(10)]


def _pkg_version(bin_dir: Path, package: str) -> str:
    pc = bin_dir.parent / "lib" / "pkgconfig" / f"{package}.pc"
    try:
        match = re.search(r"^Version:\s*(\S+)", pc.read_text(encoding="utf-8"), re.MULTILINE)
    except OSError:
        return "unknown"
    return match.group(1) if match else "unknown"


def _load(bin_dir: Path) -> tuple[ctypes.CDLL, ctypes.CDLL]:
    os.add_dll_directory(str(bin_dir))
    dvdread = ctypes.CDLL(str(bin_dir / "libdvdread-8.dll"))
    dvdcss = ctypes.CDLL(str(bin_dir / "libdvdcss-2.dll"))
    dvdread.DVDOpen.restype = ctypes.c_void_p
    dvdread.DVDOpen.argtypes = [ctypes.c_char_p]
    dvdread.UDFFindFile.restype = ctypes.c_uint32
    dvdread.UDFFindFile.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    dvdread.DVDClose.argtypes = [ctypes.c_void_p]
    dvdcss.dvdcss_open.restype = ctypes.c_void_p
    dvdcss.dvdcss_open.argtypes = [ctypes.c_char_p]
    dvdcss.dvdcss_seek.restype = ctypes.c_int
    dvdcss.dvdcss_seek.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    dvdcss.dvdcss_is_scrambled.restype = ctypes.c_int
    dvdcss.dvdcss_is_scrambled.argtypes = [ctypes.c_void_p]
    dvdcss.dvdcss_close.argtypes = [ctypes.c_void_p]
    return dvdread, dvdcss


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not re.fullmatch(r"[A-Za-z]:?\\?", argv[0]):
        print("usage: dvdcss_keys.py <drive letter, e.g. F:>", file=sys.stderr)
        return 2
    letter = argv[0][0].upper()
    bin_dir = Path(os.environ.get("DVDUP_MSYS2_BIN", DEFAULT_MSYS2_BIN))
    cache_root = Path(tempfile.mkdtemp(prefix="dvdup-dvdcss-"))
    os.environ["DVDCSS_CACHE"] = str(cache_root)
    os.environ.setdefault("DVDCSS_VERBOSE", "1")

    with open(rf"\\.\{letter}:", "rb", buffering=0) as dev:
        dev.seek(riplib.PVD_OFFSET)
        pvd = riplib.parse_pvd(dev.read(riplib.SECTOR))

    dvdread, dvdcss = _load(bin_dir)
    result: dict[str, object] = {
        "drive": f"{letter}:",
        "label": pvd.label,
        "serial": pvd.serial,
        "volume_bytes": pvd.volume_bytes,
        "libdvdcss_version": _pkg_version(bin_dir, "libdvdcss"),
        "libdvdread_version": _pkg_version(bin_dir, "dvdread"),
        "cache_root": str(cache_root),
    }

    dvd = dvdread.DVDOpen(f"{letter}:".encode())
    if not dvd:
        print(f"dvdcss_keys.py: DVDOpen({letter}:) failed", file=sys.stderr)
        return 1
    found: list[tuple[str, int, int]] = []
    for name in VOB_NAMES:
        c_size = ctypes.c_uint32()
        lba = dvdread.UDFFindFile(dvd, f"/VIDEO_TS/{name}".encode(), ctypes.byref(c_size))
        if lba:
            found.append((name, int(lba), c_size.value))
    dvdread.DVDClose(dvd)

    handle = dvdcss.dvdcss_open(f"{letter}:".encode())
    if not handle:
        print(f"dvdcss_keys.py: dvdcss_open({letter}:) failed", file=sys.stderr)
        return 1
    result["scrambled"] = bool(dvdcss.dvdcss_is_scrambled(handle))
    vobs: list[dict[str, object]] = []
    failed = 0
    for name, lba, size in found:
        if size == 0:
            vobs.append({"name": name, "lba": lba, "size": 0, "key": "empty"})
            continue
        ok = dvdcss.dvdcss_seek(handle, lba, DVDCSS_SEEK_KEY) == lba
        failed += not ok
        vobs.append({"name": name, "lba": lba, "size": size, "key": "ok" if ok else "failed"})
    dvdcss.dvdcss_close(handle)

    produced = sorted(d.name for d in cache_root.iterdir() if d.is_dir())
    cache_dir = produced[0] if len(produced) == 1 else None
    cached = (
        {p.name for p in (cache_root / cache_dir).iterdir() if p.is_file()} if cache_dir else set()
    )
    for vob in vobs:
        vob["cached"] = f"{vob['lba']:010x}" in cached
    result.update(vobs=vobs, cache_dir=cache_dir, cache_dirs=produced, key_files=len(cached))
    print(json.dumps(result, indent=2))
    if failed:
        print(f"dvdcss_keys.py: {failed} key seek(s) failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
