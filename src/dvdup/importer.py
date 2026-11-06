"""`dvdup import FILE`: an existing MPEG-2 file (MKV, VOB, MPG) -> a title directory with a
synthetic disc.json (`input_kind: import`). Same remux as Stage 2: `-c copy`, plus the
md5-guarded pcm_dvd repack (D18 = A). Classify onward then runs unchanged."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from dvdup import __version__
from dvdup.context import Context
from dvdup.errors import DvdupError
from dvdup.models import Disc, TitleInfo, Titles, dump_model
from dvdup.names import safe_name
from dvdup.stages.demux import remux, track_list
from dvdup.stamps import fingerprint


def import_file(ctx: Context, path: Path, *, disc_id: str | None = None,
                title: int = 1) -> tuple[str, int]:
    if not path.is_file():
        raise DvdupError(f"{path} is not a file")
    disc_id = disc_id or hashlib.sha256(fingerprint(path).encode()).hexdigest()[:16]
    disc = ctx.disc(disc_id)
    disc.path.mkdir(parents=True, exist_ok=True)
    tdir = disc.title(title)
    log = ctx.stage_log(disc, "import", tdir)
    # A VOB/MPG also carries DVD navigation (data) packets, which Matroska cannot hold.
    kept, _, records = remux(ctx, ["-i", str(path)], tdir, log, expected_s=None,
                             retry_args=None, maps=["-map", "0:v", "-map", "0:a?", "-map", "0:s?"])
    probe = json.loads(ctx.runner.run("ffprobe", [
        "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
        "-of", "json", str(tdir.source)], log=log).text)
    num, den = (int(x) for x in probe["streams"][0]["r_frame_rate"].split("/"))
    info = TitleInfo(ix=title, length=kept.duration_s, duration_s=kept.duration_s,
                     fps=round(num / den, 3), kept=True, output_name=safe_name(path.stem),
                     demux_duration_s=kept.duration_s, audio_repack=records,
                     tracks=track_list(ctx.runner, tdir.source, log))
    titles = (Titles.model_validate_json(disc.titles_json.read_text(encoding="utf-8"))
              if disc.titles_json.exists() else Titles(disc_id=disc_id, titles=[]))
    titles.titles = sorted([t for t in titles.titles if t.ix != title] + [info],
                           key=lambda t: t.ix)
    disc.titles_json.write_text(dump_model(titles), encoding="utf-8")
    if not disc.disc_json.exists():
        meta = Disc(disc_id=disc_id, input_kind="import", label=path.stem,
                    date=datetime.now(UTC).isoformat(timespec="seconds"),
                    dvdup_version=__version__, source_path=str(path))
        disc.disc_json.write_text(dump_model(meta), encoding="utf-8")
    return disc_id, title
