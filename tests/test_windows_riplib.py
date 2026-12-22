"""Tests for scripts/windows/riplib.py, the pure helpers behind the Windows ISO tooling (plan D15).

riplib.py is a standalone stdlib script (run with `uv run --no-project ... python -I`), not part of
the dvdup package, so it is loaded from its file path here.
"""

import importlib.util
import json
import struct
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests.udf import write_udf_image

_RIPLIB_PATH = Path(__file__).resolve().parents[1] / "scripts" / "windows" / "riplib.py"


def _load_riplib() -> ModuleType:
    spec = importlib.util.spec_from_file_location("riplib", _RIPLIB_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["riplib"] = module  # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(module)
    return module


riplib = _load_riplib()


def _pvd_sector(label: bytes, blocks: int, created: bytes) -> bytes:
    """A synthetic ISO 9660 primary volume descriptor (ECMA-119 field offsets)."""
    sector = bytearray(2048)
    sector[0] = 1
    sector[1:6] = b"CD001"
    sector[6] = 1
    sector[40:72] = label.ljust(32, b" ")
    struct.pack_into("<I", sector, 80, blocks)
    struct.pack_into(">I", sector, 84, blocks)
    struct.pack_into("<H", sector, 128, 2048)
    sector[813:830] = created
    return bytes(sector)


# --- parse_pvd -------------------------------------------------------------------------------


def test_parse_pvd_reads_label_serial_and_volume_bytes() -> None:
    sector = _pvd_sector(b"SOME_DISC_LABEL", 4_098_336, b"1999080217294000\x00")

    pvd = riplib.parse_pvd(sector)

    assert pvd == riplib.Pvd(
        label="SOME_DISC_LABEL", serial="1999080217294000", volume_bytes=8_393_392_128
    )


@pytest.mark.parametrize(
    "sector",
    [
        bytes(2048),  # all zero: no CD001 identifier
        _pvd_sector(b"X", 1, b"1999080217294000\x00")[:1024],  # truncated read
        b"\x02" + _pvd_sector(b"X", 1, b"1999080217294000\x00")[1:],  # supplementary, not primary
    ],
    ids=["zeroes", "short", "not-primary"],
)
def test_parse_pvd_rejects_a_sector_that_is_not_a_primary_volume_descriptor(sector: bytes) -> None:
    with pytest.raises(ValueError):
        riplib.parse_pvd(sector)


# --- image_cache_dirname ---------------------------------------------------------------------


def test_image_cache_dirname_uses_the_zero_disc_key_libdvdcss_uses_for_an_image() -> None:
    assert (
        riplib.image_cache_dirname("SOME_TITLE", "2000102812240400")
        == "SOME_TITLE-2000102812240400-0000000000"
    )


# --- safe_stem -------------------------------------------------------------------------------


def test_safe_stem_keeps_a_plain_volume_label() -> None:
    assert riplib.safe_stem("SOME_DISC_LABEL") == "SOME_DISC_LABEL"


def test_safe_stem_replaces_path_characters_and_strips_leading_dots_and_dashes() -> None:
    assert riplib.safe_stem("-.x/y:z  w") == "x_y_z w"


@pytest.mark.parametrize("name", ["", "...", "  ", "-.-"])
def test_safe_stem_rejects_a_name_that_sanitizes_to_nothing(name: str) -> None:
    with pytest.raises(ValueError):
        riplib.safe_stem(name)


# --- is_generic_label ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "label",
    ["DVD_VIDEO", "dvd_video", "DVDVIDEO", "DVD", "VIDEO_TS", "Disc", " DVD_VIDEO ", "", "..."],
)
def test_is_generic_label_flags_authoring_defaults_and_labels_that_sanitize_to_nothing(
    label: str,
) -> None:
    assert riplib.is_generic_label(label) is True


@pytest.mark.parametrize("label", ["FILM_A_16X9LB", "DVD_VIDEO_2", "DISC_1"])
def test_is_generic_label_accepts_a_label_that_names_the_disc(label: str) -> None:
    assert riplib.is_generic_label(label) is False


# --- parse_ddrescuelog_t ---------------------------------------------------------------------

# `ddrescuelog -t` on the complete 2026-11-03 mapfile of a real dual-layer disc (verbatim).
DDRESCUELOG_T_COMPLETE = """\
   current pos:    8393 MB,  current status: finished
mapfile extent:    8393 MB,  in       1 area(s)

     non-tried:        0 B,  in       0 area(s)  (  0%)
       rescued:    8393 MB,  in       1 area(s)  (100%)
   non-trimmed:        0 B,  in       0 area(s)  (  0%)
   non-scraped:        0 B,  in       0 area(s)  (  0%)
    bad-sector:        0 B,  in       0 area(s)  (  0%)
"""


def test_parse_ddrescuelog_t_reads_the_totals_of_a_complete_rescue() -> None:
    assert riplib.parse_ddrescuelog_t(DDRESCUELOG_T_COMPLETE) == {
        "rescued": 8_393_000_000,
        "non_tried": 0,
        "non_trimmed": 0,
        "non_scraped": 0,
        "bad_sector": 0,
    }


def test_parse_ddrescuelog_t_scales_si_and_binary_units() -> None:
    text = """\
     non-tried:       58 MB,  in       1 area(s)  (  0%)
       rescued:        8 GB,  in       2 area(s)  ( 99%)
   non-trimmed:     4096 B,  in       1 area(s)  (  0%)
   non-scraped:       12 kB,  in       1 area(s)  (  0%)
    bad-sector:        6 KiB,  in       3 area(s)  (  0%)
"""
    assert riplib.parse_ddrescuelog_t(text) == {
        "rescued": 8_000_000_000,
        "non_tried": 58_000_000,
        "non_trimmed": 4096,
        "non_scraped": 12_000,
        "bad_sector": 6 * 1024,
    }


def test_parse_ddrescuelog_t_rejects_output_missing_a_total() -> None:
    without_bad_sector = DDRESCUELOG_T_COMPLETE.replace("bad-sector", "bad-whatever")
    with pytest.raises(ValueError):
        riplib.parse_ddrescuelog_t(without_bad_sector)


# --- parse_mapfile / map_totals --------------------------------------------------------------

MAPFILE_COMPLETE = """\
# Mapfile. Created by GNU ddrescue version 1.30
# Command line: ddrescue -b 2048 -n /dev/sr0 DISC.raw.iso DISC.map
# Start time:   2026-11-03 03:55:14
# Current time: 2026-11-03 04:30:38
# Finished
# current_pos  current_status  current_pass
0x1F4480000     +               1
#      pos        size  status
0x00000000  0x1F4490000  +
"""

MAPFILE_INTERRUPTED = """\
# Mapfile. Created by GNU ddrescue version 1.30
# Command line: ddrescue -b 2048 -n /dev/sr0 DISC.raw.iso DISC.map
# Start time:   2026-11-03 03:55:14
# Current time: 2026-11-03 04:30:14
# Copying non-tried blocks... Pass 1 (forwards)
# current_pos  current_status  current_pass
0x1F0C50000     ?               1
#      pos        size  status
0x00000000  0x1F0C60000  +
0x1F0C60000  0x03830000  ?
"""


def test_parse_mapfile_reads_the_status_line_and_blocks() -> None:
    assert riplib.parse_mapfile(MAPFILE_INTERRUPTED) == riplib.Mapfile(
        current_status="?",
        blocks=(
            riplib.MapBlock(pos=0, size=0x1F0C60000, status="+"),
            riplib.MapBlock(pos=0x1F0C60000, size=0x03830000, status="?"),
        ),
    )


def test_map_totals_counts_exact_bytes_per_status() -> None:
    assert riplib.map_totals(riplib.parse_mapfile(MAPFILE_COMPLETE)) == {
        "rescued": 8_393_392_128,
        "non_tried": 0,
        "non_trimmed": 0,
        "non_scraped": 0,
        "bad_sector": 0,
    }
    assert riplib.map_totals(riplib.parse_mapfile(MAPFILE_INTERRUPTED)) == {
        "rescued": 0x1F0C60000,
        "non_tried": 0x03830000,
        "non_trimmed": 0,
        "non_scraped": 0,
        "bad_sector": 0,
    }


@pytest.mark.parametrize(
    "text",
    [
        "# only comments\n",
        MAPFILE_INTERRUPTED.replace("0x1F0C60000  0x03830000  ?", "0x1F0C70000  0x03830000  ?"),
        MAPFILE_INTERRUPTED.replace("0x03830000  ?", "0x03830000  X"),
    ],
    ids=["no-blocks", "gap-between-blocks", "unknown-status"],
)
def test_parse_mapfile_rejects_a_malformed_mapfile(text: str) -> None:
    with pytest.raises(ValueError):
        riplib.parse_mapfile(text)


# --- rip_gates -------------------------------------------------------------------------------

ALL_RESCUED = {
    "rescued": 8_393_392_128,
    "non_tried": 0,
    "non_trimmed": 0,
    "non_scraped": 0,
    "bad_sector": 0,
}


def test_rip_gates_pass_a_complete_full_size_image() -> None:
    gates = riplib.rip_gates(
        ALL_RESCUED,
        file_bytes=8_393_392_128,
        pvd_bytes=8_393_392_128,
        last_sector_nonzero=True,
        first_nonzero_trailing_sector=None,
    )
    assert gates == []


def test_rip_gates_name_every_failed_gate() -> None:
    # A short image: one sector less than the PVD volume (and that sector bad in the mapfile).
    totals = dict(ALL_RESCUED, rescued=8_393_390_080, bad_sector=2048)

    gates = riplib.rip_gates(
        totals,
        file_bytes=8_393_390_080,
        pvd_bytes=8_393_392_128,
        last_sector_nonzero=False,
        first_nonzero_trailing_sector=None,
    )

    assert [gate.split(":")[0] for gate in gates] == ["bad_sector", "size", "last_sector"]


# a test disc (2026-11-03): 2,135,696 PVD sectors, the drive returned 16 more, all zero.
NET_PVD_BYTES = 2_135_696 * 2048
NET_FILE_BYTES = 2_135_712 * 2048
NET_RESCUED = dict(ALL_RESCUED, rescued=NET_FILE_BYTES)


def test_rip_gates_pass_an_image_with_all_zero_sectors_past_the_volume() -> None:
    gates = riplib.rip_gates(
        NET_RESCUED,
        file_bytes=NET_FILE_BYTES,
        pvd_bytes=NET_PVD_BYTES,
        last_sector_nonzero=True,
        first_nonzero_trailing_sector=None,
    )
    assert gates == []


def test_rip_gates_fail_non_zero_data_past_the_volume_naming_its_first_sector() -> None:
    gates = riplib.rip_gates(
        NET_RESCUED,
        file_bytes=NET_FILE_BYTES,
        pvd_bytes=NET_PVD_BYTES,
        last_sector_nonzero=True,
        first_nonzero_trailing_sector=2_135_701,
    )
    assert gates == [
        "trailing: sector 2135701 past the PVD volume (2135696 sectors) is not all zero"
    ]


# --- scan_tail -------------------------------------------------------------------------------

VOLUME_SECTORS = 4  # a tiny synthetic "volume": non-zero data, then whatever follows it


def _image(tmp_path: Path, tail: bytes) -> Path:
    path = tmp_path / "disc.raw.iso"
    path.write_bytes(b"\xff" * (VOLUME_SECTORS * 2048) + tail)
    return path


def test_scan_tail_counts_all_zero_sectors_past_the_volume(tmp_path: Path) -> None:
    image = _image(tmp_path, bytes(16 * 2048))

    assert riplib.scan_tail(image, VOLUME_SECTORS * 2048) == riplib.Tail(
        sectors=16, zero_sectors=16, first_nonzero_sector=None
    )


def test_scan_tail_names_the_first_sector_holding_a_non_zero_byte(tmp_path: Path) -> None:
    tail = bytearray(16 * 2048)
    tail[9 * 2048 + 2047] = 1  # the last byte of the 10th trailing sector
    tail[12 * 2048] = 1
    image = _image(tmp_path, bytes(tail))

    assert riplib.scan_tail(image, VOLUME_SECTORS * 2048) == riplib.Tail(
        sectors=16, zero_sectors=14, first_nonzero_sector=VOLUME_SECTORS + 9
    )


@pytest.mark.parametrize("volume_sectors", [VOLUME_SECTORS, VOLUME_SECTORS + 1])
def test_scan_tail_finds_nothing_past_the_end_of_an_exact_or_short_image(
    tmp_path: Path, volume_sectors: int
) -> None:
    image = _image(tmp_path, b"")

    assert riplib.scan_tail(image, volume_sectors * 2048) == riplib.Tail(
        sectors=0, zero_sectors=0, first_nonzero_sector=None
    )


# --- udf_partition_end / the last_sector gate past the UDF partition ---------------------------

# A synthetic disc whose UDF partition is sectors 260..299, so it ends (one past) at sector 300.
# Sector 16 stands in for the volume's other data.
PARTITION_START, PARTITION_LENGTH = 260, 40
UDF_END = PARTITION_START + PARTITION_LENGTH
SLACK_UNEXPLAINED = (
    "last_sector: the image's last PVD sector is all zero and the UDF partition "
    "(last sector 299) does not explain it"
)


def _udf_image(tmp_path: Path, *, sectors: int, nonzero: list[int], avdp: bool = True) -> Path:
    return write_udf_image(
        tmp_path / "disc.raw.iso",
        sectors=sectors,
        partition_start=PARTITION_START,
        partition_length=PARTITION_LENGTH,
        nonzero=nonzero,
        avdp=avdp,
    )


def _gates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], image: Path, pvd_sectors: int
) -> tuple[int, dict[str, object]]:
    """Run the gates CLI on ``image`` with a complete mapfile; the exit code and the JSON fields the
    last_sector gate is about (a field the CLI does not print shows as ``"<absent>"``)."""
    mapfile = tmp_path / "disc.map"
    mapfile.write_text(f"0x0 +\n0x0 {image.stat().st_size:#x} +\n", encoding="utf-8")
    argv = [
        "gates",
        "--iso", str(image),
        "--map", str(mapfile),
        "--pvd-bytes", str(pvd_sectors * 2048),
    ]  # fmt: skip

    code = riplib.main(argv)

    out = json.loads(capsys.readouterr().out)
    keys = ("ok", "failures", "udf_partition_end", "volume_slack_sectors")
    return code, {key: out.get(key, "<absent>") for key in keys}


def test_udf_partition_end_is_one_past_the_partitions_last_sector(tmp_path: Path) -> None:
    image = _udf_image(tmp_path, sectors=UDF_END, nonzero=[16])

    assert riplib.udf_partition_end(image) == UDF_END


def test_udf_partition_end_is_none_without_an_anchor_at_sector_256(tmp_path: Path) -> None:
    image = _udf_image(tmp_path, sectors=UDF_END, nonzero=[16], avdp=False)

    assert riplib.udf_partition_end(image) is None


def test_gates_pass_a_blank_last_volume_sector_just_past_the_udf_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The PVD volume is one sector longer than the UDF partition; two zero sectors of padding follow.
    image = _udf_image(tmp_path, sectors=UDF_END + 3, nonzero=[16, UDF_END - 1])

    assert _gates(tmp_path, capsys, image, pvd_sectors=UDF_END + 1) == (
        0,
        {"ok": True, "failures": [], "udf_partition_end": UDF_END, "volume_slack_sectors": 1},
    )


def test_gates_fail_a_blank_last_volume_sector_when_the_partitions_last_sector_is_blank_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A truncated read: the partition's last sector came back zero as well.
    image = _udf_image(tmp_path, sectors=UDF_END + 1, nonzero=[16])

    assert _gates(tmp_path, capsys, image, pvd_sectors=UDF_END + 1) == (
        1,
        {
            "ok": False,
            "failures": [SLACK_UNEXPLAINED],
            "udf_partition_end": UDF_END,
            "volume_slack_sectors": 1,
        },
    )


def test_gates_fail_a_blank_last_volume_sector_without_a_udf_anchor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = _udf_image(tmp_path, sectors=UDF_END + 1, nonzero=[16, UDF_END - 1], avdp=False)

    assert _gates(tmp_path, capsys, image, pvd_sectors=UDF_END + 1) == (
        1,
        {
            "ok": False,
            "failures": ["last_sector: the image's last PVD sector is missing or all zero"],
            "udf_partition_end": None,
            "volume_slack_sectors": 0,
        },
    )


def test_gates_fail_a_non_zero_sector_inside_the_volume_slack(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Three slack sectors (300..302); the middle one holds data, the last PVD sector is blank.
    image = _udf_image(tmp_path, sectors=UDF_END + 3, nonzero=[16, UDF_END - 1, UDF_END + 1])

    assert _gates(tmp_path, capsys, image, pvd_sectors=UDF_END + 3) == (
        1,
        {
            "ok": False,
            "failures": [SLACK_UNEXPLAINED],
            "udf_partition_end": UDF_END,
            "volume_slack_sectors": 2,
        },
    )


# --- unrescued_vobs --------------------------------------------------------------------------

VOBS = [
    riplib.Vob(name="VTS_02_4.VOB", lba=2_054_960, size=1_073_739_776),
    riplib.Vob(name="VTS_02_5.VOB", lba=2_579_247, size=1_073_739_776),
]


def test_unrescued_vobs_names_the_vob_an_unrescued_block_falls_in() -> None:
    mapfile = riplib.Mapfile(
        current_status="+",
        blocks=(
            riplib.MapBlock(pos=0, size=2_579_300 * 2048, status="+"),
            riplib.MapBlock(pos=2_579_300 * 2048, size=2048, status="-"),
            riplib.MapBlock(pos=2_579_301 * 2048, size=1_000_000 * 2048, status="+"),
        ),
    )
    assert riplib.unrescued_vobs(mapfile, VOBS) == ["VTS_02_5.VOB"]


def test_unrescued_vobs_ignores_unrescued_blocks_outside_every_vob() -> None:
    mapfile = riplib.Mapfile(
        current_status="+",
        blocks=(
            riplib.MapBlock(pos=0, size=2048, status="-"),
            riplib.MapBlock(pos=2048, size=2_054_959 * 2048, status="+"),
            riplib.MapBlock(pos=2_054_960 * 2048, size=1_048_576 * 2048, status="+"),
        ),
    )
    assert riplib.unrescued_vobs(mapfile, VOBS) == []


# --- unrescued_ranges / the unrescued CLI ------------------------------------------------------

# A quick pass over a damaged disc: a bad block, a non-trimmed block, and a non-tried block at the
# image end whose size is not a whole number of sectors (sectors 12..13, the last one partial).
MAPFILE_PARTIAL = """\
# Mapfile. Created by GNU ddrescue version 1.30
# current_pos  current_status  current_pass
0x00006000     ?               1
#      pos        size  status
0x00000000  0x00002000  +
0x00002000  0x00001000  -
0x00003000  0x00000800  +
0x00003800  0x00001800  *
0x00005000  0x00001000  +
0x00006000  0x00000A00  ?
"""


def test_unrescued_ranges_lists_the_inclusive_sectors_of_every_block_not_rescued() -> None:
    mapfile = riplib.parse_mapfile(MAPFILE_PARTIAL)

    assert riplib.unrescued_ranges(mapfile) == [(4, 5), (7, 9), (12, 13)]


def test_unrescued_ranges_is_empty_for_a_complete_rescue() -> None:
    assert riplib.unrescued_ranges(riplib.parse_mapfile(MAPFILE_COMPLETE)) == []


def test_unrescued_cli_prints_the_unrescued_bytes_and_sector_ranges(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mapfile = tmp_path / "disc.map"
    mapfile.write_text(MAPFILE_PARTIAL, encoding="utf-8")

    code = riplib.main(["unrescued", "--map", str(mapfile)])

    assert code == 0
    assert json.loads(capsys.readouterr().out) == {
        "unrescued_bytes": 0x1000 + 0x1800 + 0xA00,
        "unrescued_ranges": [[4, 5], [7, 9], [12, 13]],
    }


# --- key-failures CLI -------------------------------------------------------------------------


def _key_failures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], keys: dict[str, str]
) -> tuple[int, dict[str, object]]:
    """Run key-failures on an auth-run JSON whose VOBs have the given key results (name -> key);
    the exit code and the printed JSON."""
    vobs = [
        {"name": name, "lba": 1000 * i, "size": 0 if key == "empty" else 2048, "key": key}
        for i, (name, key) in enumerate(keys.items(), start=1)
    ]
    keys_json = tmp_path / "keys-1.json"
    keys_json.write_text(json.dumps({"scrambled": True, "vobs": vobs}), encoding="utf-8")

    code = riplib.main(["key-failures", "--keys-json", str(keys_json)])

    return code, json.loads(capsys.readouterr().out)


def test_key_failures_tolerates_a_later_part_whose_title_sets_first_part_key_is_ok(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    keys = {
        "VIDEO_TS.VOB": "ok",
        "VTS_06_0.VOB": "empty",
        "VTS_06_1.VOB": "ok",
        "VTS_06_3.VOB": "ok",
        "VTS_06_4.VOB": "failed",
        "VTS_06_5.VOB": "ok",
    }

    assert _key_failures(tmp_path, capsys, keys) == (
        0,
        {
            "tolerable": True,
            "failed_vobs": ["VTS_06_4.VOB"],
            "reason": "each failed VOB is part 2-9 of a title set whose VTS_nn_1.VOB key is ok",
        },
    )


def test_key_failures_tolerates_an_auth_run_with_no_failures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    keys = {"VIDEO_TS.VOB": "ok", "VTS_01_0.VOB": "empty", "VTS_01_1.VOB": "ok"}

    assert _key_failures(tmp_path, capsys, keys) == (
        0,
        {"tolerable": True, "failed_vobs": [], "reason": None},
    )


@pytest.mark.parametrize(
    ("keys", "failed", "reason"),
    [
        (
            {"VTS_06_0.VOB": "ok", "VTS_06_1.VOB": "failed", "VTS_06_2.VOB": "ok"},
            ["VTS_06_1.VOB"],
            "VTS_06_1.VOB is not part 2-9 of a title set",
        ),
        (
            {"VTS_06_0.VOB": "failed", "VTS_06_1.VOB": "ok", "VTS_06_2.VOB": "ok"},
            ["VTS_06_0.VOB"],
            "VTS_06_0.VOB is not part 2-9 of a title set",
        ),
        (
            {"VTS_05_1.VOB": "ok", "VTS_06_0.VOB": "ok", "VTS_06_4.VOB": "failed"},
            ["VTS_06_4.VOB"],
            "VTS_06_4.VOB: VTS_06_1.VOB has no ok key",
        ),
    ],
    ids=["first-part", "menu-part", "no-first-part"],
)
def test_key_failures_refuses_a_failure_the_title_sets_first_part_key_does_not_cover(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    keys: dict[str, str],
    failed: list[str],
    reason: str,
) -> None:
    assert _key_failures(tmp_path, capsys, keys) == (
        1,
        {"tolerable": False, "failed_vobs": failed, "reason": reason},
    )


# --- plan_key_copy ---------------------------------------------------------------------------

SOURCE_KEYS = {
    "CACHEDIR.TAG": b"Signature: tag\n",
    "original-cache-dir.txt": b"DISC-2000102812240400-17a487205e\n",
    "DISC-2000102812240400-0000000000/0000036f47": b"db:fd:58:70:b9\r\r\n",
}


def test_plan_key_copy_copies_everything_into_an_empty_destination() -> None:
    assert riplib.plan_key_copy(SOURCE_KEYS, {}) == riplib.KeyCopyPlan(
        copy=tuple(sorted(SOURCE_KEYS)), identical=(), conflicts=(), extra=()
    )


def test_plan_key_copy_leaves_byte_identical_files_alone() -> None:
    assert riplib.plan_key_copy(SOURCE_KEYS, dict(SOURCE_KEYS)) == riplib.KeyCopyPlan(
        copy=(), identical=tuple(sorted(SOURCE_KEYS)), conflicts=(), extra=()
    )


def test_plan_key_copy_reports_a_differing_key_as_a_conflict_and_never_copies_it() -> None:
    key = "DISC-2000102812240400-0000000000/0000036f47"
    destination = {key: b"00:00:00:00:00\r\r\n", "DISC-2000102812240400-0000000000/1": b"x"}

    plan = riplib.plan_key_copy(SOURCE_KEYS, destination)

    assert plan == riplib.KeyCopyPlan(
        copy=("CACHEDIR.TAG", "original-cache-dir.txt"),
        identical=(),
        conflicts=(key,),
        extra=("DISC-2000102812240400-0000000000/1",),
    )


# --- copy-keys CLI ----------------------------------------------------------------------------


def _copy_keys_argv(tmp_path: Path, keys: dict[str, object]) -> list[str]:
    """An empty libdvdcss cache dir (what an unscrambled disc leaves) and its auth-run JSON."""
    cache_root = tmp_path / "cache"
    (cache_root / "MY_DISC-2000102812240400-").mkdir(parents=True)
    keys_json = tmp_path / "keys-1.json"
    keys_json.write_text(json.dumps(keys), encoding="utf-8")
    return [
        "copy-keys",
        "--cache-root", str(cache_root),
        "--cache-dir", "MY_DISC-2000102812240400-",
        "--dest", str(tmp_path / "MY_DISC.dvdcss"),
        "--image-dirname", "MY_DISC-2000102812240400-0000000000",
        "--keys-json", str(keys_json),
    ]  # fmt: skip


def test_copy_keys_skips_an_unscrambled_disc_with_no_key_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _copy_keys_argv(tmp_path, {"scrambled": False, "key_files": 0, "vobs": []})

    code = riplib.main(argv)

    assert code == 0
    assert json.loads(capsys.readouterr().out) == {
        "copy": [],
        "identical": [],
        "conflicts": [],
        "extra": [],
        "key_files": 0,
        "dest": None,
        "skipped": "unscrambled",
    }
    assert not (tmp_path / "MY_DISC.dvdcss").exists()


@pytest.mark.parametrize(
    "keys",
    [{"scrambled": True, "key_files": 0, "vobs": []}, {"key_files": 0, "vobs": []}],
    ids=["scrambled", "scrambled-field-missing"],
)
def test_copy_keys_fails_a_scrambled_disc_with_no_key_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], keys: dict[str, object]
) -> None:
    argv = _copy_keys_argv(tmp_path, keys)

    code = riplib.main(argv)

    assert code == 1
    assert capsys.readouterr().out == ""
    assert not (tmp_path / "MY_DISC.dvdcss").exists()


# --- summarize_prior / summarize_idet --------------------------------------------------------


def test_summarize_prior_counts_repeat_flags_and_progressive_frames() -> None:
    text = (
        "interlaced_frame=0|top_field_first=1|repeat_pict=1|\n"
        "interlaced_frame=0|top_field_first=1|repeat_pict=0|\n"
        "interlaced_frame=1|top_field_first=1|repeat_pict=0|\n"
        "interlaced_frame=0|top_field_first=0|repeat_pict=1|\n"
    )
    assert riplib.summarize_prior(text) == riplib.Prior(frames=4, rff_pct=50.0, prog_pct=75.0)


def test_summarize_prior_rejects_output_without_frames() -> None:
    with pytest.raises(ValueError):
        riplib.summarize_prior("\n")


IDET_TWO_FRAMES = """\
frame:0    pts:0       pts_time:0
lavfi.idet.repeated.current_frame=top
lavfi.idet.repeated.neither=0.00
lavfi.idet.single.current_frame=tff
lavfi.idet.multiple.current_frame=tff
lavfi.idet.multiple.tff=1.00
frame:1    pts:4504    pts_time:0.0500444
lavfi.idet.repeated.current_frame=neither
lavfi.idet.single.current_frame=progressive
lavfi.idet.multiple.current_frame=progressive
lavfi.idet.multiple.tff=1.00
"""


def test_summarize_idet_sums_the_per_frame_multiple_and_repeated_verdicts() -> None:
    stats = riplib.summarize_idet(IDET_TWO_FRAMES)

    assert stats == riplib.IdetStats(frames=2, tff=1, bff=0, repeated=1)
    assert (stats.interlaced_pct, stats.repeated_pct) == (50.0, 50.0)


def test_summarize_idet_rejects_output_without_frames() -> None:
    with pytest.raises(ValueError):
        riplib.summarize_idet("frame:0    pts:0       pts_time:0\n")


# --- parse_title_count -----------------------------------------------------------------------


def _vmgi(titles: int, *, magic: bytes = b"DVDVIDEO-VMG", tt_srpt_sector: int = 1) -> bytes:
    """A synthetic VIDEO_TS.IFO: VMGI header with TT_SRPT's sector at 0xC4, the table after it."""
    ifo = bytearray(3 * 2048)
    ifo[0:12] = magic
    struct.pack_into(">I", ifo, 0xC4, tt_srpt_sector)
    struct.pack_into(">H", ifo, tt_srpt_sector * 2048, titles)
    return bytes(ifo)


def test_parse_title_count_reads_the_number_of_titles_from_tt_srpt() -> None:
    assert riplib.parse_title_count(_vmgi(7, tt_srpt_sector=2)) == 7


@pytest.mark.parametrize(
    "vmgi",
    [
        _vmgi(7, magic=b"DVDVIDEO-VTS"),  # a title set IFO, not the VMGI
        _vmgi(0),  # no titles
        _vmgi(100),  # more than the DVD-Video maximum of 99
        _vmgi(7, tt_srpt_sector=2)[: 2 * 2048],  # truncated before the TT_SRPT sector
        _vmgi(7)[:0xC6],  # truncated inside the TT_SRPT pointer
    ],
    ids=["bad-magic", "zero", "over-99", "truncated-table", "truncated-header"],
)
def test_parse_title_count_rejects_a_bad_vmgi(vmgi: bytes) -> None:
    with pytest.raises(ValueError):
        riplib.parse_title_count(vmgi)


# --- triage_verdict --------------------------------------------------------------------------


def _idet(interlaced_per_10k: int, repeated_per_10k: int) -> object:
    return riplib.IdetStats(frames=10_000, tff=interlaced_per_10k, bff=0, repeated=repeated_per_10k)


@pytest.mark.parametrize(
    ("rff_pct", "interlaced", "repeated", "verdict"),
    [
        (30.0, 499, 0, "soft_telecine"),  # rff at its 30% floor, interlaced just under 5%
        (29.99, 0, 0, "unclear"),  # rff just under the soft-telecine floor, above 5%
        (4.99, 499, 0, "progressive"),  # both just under 5%
        (5.0, 0, 0, "unclear"),  # rff at 5% is no longer progressive
        (40.0, 500, 1000, "hard_telecine-like"),  # interlaced at 5%, repeated at 10%
        (0.0, 500, 999, "interlaced-like"),  # repeated just under 10%
        (50.0, 500, 0, "interlaced-like"),  # combing overrides a high rff
    ],
)
def test_triage_verdict_applies_each_rule_at_its_boundary(
    rff_pct: float, interlaced: int, repeated: int, verdict: str
) -> None:
    assert riplib.triage_verdict(rff_pct, 100.0, _idet(interlaced, repeated)) == verdict
