"""Stage 8: each check at its boundary, the audio lag on a shifted signal, the packet-based frame
count, video_start_offset (D20), sixty_i_decimated (D16), [integration] contact sheets."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from dvdup.models import QcCheck
from dvdup.stages import qc
from tests.fakes import FakeRunner, ok
from tests.helpers import make_recipe


def test_duration_boundary() -> None:
    assert qc.check_duration(100.100, 100.0).status == "pass"
    assert qc.check_duration(100.1011, 100.0).status == "fail"


@pytest.mark.parametrize(("action", "rff", "coded", "expected"), [
    ("none", 300, 240, 300), ("ignore_rff", 300, 240, 240), ("decimate", 94, 94, 76),
    ("ivtc", 90, 90, 72), ("hybrid", 91, 91, 73), ("bob", 90, 90, 180)])
def test_expected_frames_from_cadence_math(action: str, rff: int, coded: int,
                                           expected: int) -> None:
    out_fps = {"none": "30000/1001", "bob": "60000/1001"}.get(action, "24000/1001")
    recipe = make_recipe(**{"plan.action": action, "plan.output_fps": out_fps,
                            "source.frames_rff": rff, "source.frames_coded": coded,
                            "cadence.field_order": "tff"})
    assert qc.expected_frames(recipe) == expected


def test_frame_check_is_exact() -> None:
    assert qc.check_frames(72, 72).status == "pass"
    assert qc.check_frames(73, 72).status == "fail"


def test_frame_count_counts_packets_not_r_frame_rate(tmp_path: Path) -> None:
    def handler(tool: str, args: list[str], stdout: Path | None) -> Any:
        if tool == "ffprobe" and "-count_packets" in args:
            return ok(args, json.dumps({"streams": [{"nb_read_packets": "5000",
                                                     "r_frame_rate": "19001/317"}]}))
        return None

    runner = FakeRunner(handler)
    assert qc.count_frames(runner, tmp_path / "x.mkv") == 5000
    (args,) = runner.calls_of("ffprobe")
    assert "r_frame_rate" not in " ".join(args)


@pytest.mark.parametrize(("action", "combed", "residual", "status"), [
    ("none", 0.5, None, "pass"), ("none", 0.51, None, "fail"),
    ("ignore_rff", 0.6, None, "fail"), ("decimate", 0.4, None, "pass"),
    ("ivtc", 1.144, 0.144, "pass"), ("ivtc", 1.2, 0.144, "fail"),
    ("hybrid", 8.0, 7.9, "pass"), ("bob", 3.0, 96.0, "warn"), ("bob", 0.0, 96.0, "pass")])
def test_output_combing(action: str, combed: float, residual: float | None, status: str) -> None:
    assert qc.check_combing(action, combed, residual).status == status


def _noise(n: int, seed: int = 1) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(n).astype(np.float64)


def test_audio_lag_of_a_shifted_signal() -> None:
    rate = 8000
    ref = _noise(rate * 10)
    shifted = np.concatenate([np.zeros(320), ref[:-320]])  # 40 ms late
    assert qc.audio_lag_ms(ref, shifted, rate) == pytest.approx(40.0, abs=0.2)
    assert qc.audio_lag_ms(ref, ref, rate) == pytest.approx(0.0, abs=0.2)
    early = ref[80:]  # 10 ms early
    assert qc.audio_lag_ms(ref, early, rate) == pytest.approx(-10.0, abs=0.2)


def test_audio_check_boundaries() -> None:
    assert qc.check_audio(20.0, 20.0).status == "pass"
    assert qc.check_audio(20.2, 20.2).status == "fail"
    assert qc.check_audio(5.0, 15.0).status == "pass"
    assert qc.check_audio(0.0, 10.5).status == "fail"  # drift


def test_video_start_offset_boundary() -> None:
    assert qc.check_video_start(107.0, 106.0).status == "pass"
    assert qc.check_video_start(108.0, 106.0).status == "fail"


SEGS = [{"start_s": 10.0, "end_s": 14.5, "start_frame": 300, "end_frame": 435},
        {"start_s": 40.0, "end_s": 42.0, "start_frame": 1199, "end_frame": 1259}]


def test_sixty_i_decimated_warns_on_hand_set_hybrid() -> None:
    recipe = make_recipe(**{"cadence.kind": "mixed", "cadence.override": True,
                            "plan.action": "hybrid", "cadence.evidence.residual_segments": SEGS})
    check = qc.check_sixty_i(recipe)
    assert check.status == "warn"
    assert check.message == "6.5 s of 60i content output at 23.976 (judder expected)"


def test_sixty_i_decimated_passes_without_segments_or_for_other_actions() -> None:
    assert qc.check_sixty_i(make_recipe(**{"plan.action": "hybrid", "cadence.kind": "mixed",
                                           "cadence.override": True})).status == "pass"
    assert qc.check_sixty_i(make_recipe(**{"cadence.evidence.residual_segments": SEGS})
                            ).status == "pass"


def test_warn_never_makes_exit_2() -> None:
    checks = [QcCheck(name="a", status="pass"), QcCheck(name="sixty_i_decimated", status="warn")]
    assert qc.exit_code(checks) == 0
    assert qc.exit_code([*checks, QcCheck(name="b", status="fail")]) == 2


# ---- integration ------------------------------------------------------------------------------


@pytest.mark.integration
def test_contact_sheets_have_12_tiles(tmp_path: Path) -> None:
    from dvdup.tools import SubprocessRunner
    from tests.clips import make_clip

    source = make_clip(tmp_path / "source.mkv", seconds=3.0, audio=None)
    out = tmp_path / "out.mkv"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source), "-vf",
                    "scale=1440:1080,setsar=1", "-c:v", "libx264", "-preset", "ultrafast",
                    str(out)], check=True)
    sheets = qc.contact_sheets(SubprocessRunner(), out, source, 3.0, tmp_path / "qc", None)
    for path in sheets:
        dims = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height",
                               "-of", "csv=p=0", str(path)], capture_output=True, text=True,
                              check=True).stdout.strip()
        w, h = (int(x) for x in dims.split(","))
        tiles = (w // qc.TILE_W) * (h // qc.TILE_H)
        assert tiles == (24 if path.name == "sheet_side_by_side.png" else 12), path
    assert [p.name for p in sheets] == ["sheet_output.png", "sheet_source.png",
                                        "sheet_side_by_side.png"]
