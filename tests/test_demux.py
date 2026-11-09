"""Stage 2: demux argv, the duration guard and -trim 0 retry, the LPCM repack and its md5 guard,
and the track list from the demuxed file."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.models import TitleInfo, Titles, dump_model
from dvdup.stages.demux import demux_title, repack_plan
from tests.fakes import FakeRunner, ok

DISC = "0123456789abcdef"
MKVMERGE_J = {"tracks": [
    {"id": 0, "type": "video", "codec": "MPEG-1/2",
     "properties": {"codec_id": "V_MPEG2", "language": "und"}},
    {"id": 1, "type": "audio", "codec": "AC-3",
     "properties": {"codec_id": "A_AC3", "language": "eng", "default_track": False}},
    {"id": 2, "type": "subtitles", "codec": "VobSub",
     "properties": {"codec_id": "S_VOBSUB", "language": "eng", "track_name": "Subs"}},
    {"id": 3, "type": "subtitles", "codec": "VobSub",
     "properties": {"codec_id": "S_VOBSUB", "language": "eng"}},
]}


def _ctx(tmp_path: Path, runner: FakeRunner, duration_s: float = 100.1) -> Context:
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out", runner=runner)
    disc = ctx.disc(DISC)
    (disc.video_ts).mkdir(parents=True)
    (disc.video_ts / "VIDEO_TS.IFO").write_bytes(b"ifo")
    title = TitleInfo(ix=1, length=100.0, duration_s=duration_s, fps=29.97, kept=True)
    disc.titles_json.write_text(dump_model(Titles(disc_id=DISC, titles=[title])),
                                encoding="utf-8")
    return ctx


class Disc:
    """A scripted disc: input streams, output durations per attempt, md5s."""

    def __init__(self, audio: list[dict[str, Any]], durations: list[float],
                 out_md5: str = "aa") -> None:
        self.audio = audio
        self.durations = durations
        self.attempt = 0
        self.out_md5 = out_md5

    def __call__(self, tool: str, args: list[str], stdout: Path | None) -> Any:
        if tool == "ffprobe" and "dvdvideo" in args:
            streams = [{"index": 0, "codec_type": "video", "codec_name": "mpeg2video"}]
            streams += [{"index": i + 1, "codec_type": "audio", **a}
                        for i, a in enumerate(self.audio)]
            return ok(args, json.dumps({"streams": streams}))
        if tool == "ffmpeg" and "dvdvideo" in args:
            out = Path(next(a for a in args if a.endswith(".mkv")))
            out.write_bytes(b"mkv")
            for i, a in enumerate(args):
                if a == "md5":
                    Path(args[i + 1]).parent.mkdir(parents=True, exist_ok=True)
                    Path(args[i + 1]).write_text("MD5=aa\n", encoding="utf-8")
            self.attempt += 1
            return ok(args)
        if tool == "ffprobe" and "format=duration" in args:
            d = self.durations[min(self.attempt, len(self.durations)) - 1]
            return ok(args, json.dumps({"format": {"duration": str(d)}}))
        if tool == "ffmpeg" and args[-3:] == ["-f", "md5", "-"]:
            return ok(args, f"MD5={self.out_md5}\n")
        if tool == "mkvmerge" and args[0] == "-J":
            return ok(args, json.dumps(MKVMERGE_J))
        return None


AC3 = {"codec_name": "ac3"}
PCM16 = {"codec_name": "pcm_dvd", "bits_per_raw_sample": "16"}
PCM24 = {"codec_name": "pcm_dvd", "bits_per_raw_sample": "24"}


def _demux_argv(runner: FakeRunner) -> list[list[str]]:
    return [a for a in runner.calls_of("ffmpeg") if "dvdvideo" in a]


def test_argv_stream_copies_everything(tmp_path: Path) -> None:
    runner = FakeRunner(Disc([AC3], [100.1]))
    ctx = _ctx(tmp_path, runner)
    demux_title(ctx, DISC, 1)
    (argv,) = _demux_argv(runner)
    disc = ctx.disc(DISC)
    assert argv[:10] == ["-nostdin", "-hide_banner", "-y", "-f", "dvdvideo", "-title", "1",
                         "-preindex", "1", "-i"]
    assert argv[10] == str(disc.path)
    assert argv[11:17] == ["-map", "0", "-c", "copy", "-map_chapters", "0"]
    assert "-trim" not in argv
    # an AC-3 title gets no -c:a other than copy
    assert not [a for a in argv if a.startswith("-c:a")]


def test_ntsc_scaled_duration_passes_without_retry(tmp_path: Path) -> None:
    # the stream is 0.1% longer than raw lsdvd (100.0 s): equal to duration_s, no retry
    runner = FakeRunner(Disc([AC3], [100.1]))
    demux_title(_ctx(tmp_path, runner, duration_s=100.1), DISC, 1)
    assert len(_demux_argv(runner)) == 1


def test_mismatch_retries_with_trim_0(tmp_path: Path) -> None:
    runner = FakeRunner(Disc([AC3], [98.0, 100.2]))
    ctx = _ctx(tmp_path, runner)
    info = demux_title(ctx, DISC, 1)
    first, second = _demux_argv(runner)
    assert "-trim" not in first
    assert second[second.index("-trim"):second.index("-trim") + 2] == ["-trim", "0"]
    assert info.demux_trim_mismatch is False
    assert info.demux_duration_s == pytest.approx(100.2)
    assert ctx.disc(DISC).title(1).source.exists()


def test_mismatch_after_retry_keeps_longer_and_records(tmp_path: Path) -> None:
    runner = FakeRunner(Disc([AC3], [98.0, 97.0]))
    ctx = _ctx(tmp_path, runner)
    info = demux_title(ctx, DISC, 1)
    assert info.demux_trim_mismatch is True
    assert info.demux_duration_s == pytest.approx(98.0)
    saved = Titles.model_validate_json(ctx.disc(DISC).titles_json.read_text(encoding="utf-8"))
    assert saved.get(1).demux_trim_mismatch is True


def test_track_list_comes_from_the_demuxed_file(tmp_path: Path) -> None:
    runner = FakeRunner(Disc([AC3], [100.1]))
    info = demux_title(_ctx(tmp_path, runner), DISC, 1)
    assert [(t.id, t.type, t.codec) for t in info.tracks] == [
        (0, "video", "MPEG-1/2"), (1, "audio", "AC-3"), (2, "subtitles", "VobSub"),
        (3, "subtitles", "VobSub")]
    assert info.tracks[1].lang == "eng"
    assert info.tracks[2].name == "Subs"


def test_repack_plan_by_bit_depth() -> None:
    assert repack_plan([AC3, PCM16]) == [(1, "pcm_s16le", 16)]
    assert repack_plan([PCM24]) == [(0, "pcm_s24le", 24)]
    assert repack_plan([{"codec_name": "pcm_dvd", "bits_per_raw_sample": "20"}]) == [
        (0, "pcm_s24le", 20)]
    with pytest.raises(DvdupError, match="18-bit"):
        repack_plan([{"codec_name": "pcm_dvd", "bits_per_raw_sample": "18"}])


def test_pcm_argv_has_one_repack_and_the_md5_second_output(tmp_path: Path) -> None:
    runner = FakeRunner(Disc([AC3, PCM16], [100.1]))
    ctx = _ctx(tmp_path, runner)
    info = demux_title(ctx, DISC, 1)
    (argv,) = _demux_argv(runner)
    out = argv.index(str(ctx.disc(DISC).title(1).path / "source.partial.mkv"))
    main, second = argv[:out], argv[out + 1:]
    assert [main[i:i + 2] for i, a in enumerate(main) if a.startswith("-c:a")] == [
        ["-c:a:1", "pcm_s16le"]]
    md5_file = str(ctx.disc(DISC).title(1).logs / "lpcm-1.in.md5")
    assert second == ["-map", "0:a:1", "-c:a", "pcm_s32le", "-f", "md5", md5_file]
    assert [(r.stream, r.to, r.bits, r.md5) for r in info.audio_repack] == [
        (1, "pcm_s16le", 16, "aa")]


def test_pcm24_gets_s24le(tmp_path: Path) -> None:
    runner = FakeRunner(Disc([PCM24], [100.1]))
    demux_title(_ctx(tmp_path, runner), DISC, 1)
    (argv,) = _demux_argv(runner)
    assert argv[argv.index("-c:a:0") + 1] == "pcm_s24le"


def test_md5_mismatch_fails_and_removes_source(tmp_path: Path) -> None:
    runner = FakeRunner(Disc([PCM16], [100.1], out_md5="bb"))
    ctx = _ctx(tmp_path, runner)
    with pytest.raises(DvdupError, match="md5"):
        demux_title(ctx, DISC, 1)
    assert not ctx.disc(DISC).title(1).source.exists()


# ---- integration: dvdauthor VIDEO_TS, real ffmpeg -f dvdvideo ---------------------------------


def _decoded_md5(path: Path, spec: str, fmt: list[str]) -> str:
    out = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *fmt, "-i", str(path), "-map",
                          spec, "-c:a", "pcm_s32le", "-f", "md5", "-"], check=True,
                         capture_output=True, text=True).stdout
    return out.strip().removeprefix("MD5=")


@pytest.mark.integration
@pytest.mark.parametrize(("audio", "codec", "bits"), [("pcm16", "pcm_s16le", 16),
                                                       ("pcm24", "pcm_s24le", 24)])
def test_stage2_repacks_pcm_dvd_losslessly(tmp_path: Path, audio: str, codec: str,
                                           bits: int) -> None:
    from dvdup.stages.ingest import ingest
    from dvdup.stages.probe import probe
    from tests.dvd_structure import TitleSpec, build_video_ts

    root = build_video_ts(tmp_path / "disc", [TitleSpec(audio=audio)])
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out")
    disc_id = ingest(ctx, root)
    probe(ctx, disc_id)
    info = demux_title(ctx, disc_id, 1)
    source = ctx.disc(disc_id).title(1).source
    streams = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(source)],
        check=True, capture_output=True, text=True).stdout)["streams"]
    audio_streams = [s for s in streams if s["codec_type"] == "audio"]
    assert [s["codec_name"] for s in audio_streams] == [codec]
    expected = _decoded_md5(ctx.disc(disc_id).path, "0:a:0",
                            ["-f", "dvdvideo", "-title", "1"])
    assert _decoded_md5(source, "0:a:0", []) == expected
    assert [(r.to, r.bits, r.md5) for r in info.audio_repack] == [(codec, bits, expected)]


def test_mkvmerge_json_without_a_track_id_is_a_clear_error() -> None:
    from dvdup.stages.demux import track_list
    from tests.fakes import FakeRunner, ok

    runner = FakeRunner(lambda tool, args, stdout: ok(args, '{"tracks": [{"type": "audio"}]}'))
    with pytest.raises(Exception) as info:
        track_list(runner, Path("source.mkv"))
    assert isinstance(info.value, DvdupError), repr(info.value)
    assert "mkvmerge -J" in str(info.value) and "'id'" in str(info.value)


def test_a_failed_ffmpeg_leaves_no_partial_source(tmp_path: Path) -> None:
    from dvdup.tools import CompletedRun

    def failing(tool: str, args: list[str], stdout: Path | None) -> Any:
        if tool == "ffmpeg" and "dvdvideo" in args:
            Path(next(a for a in args if a.endswith(".mkv"))).write_bytes(b"half a title")
            return CompletedRun(list(args), 1, b"", b"read error\n", 0.0)
        return None

    ctx = _ctx(tmp_path, FakeRunner(failing, Disc([AC3], [100.1])))
    with pytest.raises(DvdupError, match="ffmpeg"):
        demux_title(ctx, DISC, 1)
    title = ctx.disc(DISC).title(1)
    assert sorted(p.name for p in title.path.glob("*.mkv")) == []
