"""`dvdup classify --capture-fixture SLUG`: the classifier inputs of one title in the test-fixture
layout (scripts/capture_fixture.sh folded in; `scripts/capture_analysis.py check` still passes):

  <root>/_private/titles/<slug>/{flags.json, idet.csv.gz, idet_summary.txt, match.csv.gz}
  <root>/titles/<slug>/{label.json, summary.json}
  <root>/discs/<disc>/lsdvd.yaml      (lsdvd -x -Oy, the volume label replaced by <disc>)

Pass 2 always runs the field-matched graph over the whole title. The private tables are
gitignored and never staged; the public files carry no video and no DVD title number.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dvdup.context import Context
from dvdup.errors import DvdupError, NeedsHumanError
from dvdup.models import Disc
from dvdup.stages.classify.idet import interlaced_segments, read_idet_csv
from dvdup.stages.classify.match import (
    GRID_DEN,
    GRID_NUM,
    duplicate_period_score,
    grid_frame,
    near_duplicates,
    read_match_csv,
    residual_segments,
    run_length_histogram,
)
from dvdup.stages.classify.stage import classify_title
from dvdup.stages.classify.tables import pct
from dvdup.tools import CallLog

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
PRIVATE_FILES = ("flags.json", "idet.csv.gz", "idet_summary.txt", "match.csv.gz")
LABEL_ORDER = ("kind", "action", "era", "notes", "confirmed", "disc")
LABEL_DRAFT: dict[str, Any] = {"kind": None, "action": None, "era": None, "notes": "",
                               "confirmed": False}
# The fixture summaries' near-duplicate rule (step 5); equal to thresholds.near_dup_ratio.
FIXTURE_NEAR_DUP_RATIO = 0.3
PENDING = {
    "detected_pattern": "a classifier output (Unit 2)",
    "thresholds_version": "a classifier output (Unit 2)",
}
LSDVD_TOP_RE = re.compile(r"^  '(device|title)' : '([^']*)'(,?)$")
ORDER_RULE = "pass-1 multi-frame majority, tff if tied"
VS_VERSIONS = ("import vapoursynth as vs; c = vs.core; print(f'VapourSynth core {c.core_version}');"
               " [print(p.namespace, p.identifier, p.version) for p in c.plugins() "
               "if p.namespace in ('bs', 'vivtc')]")


def dumps(obj: object) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def anonymize_lsdvd(text: str, slug: str, label: str) -> str:
    """The top-level 'device' and 'title' values and every occurrence of the volume label
    become the slug."""
    out: list[str] = []
    replaced = 0
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        m = LSDVD_TOP_RE.match(body)
        if m:
            replaced += 1
            line = f"  '{m.group(1)}' : '{slug}'{m.group(3)}{line[len(body):]}"
        out.append(line)
    if replaced != 2:
        raise DvdupError("expected top-level 'device' and 'title' in the lsdvd output")
    new = "".join(out)
    return new.replace(label, slug) if label.strip() else new


def build_summary(priv: Path, label: dict[str, Any]) -> dict[str, Any]:
    """The public summary of one title; no timestamps, so byte-reproducible. Same derivation as
    `scripts/capture_analysis.py summary`."""
    flags = json.loads((priv / "flags.json").read_text(encoding="utf-8"))
    idet = read_idet_csv(priv / "idet.csv.gz")
    match = read_match_csv(priv / "match.csv.gz")
    captured = label.get("captured_with")
    if not isinstance(captured, dict):
        raise DvdupError("label.json has no captured_with object")
    n1, n2 = len(idet), len(match)
    tff = sum(r.multiple == "tff" for r in idet)
    bff = sum(r.multiple == "bff" for r in idet)
    repeated = sum(r.repeated in ("top", "bottom") for r in idet)
    order = "bff" if bff > tff else "tff"
    if captured.get("pass2_field_order") != order:
        raise DvdupError(f"pass-2 order {captured.get('pass2_field_order')} != pass-1 rule {order}")
    combed = [r.combed or 0 for r in match]
    near_dup = near_duplicates([r.totaldiff for r in match], FIXTURE_NEAR_DUP_RATIO)
    seg_rows = [{"start_s": s.start_s, "end_s": s.end_s, "start_frame": grid_frame(s.start_s, n2),
                 "end_frame": grid_frame(s.end_s, n2)} for s in residual_segments(combed)]
    evidence: dict[str, Any] = {
        "flag_interlaced_percent": flags["flag_interlaced_percent"],
        "flag_rff_percent": flags["flag_rff_percent"],
        "flag_tff_percent": flags["flag_tff_percent"],
        "interlaced_percent": pct(tff + bff, n1),
        "repeated_percent": pct(repeated, n1),
        "field_order_consistency": round(max(tff, bff) / (tff + bff), 4) if tff + bff else None,
        "interlaced_segments": [s.model_dump() for s in interlaced_segments(idet)],
        "residual_percent": pct(sum(combed), n2),
        "residual_segments": seg_rows,
        "combed_run_length_histogram": run_length_histogram(combed),
        "duplicate_period_score": duplicate_period_score(near_dup),
        "near_duplicate_percent": pct(sum(near_dup), n2),
        "detected_pattern": None,
        "thresholds_version": None,
    }
    return {
        "schema": 1,
        "frames": {"coded": flags["frames"], "pass1": n1, "pass2": n2,
                   "pass2_grid": f"{GRID_NUM}/{GRID_DEN}"},
        "field_order": {"dominant": order, "pass1_multi_tff": tff, "pass1_multi_bff": bff,
                        "pass2_order": order, "rule": ORDER_RULE},
        "evidence": evidence,
        "pending": PENDING,
        "rules": {
            "interlaced_segments": "pass 1: 1-s buckets of pts_time with >= 50% multi-frame "
                                   "tff/bff, adjacent buckets merged; frames half-open",
            "residual_segments": "pass 2: 1-s buckets on the 30000/1001 grid with >= 20% "
                                 "_Combed, gaps <= 1 s merged, padded 0.5 s; frames half-open",
            "combed_run_length_histogram": "run length of consecutive _Combed frames -> count",
            "near_duplicate_percent": "pass 2: frame n is a near-duplicate when "
                                      "VDecimateTotalDiff[n] <= r x max(VDecimateTotalDiff[n-1], "
                                      "VDecimateTotalDiff[n+1]); first and last frames never; "
                                      "share of all pass-2 frames",
            "near_dup_ratio": FIXTURE_NEAR_DUP_RATIO,
            "duplicate_period_score": "share of non-overlapping 5-frame windows from frame 0 "
                                      "(full windows only) with exactly one near-duplicate",
        },
        "capture_versions": captured.get("versions"),
    }


def _versions(ctx: Context, log: CallLog) -> list[str]:
    lines = [ctx.runner.run("ffmpeg", ["-hide_banner", "-version"], log=log).text.splitlines()[0]]
    lsdvd = ctx.runner.run("lsdvd", ["-V"], log=log, check=False)
    lines.append((lsdvd.text + lsdvd.stderr_text).splitlines()[0])
    lines += ctx.runner.run("vs-python", ["-I", "-c", VS_VERSIONS], log=log).text.splitlines()
    return lines


def capture_fixture(ctx: Context, disc_id: str, n: int, slug: str, root: Path, *,
                    disc_slug: str | None = None, label: str | None = None) -> Path:
    """Measure title n with the field-matched pass 2 and write the fixture layout under root.
    Returns the public title directory."""
    disc_slug = disc_slug or slug
    if not (SLUG_RE.match(slug) and SLUG_RE.match(disc_slug)):
        raise DvdupError("fixture slugs are [a-z0-9][a-z0-9_-]*")
    disc = ctx.disc(disc_id)
    if not disc.video_ts.is_dir():
        raise DvdupError("a fixture capture needs the disc's VIDEO_TS (for lsdvd.yaml)")
    try:
        classify_title(ctx, disc_id, n, force_vfm=True)
    except NeedsHumanError:
        pass  # a mixed or ambiguous title is still a fixture
    title = disc.title(n)
    log = ctx.stage_log(disc, "capture", title)
    priv = root / "_private" / "titles" / slug
    pub = root / "titles" / slug
    for d in (priv, pub, root / "discs" / disc_slug):
        d.mkdir(parents=True, exist_ok=True)
    for name in PRIVATE_FILES:
        shutil.copyfile(title.analysis / name, priv / name)

    info = Disc.model_validate_json(disc.disc_json.read_text(encoding="utf-8")) \
        if disc.disc_json.exists() else None
    vol = label or (info.label if info and info.label else "")
    lsdvd = ctx.runner.run("lsdvd", ["-x", "-Oy", str(disc.path)], log=log)
    (root / "discs" / disc_slug / "lsdvd.yaml").write_text(
        anonymize_lsdvd(lsdvd.text, disc_slug, vol), encoding="utf-8", newline="\n")

    path = pub / "label.json"
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for key, value in LABEL_DRAFT.items():
        data.setdefault(key, value)
    flags = json.loads((priv / "flags.json").read_text(encoding="utf-8"))
    idet_rows = len(read_idet_csv(priv / "idet.csv.gz"))
    match_rows = len(read_match_csv(priv / "match.csv.gz"))
    order = json.loads((title.analysis / "pass2.json").read_text(encoding="utf-8"))["order"]
    tff = order == "tff"
    data["disc"] = disc_slug
    data["captured_with"] = {
        "script": "dvdup classify --capture-fixture",
        "plan": "dvd-pipeline_3f9c2e71 Unit 2",
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "versions": _versions(ctx, log),
        "coded_frames": flags["frames"],
        "idet_frames": idet_rows,
        "match_frames": match_rows,
        "pass2_field_order": order,
        "pass2_field_order_rule": ORDER_RULE,
        "pass2_graph": (
            f"bs.VideoSource(rff=True) -> std.SetFieldBased({2 if tff else 1}) -> "
            f"vivtc.VFM(order={1 if tff else 0}, field=2) -> vivtc.VDecimate(dryrun=True)"),
    }
    ordered = {k: data.pop(k) for k in LABEL_ORDER if k in data}
    ordered.update(data)
    path.write_text(dumps(ordered), encoding="utf-8", newline="\n")
    (pub / "summary.json").write_text(dumps(build_summary(priv, ordered)), encoding="utf-8",
                                      newline="\n")
    return pub
