"""`dvdup import`: an existing MPEG-2 file -> a title dir (disc.json input_kind import), with
Stage 2's guarded pcm_dvd repack."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from dvdup.context import Context
from dvdup.importer import import_file
from dvdup.models import Disc, Titles


def _md5(path: Path) -> str:
    out = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
                          "-c:a", "pcm_s32le", "-f", "md5", "-"], capture_output=True, text=True,
                         check=True).stdout
    return out.strip().removeprefix("MD5=")


@pytest.mark.integration
def test_synthetic_clip_becomes_a_title_dir(tmp_path: Path) -> None:
    from tests.clips import make_clip

    clip = make_clip(tmp_path / "My Show - 01.mkv", seconds=2.0)
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out")
    disc_id, n = import_file(ctx, clip)
    disc = ctx.disc(disc_id)
    info = Disc.model_validate_json(disc.disc_json.read_text(encoding="utf-8"))
    assert info.input_kind == "import"
    titles = Titles.model_validate_json(disc.titles_json.read_text(encoding="utf-8"))
    (t,) = titles.titles
    assert (t.ix, t.kept, t.output_name) == (n, True, "My Show - 01")
    assert [x.type for x in t.tracks] == ["video", "audio"]
    assert disc.title(n).source.exists()
    chapters = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(disc.title(n).source)],
        capture_output=True, text=True, check=True).stdout)["chapters"]
    assert len(chapters) == 2


@pytest.mark.integration
@pytest.mark.parametrize(("audio", "codec", "bits"), [("pcm16", "pcm_s16le", 16),
                                                       ("pcm24", "pcm_s24le", 24)])
def test_pcm_dvd_vob_is_repacked_losslessly(tmp_path: Path, audio: str, codec: str,
                                            bits: int) -> None:
    from tests.clips import make_clip

    vob = make_clip(tmp_path / "lpcm.vob", seconds=2.0, audio=audio, container="vob")
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out")
    disc_id, n = import_file(ctx, vob, disc_id="00000000000000aa", title=3)
    assert (disc_id, n) == ("00000000000000aa", 3)
    disc = ctx.disc(disc_id)
    source = disc.title(3).source
    codecs = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                             "stream=codec_name", "-of", "csv=p=0", str(source)],
                            capture_output=True, text=True, check=True).stdout.split()
    assert codecs == [codec]
    assert _md5(source) == _md5(vob)
    t = Titles.model_validate_json(disc.titles_json.read_text(encoding="utf-8")).get(3)
    assert [(r.to, r.bits, r.md5) for r in t.audio_repack] == [(codec, bits, _md5(vob))]
