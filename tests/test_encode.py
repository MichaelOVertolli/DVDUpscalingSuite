"""Stage 6: x265 argv, preset precedence, --pools, the relay hash, the manifest, dry-run,
[integration] the tier-2 hash across runs and thread counts, and a decodable stream."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.models import Manifest, Recipe, dump_recipe
from dvdup.stages.encode import encode_title, mkvmerge_argv, x265_argv
from dvdup.tools import SubprocessRunner
from tests.fakes import FakeRunner, ok
from tests.helpers import make_recipe

AFFINITY = len(os.sched_getaffinity(0))


def test_default_x265_argv() -> None:
    argv = x265_argv(make_recipe(), Path("v.hevc"), preset=None, pools=None, frame_threads=None)
    assert argv[:5] == ["--y4m", "--input", "-", "--output", "v.hevc"]
    joined = " ".join(argv)
    assert "--crf 18 --preset medium --profile main10 --output-depth 10" in joined
    assert ("--colorprim smpte170m --transfer smpte170m --colormatrix smpte170m --range limited "
            "--chromaloc 0") in joined
    assert "--sar 1:1 --fps 24000/1001" in joined
    assert argv[argv.index("--pools") + 1] == str(AFFINITY)
    assert "--frame-threads" not in argv


def test_preset_precedence() -> None:
    recipe = make_recipe(encode={"preset": "slow"})
    assert "slow" in x265_argv(recipe, Path("v"), preset=None, pools=None, frame_threads=None)
    argv = x265_argv(recipe, Path("v"), preset="fast", pools=None, frame_threads=None)
    assert argv[argv.index("--preset") + 1] == "fast"


def test_pools_frame_threads_and_extra_args_last() -> None:
    recipe = make_recipe(encode={"pools": 3, "frame_threads": 2,
                                       "extra_args": ["--no-sao"]})
    argv = x265_argv(recipe, Path("v"), preset=None, pools=None, frame_threads=None)
    assert argv[argv.index("--pools") + 1] == "3"
    assert argv[argv.index("--frame-threads") + 1] == "2"
    assert argv[-1] == "--no-sao"
    over = x265_argv(recipe, Path("v"), preset=None, pools=7, frame_threads=None)
    assert over[over.index("--pools") + 1] == "7"


def test_depth_8_uses_main() -> None:
    argv = x265_argv(make_recipe(encode={"depth": 8}), Path("v"), preset=None,
                     pools=None, frame_threads=None)
    assert "--profile main --output-depth 8" in " ".join(argv)


@pytest.mark.parametrize(("fps", "duration"), [("24000/1001", "0:24000/1001p"),
                                               ("30000/1001", "0:30000/1001p"),
                                               ("60000/1001", "0:60000/1001p")])
def test_hevc_to_mkv_carries_the_default_duration(fps: str, duration: str) -> None:
    assert mkvmerge_argv(Path("video.mkv"), Path("video.hevc"), fps) == [
        "-o", "video.mkv", "--default-duration", duration, "video.hevc"]


def _title(tmp_path: Path, recipe: Recipe, runner: Any) -> Context:
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out", runner=runner)
    title = ctx.disc(recipe.disc_id).title(recipe.title)
    title.path.mkdir(parents=True)
    title.recipe.write_text(dump_recipe(recipe), encoding="utf-8")
    (title.path / "source.mkv").write_bytes(b"src")
    title.script.write_text("# script\n", encoding="utf-8")
    return ctx


def _fake() -> FakeRunner:
    def handler(tool: str, args: list[str], stdout: Path | None) -> Any:
        if tool == "vspipe" and args[0] == "--info":
            return ok(args, "Width: 1440\nHeight: 1080\nFrames: 72\nFPS: 24000/1001 (23.976 fps)\n")
        if tool in ("vspipe", "x265", "mkvmerge"):
            return ok(args)
        return None

    return FakeRunner(handler)


def test_cli_preset_overrides_without_editing_the_recipe(tmp_path: Path) -> None:
    recipe = make_recipe(encode={"preset": "slow"})
    runner = _fake()
    ctx = _title(tmp_path, recipe, runner)
    title = ctx.disc(recipe.disc_id).title(1)
    before = title.recipe.read_bytes()
    manifest = encode_title(ctx, recipe.disc_id, 1, preset="veryfast")
    assert isinstance(manifest, Manifest)
    (x265,) = runner.calls_of("x265")
    assert x265[x265.index("--preset") + 1] == "veryfast"
    assert title.recipe.read_bytes() == before
    saved = json.loads(title.manifest.read_text(encoding="utf-8"))
    assert saved["preset"] == "veryfast"
    assert saved["pools"] == AFFINITY
    assert saved["frames"] == 72
    assert saved["recipe_sha256"] == hashlib.sha256(before).hexdigest()
    assert set(saved["argv"]) == {"vspipe", "x265", "mkvmerge"}
    assert saved["argv"]["mkvmerge"][-3:] == ["--default-duration", "0:24000/1001p",
                                               str(title.hevc)]
    assert {"x265", "vspipe", "mkvmerge"} <= set(saved["tool_versions"])


def test_threads_go_to_vspipe(tmp_path: Path) -> None:
    runner = _fake()
    ctx = _title(tmp_path, make_recipe(encode={"threads": 3}), runner)
    encode_title(ctx, "0123456789abcdef", 1)
    relay = next(a for a in runner.calls_of("vspipe") if a[0] != "--info")
    assert relay[:4] == ["-c", "y4m", "-a", "dvdup_threads=3"]


def test_dry_run_prints_argv_and_runs_nothing(tmp_path: Path,
                                              capsys: pytest.CaptureFixture[str]) -> None:
    runner = _fake()
    ctx = _title(tmp_path, make_recipe(), runner)
    result = encode_title(ctx, "0123456789abcdef", 1, dry_run=True)
    assert result is None
    assert runner.calls == []
    out = capsys.readouterr().out
    assert "vspipe -c y4m" in out and "x265 --y4m" in out and "--default-duration" in out


def test_convert_709_is_rejected_in_v1(tmp_path: Path) -> None:
    ctx = _title(tmp_path, make_recipe(encode={"color": "convert_709"}), _fake())
    with pytest.raises(DvdupError, match="convert_709"):
        encode_title(ctx, "0123456789abcdef", 1)


def test_relay_hash_is_the_sha256_of_every_byte(tmp_path: Path, stub_path: Callable[..., Path],
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    stub_path("vspipe", "x265", "mkvmerge")
    size = 5 * 1024 * 1024 + 3
    sink = tmp_path / "x265-input.bin"
    monkeypatch.setenv("STUB_VSPIPE_EMIT_BYTES", str(size))
    monkeypatch.setenv("STUB_X265_SINK", str(sink))
    ctx = _title(tmp_path, make_recipe(), SubprocessRunner())
    manifest = encode_title(ctx, "0123456789abcdef", 1)
    assert manifest is not None
    data = sink.read_bytes()
    assert len(data) == size == manifest.stream_bytes
    assert manifest.stream_sha256 == hashlib.sha256(data).hexdigest()


# ---- integration ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from tests.clips import make_clip

    return make_clip(tmp_path_factory.mktemp("enc") / "source.mkv", kind="telecine",
                     seconds=1.2, audio=None)


ACTION = {
    "ivtc": {},
    "bob": {"cadence.kind": "interlaced", "plan.action": "bob", "plan.output_fps": "60000/1001"},
    "hybrid": {"cadence.kind": "mixed", "cadence.override": True, "plan.action": "hybrid",
               "cadence.evidence.residual_segments": [
                   {"start_s": 0.2, "end_s": 0.6, "start_frame": 6, "end_frame": 18}]},
}


@pytest.mark.integration
@pytest.mark.parametrize("action", sorted(ACTION))
def test_tier2_hash_stable_across_runs_and_threads(action: str, clip: Path,
                                                   tmp_path: Path) -> None:
    from dvdup.stages.filter import filter_title

    recipe = make_recipe(**{**ACTION[action], "encode": {"threads": 1}})
    ctx = _title(tmp_path, recipe, SubprocessRunner())
    title = ctx.disc(recipe.disc_id).title(1)
    (title.path / "source.mkv").unlink()
    (title.path / "source.mkv").symlink_to(clip)
    filter_title(ctx, recipe.disc_id, 1)
    one = encode_title(ctx, recipe.disc_id, 1, preset="ultrafast")
    ctx.force = True
    again = encode_title(ctx, recipe.disc_id, 1, preset="ultrafast")
    four = encode_title(ctx, recipe.disc_id, 1, preset="ultrafast", threads=4)
    assert one is not None and again is not None and four is not None
    assert one.stream_sha256 == again.stream_sha256 == four.stream_sha256
    assert four.threads == 4
    packets = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                              "-count_packets", "-show_entries", "stream=nb_read_packets",
                              "-of", "csv=p=0", str(title.video)], capture_output=True,
                             text=True, check=True).stdout.strip()
    assert int(packets) == one.frames > 0
