"""Stage 4 plumbing on synthetic clips (never decisions): the analysis script, pass 2's table,
--verify-only, and the fixture capture fold-in passing `capture_analysis.py check`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from dvdup.context import Context
from dvdup.errors import NeedsHumanError
from dvdup.stages.classify.fixture import anonymize_lsdvd
from dvdup.stages.classify.match import read_match_csv
from dvdup.stages.classify.stage import classify_title
from tests.helpers import DISCS

REPO = Path(__file__).resolve().parents[1]


def test_lsdvd_anonymized_like_the_capture_script() -> None:
    text = "lsdvd = {\n  'device' : '/mnt/MY_LABEL',\n  'title' : 'unknown',\n  'x' : 'MY_LABEL'\n"
    out = anonymize_lsdvd(text, "tv-z", "MY_LABEL")
    assert "MY_LABEL" not in out
    assert "'device' : 'tv-z'," in out and "'title' : 'tv-z'," in out
    sys.path.insert(0, str(REPO / "scripts"))
    import capture_analysis

    assert capture_analysis.anonymize_lsdvd(text, "tv-z", "MY_LABEL")[0] == out
    assert (DISCS / "tv-b" / "lsdvd.yaml").exists()


def _disc(tmp_path: Path, kind: str) -> tuple[Context, str]:
    from dvdup.stages.demux import demux_title
    from dvdup.stages.ingest import ingest
    from dvdup.stages.probe import probe
    from tests.dvd_structure import TitleSpec, build_video_ts

    root = build_video_ts(tmp_path / "MY_LABEL", [TitleSpec(kind=kind, seconds=3.0)])
    ctx = Context(work=tmp_path / "work", out=tmp_path / "out")
    disc_id = ingest(ctx, root)
    probe(ctx, disc_id)
    demux_title(ctx, disc_id, 1)
    return ctx, disc_id


@pytest.mark.integration
def test_classify_runs_pass2_and_writes_tables(tmp_path: Path) -> None:
    ctx, disc_id = _disc(tmp_path, "telecine")
    try:
        recipe = classify_title(ctx, disc_id, 1)
    except NeedsHumanError:
        recipe = None
    title = ctx.disc(disc_id).title(1)
    a = title.analysis
    frames = json.loads((a / "frames.json").read_text(encoding="utf-8"))
    assert frames["frames_rff"] == frames["frames_coded"] > 80
    assert isinstance(frames["first_pts_ms"], float)
    mode = json.loads((a / "pass2.json").read_text(encoding="utf-8"))["mode"]
    if mode is not None:
        rows = read_match_csv(a / "match.csv.gz")
        assert len(rows) == frames["frames_rff"]
        assert [r.frame for r in rows] == list(range(len(rows)))
    assert title.recipe.exists()
    if recipe is not None:
        assert recipe.source.first_pts_ms == frames["first_pts_ms"]


@pytest.mark.integration
def test_capture_fixture_layout_passes_the_check(tmp_path: Path) -> None:
    from dvdup.stages.classify.fixture import capture_fixture

    ctx, disc_id = _disc(tmp_path, "interlaced")
    root = tmp_path / "fixtures"
    pub = capture_fixture(ctx, disc_id, 1, "interlaced-z", root, disc_slug="tv-z",
                          label="MY_LABEL")
    assert sorted(p.name for p in pub.iterdir()) == ["label.json", "summary.json"]
    priv = root / "_private" / "titles" / "interlaced-z"
    assert sorted(p.name for p in priv.iterdir()) == ["flags.json", "idet.csv.gz",
                                                      "idet_summary.txt", "match.csv.gz"]
    lsdvd = (root / "discs" / "tv-z" / "lsdvd.yaml").read_text(encoding="utf-8")
    assert "MY_LABEL" not in lsdvd and "'device' : 'tv-z'" in lsdvd
    done = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "capture_analysis.py"),
                           "check", str(root)], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    label = json.loads((pub / "label.json").read_text(encoding="utf-8"))
    assert label["captured_with"]["match_frames"] == label["captured_with"]["coded_frames"]
    assert "title" not in label
