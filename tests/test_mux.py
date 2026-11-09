"""Stage 7: mkvmerge argv (one default audio, forced subs, attachment, --sync from BestSource's
first timecode), the VobSub size: fix, the D20 start-offset check, the duration guard."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.models import Manifest, Recipe, dump_model, dump_recipe
from dvdup.stages.mux import add_size_line, mux_argv, mux_title, verify_start
from dvdup.tools import SubprocessRunner
from tests.fakes import FakeRunner, ok
from tests.helpers import make_recipe

AUDIO = [{"id": 1, "codec": "AC-3", "lang": "eng", "name": "Stereo", "default": False,
          "copy": True},
         {"id": 2, "codec": "AC-3", "lang": "fre", "name": "Francais", "default": True,
          "copy": True},
         {"id": 3, "codec": "AC-3", "lang": "eng", "name": "Commentary", "default": False,
          "copy": False}]
SUBS = [{"id": 4, "lang": "eng", "name": "English", "forced": False, "default": False,
         "copy": True},
        {"id": 5, "lang": "eng", "name": "Forced", "forced": True, "default": True,
         "copy": True}]


def _recipe(**more: Any) -> Recipe:
    return make_recipe(**{"tracks.audio": AUDIO, "tracks.subtitles": SUBS, **more})


def _argv(recipe: Recipe, idx: dict[int, Path] | None = None) -> list[str]:
    return mux_argv(recipe, out=Path("out/T.partial.mkv"), video=Path("video.mkv"),
                    source=Path("source.mkv"), manifest=Path("manifest.json"),
                    idx=idx if idx is not None else {4: Path("4.idx"), 5: Path("5.idx")})


def _pairs(argv: list[str], flag: str) -> list[str]:
    return [argv[i + 1] for i, a in enumerate(argv) if a == flag]


def test_argv_shape_and_one_default_audio() -> None:
    argv = _argv(_recipe())
    assert argv[:7] == ["-o", "out/T.partial.mkv", "--no-global-tags", "--sync", "0:0",
                        "video.mkv", "--no-video"]
    src = argv.index("source.mkv")
    assert "--audio-tracks" in argv and argv[argv.index("--audio-tracks") + 1] == "1,2"
    assert _pairs(argv[:src], "--default-track-flag") == ["1:0", "2:1"]
    assert _pairs(argv[:src], "--language") == ["1:eng", "2:fre"]
    assert _pairs(argv[:src], "--track-name") == ["1:Stereo", "2:Francais"]
    assert "--no-subtitles" in argv[:src]
    assert "--no-chapters" not in argv
    assert not [a for a in argv if a.startswith("-c:a")]


def test_vobsub_idx_files_carry_their_flags() -> None:
    argv = _argv(_recipe())
    i4, i5 = argv.index("4.idx"), argv.index("5.idx")
    assert argv[i4 - 8:i4] == ["--language", "0:eng", "--track-name", "0:English",
                               "--default-track-flag", "0:0", "--forced-display-flag", "0:0"]
    assert argv[i5 - 8:i5] == ["--language", "0:eng", "--track-name", "0:Forced",
                               "--default-track-flag", "0:1", "--forced-display-flag", "0:1"]


def test_empty_vobsub_tracks_pass_through_from_source() -> None:
    argv = _argv(_recipe(), idx={5: Path("5.idx")})
    src = argv.index("source.mkv")
    assert argv[argv.index("--subtitle-tracks") + 1] == "4" and argv.index("--subtitle-tracks") < src
    assert "4.idx" not in argv


def test_attachment_and_chapters_flag() -> None:
    argv = _argv(_recipe(**{"tracks.chapters": False}))
    a = argv.index("--attach-file")
    assert argv[a - 4:a + 2] == ["--attachment-mime-type", "application/json",
                                 "--attachment-name", "dvdup-manifest.json", "--attach-file",
                                 "manifest.json"]
    assert "--no-chapters" in argv[:argv.index("source.mkv")]


def test_sync_comes_from_bestsource_first_timecode_not_start_time() -> None:
    # M0 `prog`: decodable B-frames at 0.000, the I-frame (ffprobe start_time) at 0.067
    recipe = _recipe(**{"source.first_pts_ms": 0.0})
    assert _argv(recipe)[3:5] == ["--sync", "0:0"]
    assert _argv(_recipe(**{"source.first_pts_ms": 106.4}))[3:5] == ["--sync", "0:106"]


def test_size_line_goes_after_the_header() -> None:
    idx = "# VobSub index file, v7 (do not modify this line!)\n# comment\npalette: 000000\n"
    lines = add_size_line(idx, 720, 480).splitlines()
    assert lines[0].startswith("# VobSub index file, v7")
    assert lines[1] == "size: 720x480"
    assert lines[3] == "palette: 000000"
    assert add_size_line(add_size_line(idx, 720, 480), 720, 480).count("size:") == 1


def _pts_runner(out_ms: float, src_ms: float) -> FakeRunner:
    def handler(tool: str, args: list[str], stdout: Path | None) -> Any:
        if tool == "ffprobe" and "frame=pts_time" in args:
            ms = out_ms if "partial" in args[-1] else src_ms
            return ok(args, f"{ms / 1000:.6f},\n")
        return None

    return FakeRunner(handler)


def test_start_offset_check_boundary(tmp_path: Path) -> None:
    out, src = tmp_path / "x.partial.mkv", tmp_path / "source.mkv"
    assert verify_start(_pts_runner(107.0, 106.0), out, src) == pytest.approx(1.0)
    with pytest.raises(DvdupError, match="start"):
        verify_start(_pts_runner(108.0, 106.0), out, src)


def _mux_ctx(tmp_path: Path, runner: Any, recipe: Recipe) -> Context:
    """A title with a video.mkv whose manifest matches the recipe (as `dvdup encode` writes)."""
    from dvdup.stages.encode import current_video_sha256

    ctx = Context(work=tmp_path / "work", out=tmp_path / "out", runner=runner)
    title = ctx.disc(recipe.disc_id).title(1)
    title.path.mkdir(parents=True)
    title.recipe.write_text(dump_recipe(recipe), encoding="utf-8")
    for f in (title.video, title.source):
        f.write_text("x", encoding="utf-8")
    manifest = Manifest(dvdup_version="test", recipe_sha256="r", stream_sha256="s",
                        stream_bytes=0, frames=1, output_fps=recipe.plan.output_fps,
                        preset="medium", pools=2, tool_versions={}, argv={}, encoded_at="now")
    manifest.video_sha256 = current_video_sha256(recipe, title, manifest)
    title.manifest.write_text(dump_model(manifest), encoding="utf-8")
    return ctx


def _mux_fake(out_ms: float, duration: float) -> FakeRunner:
    def handler(tool: str, args: list[str], stdout: Path | None) -> Any:
        if tool == "mkvmerge" and "-o" in args:
            Path(args[args.index("-o") + 1]).write_text("mkv", encoding="utf-8")
            return ok(args)
        if tool == "ffprobe" and "frame=pts_time" in args:
            ms = out_ms if "partial" in args[-1] else 0.0
            return ok(args, f"{ms / 1000:.6f},\n")
        if tool == "ffprobe" and "format=duration" in args:
            return ok(args, json.dumps({"format": {"duration": str(duration)}}))
        return None

    return FakeRunner(handler)


def test_start_offset_failure_deletes_the_partial(tmp_path: Path) -> None:
    recipe = make_recipe()
    ctx = _mux_ctx(tmp_path, _mux_fake(2.0, 10.0), recipe)
    with pytest.raises(DvdupError, match="start"):
        mux_title(ctx, recipe.disc_id, 1)
    assert list((tmp_path / "out").glob("*.mkv")) == []


def test_duration_guard_deletes_the_partial(tmp_path: Path) -> None:
    recipe = make_recipe()
    ctx = _mux_ctx(tmp_path, _mux_fake(0.0, 10.2), recipe)
    with pytest.raises(DvdupError, match="duration"):
        mux_title(ctx, recipe.disc_id, 1)
    assert list((tmp_path / "out").glob("*.mkv")) == []


def test_success_renames_and_copies_the_manifest(tmp_path: Path) -> None:
    recipe = make_recipe()
    ctx = _mux_ctx(tmp_path, _mux_fake(1.0, 10.05), recipe)
    out = mux_title(ctx, recipe.disc_id, 1)
    assert out == (tmp_path / "out" / "Test Title.mkv").resolve()
    assert out.exists() and not list((tmp_path / "out").glob("*.partial.mkv"))
    assert (tmp_path / "out" / "Test Title.manifest.json").exists()


def test_unnamed_title_needs_a_label(tmp_path: Path) -> None:
    from dvdup.errors import NeedsHumanError

    recipe = make_recipe(output_name=None)
    ctx = _mux_ctx(tmp_path, _mux_fake(0.0, 10.0), recipe)
    with pytest.raises(NeedsHumanError, match="label"):
        mux_title(ctx, recipe.disc_id, 1)


def _mkvmerge_outputs(runner: FakeRunner) -> int:
    return sum("-o" in a for a in runner.calls_of("mkvmerge"))


def test_a_new_source_mkv_reruns_the_mux(tmp_path: Path) -> None:
    recipe = make_recipe()
    runner = _mux_fake(0.0, 10.0)
    ctx = _mux_ctx(tmp_path, runner, recipe)
    mux_title(ctx, recipe.disc_id, 1)
    mux_title(ctx, recipe.disc_id, 1)
    assert _mkvmerge_outputs(runner) == 1  # the stamp matches
    ctx.disc(recipe.disc_id).title(1).source.write_text("demuxed again", encoding="utf-8")
    mux_title(ctx, recipe.disc_id, 1)
    assert _mkvmerge_outputs(runner) == 2


def test_the_manifest_copy_stays_inside_out(tmp_path: Path) -> None:
    from dvdup.errors import ContainmentError

    recipe = make_recipe()
    ctx = _mux_ctx(tmp_path, _mux_fake(0.0, 10.0), recipe)
    outside = tmp_path / "elsewhere.json"
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "Test Title.manifest.json").symlink_to(outside)
    with pytest.raises(ContainmentError):
        mux_title(ctx, recipe.disc_id, 1)
    assert not outside.exists()


def _encoded(tmp_path: Path) -> tuple[Context, Recipe]:
    """recipe -> filter -> encode (faked tools), with a runner that also serves mux."""
    from dvdup.stages.encode import encode_title
    from dvdup.stages.filter import filter_title

    def encoder(tool: str, args: list[str], stdout: Path | None) -> Any:
        if tool == "vspipe" and args[0] == "--info":
            return ok(args, "Frames: 240\n")
        if tool == "x265":
            Path(args[args.index("--output") + 1]).write_bytes(b"hevc")
            return ok(args)
        return ok(args) if tool == "vspipe" else None

    recipe = make_recipe()
    ctx = _mux_ctx(tmp_path, FakeRunner(encoder, *_mux_fake(0.0, 10.0).handlers), recipe)
    for f in (ctx.disc(recipe.disc_id).title(1).video, ctx.disc(recipe.disc_id).title(1).manifest):
        f.unlink()
    filter_title(ctx, recipe.disc_id, 1)
    encode_title(ctx, recipe.disc_id, 1)
    return ctx, recipe


def test_mux_takes_a_video_whose_hash_matches_the_recipe(tmp_path: Path) -> None:
    ctx, recipe = _encoded(tmp_path)
    title = ctx.disc(recipe.disc_id).title(1)
    # a new name and a track language do not touch the video
    edited = make_recipe(output_name="Renamed", **{"tracks.audio": [
        {"id": 1, "codec": "AC-3", "lang": "de", "name": "Stereo", "default": True,
         "copy": True}]})
    title.recipe.write_text(dump_recipe(edited), encoding="utf-8")
    assert mux_title(ctx, recipe.disc_id, 1).name == "Renamed.mkv"


def test_mux_refuses_a_video_encoded_from_another_recipe(tmp_path: Path) -> None:
    ctx, recipe = _encoded(tmp_path)
    title = ctx.disc(recipe.disc_id).title(1)
    edited = make_recipe(**{"plan.crop": [8, 8, 0, 0], "plan.target": None})
    title.recipe.write_text(dump_recipe(edited), encoding="utf-8")
    with pytest.raises(DvdupError, match="dvdup encode"):
        mux_title(ctx, recipe.disc_id, 1)
    assert list((tmp_path / "out").glob("*.mkv")) == []


# ---- integration ------------------------------------------------------------------------------


def _ffprobe_first_pts(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "frame=pts_time", "-read_intervals", "%+#1", "-of", "csv=p=0",
                          str(path)], capture_output=True, text=True, check=True).stdout
    return float(out.strip().strip(",")) * 1000


@pytest.mark.integration
def test_open_gop_cut_ffprobe_first_decoded_equals_bestsource_frame_0(tmp_path: Path) -> None:
    """D20's reference is independent of --sync only if these agree (Unit 2 check)."""
    from dvdup.versions import vs_python
    from tests.clips import make_clip

    vob = make_clip(tmp_path / "og.vob", seconds=4, container="vob", open_gop=True)
    cut = tmp_path / "og_cut.vob"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", "2.0", "-i", str(vob),
                    "-map", "0:v", "-map", "0:a", "-c", "copy", "-f", "vob", str(cut)],
                   check=True)
    mkv = tmp_path / "source.mkv"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(cut), "-map", "0",
                    "-c", "copy", str(mkv)], check=True)
    packets = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "packet=pts_time", "-of", "csv=p=0", str(mkv)], capture_output=True,
                             text=True, check=True).stdout.split()
    pts = [float(p.strip(",")) for p in packets[:4]]
    assert pts[1] < pts[0]  # open GOP: leading B-frames before the I-frame
    tc = tmp_path / "tc.txt"
    subprocess.run([vs_python(), "-c", ("import sys, vapoursynth as vs; vs.core.bs.VideoSource("
                    "sys.argv[1], rff=False, timecodes=sys.argv[2])"), str(mkv), str(tc)],
                   check=True)
    from dvdup.vs.analyze import first_timecode_ms

    assert _ffprobe_first_pts(mkv) == pytest.approx(first_timecode_ms(tc), abs=0.5)


@pytest.fixture(scope="module")
def muxed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """A dvdauthor title with a VobSub track, demuxed, re-timed so its video starts at 106 ms,
    analysed (frames.json from BestSource), filtered, encoded and muxed for real."""
    from dvdup.stages.classify.stage import run_analysis_script
    from dvdup.stages.demux import demux_title
    from dvdup.stages.encode import encode_title
    from dvdup.stages.filter import filter_title
    from dvdup.stages.ingest import ingest
    from dvdup.stages.probe import load_titles, probe
    from tests.dvd_structure import TitleSpec, build_video_ts

    base = tmp_path_factory.mktemp("mux")
    root = build_video_ts(base / "disc", [TitleSpec(seconds=3.0, subtitle=True)])
    ctx = Context(work=base / "work", out=base / "out")
    disc_id = ingest(ctx, root)
    probe(ctx, disc_id)
    info = demux_title(ctx, disc_id, 1)
    title = ctx.disc(disc_id).title(1)
    delayed = title.path / "delayed.mkv"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-itsoffset", "0.106", "-i",
                    str(title.source), "-i", str(title.source), "-map", "0:v", "-map", "1:a",
                    "-map", "1:s", "-c", "copy", "-map_chapters", "1", str(delayed)], check=True)
    shutil.move(str(delayed), str(title.source))
    log = ctx.stage_log(ctx.disc(disc_id), "test", title)
    run_analysis_script(ctx, title, None, "tff", log)
    frames = json.loads((title.analysis / "frames.json").read_text(encoding="utf-8"))
    from dvdup.stages.classify.stage import tracks_from
    from dvdup.stages.demux import probe_duration, track_list

    info.tracks = track_list(ctx.runner, title.source)
    tracks = tracks_from(info)
    tracks.subtitles[0].forced = True
    recipe = make_recipe(**{
        "disc_id": disc_id, "cadence.kind": "progressive", "cadence.field_order": "progressive",
        "plan.action": "none", "plan.output_fps": "30000/1001",
        "source.first_pts_ms": frames["first_pts_ms"],
        "source.duration_s": probe_duration(ctx.runner, title.source),
        "tracks": tracks.model_dump(by_alias=True), "output_name": "Synthetic One"})
    title.recipe.write_text(dump_recipe(recipe), encoding="utf-8")
    filter_title(ctx, disc_id, 1)
    encode_title(ctx, disc_id, 1, preset="ultrafast")
    out = mux_title(ctx, disc_id, 1)
    assert load_titles(ctx, disc_id).get(1).rejected_reason == "too_short"  # 3 s synthetic
    return {"ctx": ctx, "disc_id": disc_id, "title": title, "out": out, "frames": frames}


@pytest.mark.integration
def test_bestsource_first_timecode_is_the_106_ms_start(muxed: dict[str, Any]) -> None:
    assert muxed["frames"]["first_pts_ms"] == pytest.approx(106.0, abs=1.0)


@pytest.mark.integration
def test_muxed_video_starts_at_106_ms(muxed: dict[str, Any]) -> None:
    assert _ffprobe_first_pts(muxed["out"]) == pytest.approx(
        _ffprobe_first_pts(muxed["title"].source), abs=1.0)
    assert _ffprobe_first_pts(muxed["out"]) == pytest.approx(106.0, abs=1.5)


@pytest.mark.integration
def test_vobsub_size_and_flags_survive(muxed: dict[str, Any]) -> None:
    data = json.loads(subprocess.run(["mkvmerge", "-J", str(muxed["out"])], capture_output=True,
                                     text=True, check=True).stdout)
    subs = [t for t in data["tracks"] if t["type"] == "subtitles"]
    assert len(subs) == 1
    private = bytes.fromhex(subs[0]["properties"]["codec_private_data"]).decode()
    assert "size: 720x480" in private and "palette:" in private
    assert subs[0]["properties"]["forced_track"] is True
    audio = [t for t in data["tracks"] if t["type"] == "audio"]
    assert [a["properties"]["default_track"] for a in audio] == [True]
    assert [a["file_name"] for a in data["attachments"]] == ["dvdup-manifest.json"]
    assert data["chapters"][0]["num_entries"] == 2


@pytest.mark.integration
def test_a_mux_without_sync_is_rejected(muxed: dict[str, Any], tmp_path: Path) -> None:
    title = muxed["title"]
    bad = tmp_path / "nosync.partial.mkv"
    subprocess.run(["mkvmerge", "-q", "-o", str(bad), str(title.video), "--no-video",
                    str(title.source)], check=True)
    with pytest.raises(DvdupError, match="start"):
        verify_start(SubprocessRunner(), bad, title.source)
