"""Classifier fixture capture (plan dvd-pipeline_3f9c2e71, Unit 1 step 5).

The analysis half of `scripts/capture_fixture.sh`. It writes the stage-4 inputs of one real title
in the layout the tests consume (Design -> Stage 4, Tests and fixtures; layout decided 2026-11-06:
public summaries, private per-frame tables):

  private, gitignored, never staged (tests/fixtures/_private/titles/<slug>/):
    flags.json        ffprobe prior (interlaced_frame, top_field_first, repeat_pict) over every
                      coded frame
    idet.csv.gz       pass 1, per frame: frame,pts_time,single,multiple,repeated (ffmpeg idet +
                      metadata=print)
    idet_summary.txt  idet's end-of-run summary lines (evidence only)
    match.csv.gz      pass 2 (D4 = C), per frame on the rff=True grid: frame,combed,match,
                      scenechange,drop,maxblockdiff,totaldiff
  public (tests/fixtures/titles/<slug>/):
    label.json        hand label; this script only fills `disc` and `captured_with`
    summary.json      the Stage 4 `cadence.evidence` fields derived from the private tables, plus
                      frame counts, field order, segment frame ranges and the capture versions
  public (tests/fixtures/discs/<disc>/):
    lsdvd.yaml        `lsdvd -x -Oy` with the volume label replaced

Pass 2 is the Design -> Stage 4 graph over the whole title: bs.VideoSource(rff=True) ->
std.SetFieldBased(pass 1's dominant order) -> vivtc.VFM(order, field=2) ->
vivtc.VDecimate(dryrun=True). Only `match` imports vapoursynth (run it with the image's
/opt/venv python); every other subcommand is stdlib only. Gzip output is written with mtime 0, so
a re-capture of the same title is byte-identical.

Subcommands:
  lsdvd --slug S --label L --out F  lsdvd text on stdin -> F; the top-level 'device' and 'title'
                                    and every occurrence of the volume label L replaced by S
  flags --out F                     ffprobe `-of compact=p=0` frame lines on stdin -> flags.json
  idet --log L --csv F --summary F  metadata=print lines on stdin -> idet.csv.gz; the idet summary
                                    lines of ffmpeg's stderr log L -> idet_summary.txt
  order IDET_CSV                    print pass 1's dominant field order: tff or bff (multi-frame
                                    majority, tff if tied; the survey's rule, plan step 2)
  match --source MKV --order O --out F
                                    pass 2 -> match.csv.gz (needs vapoursynth)
  label --dir PUB --private PRIV --disc S --order O --versions F
                                    create or update PUB/label.json (hand fields kept)
  summary --dir PUB --private PRIV  PRIV's tables + PUB/label.json -> PUB/summary.json (no
                                    timestamps, so the bytes are reproducible)
  check ROOT [--max-kb 500]         public title dirs are exactly {label.json, summary.json} and
                                    discs exactly {lsdvd.yaml}, each <= the cap; private title dirs
                                    are complete; every summary.json equals a fresh derivation;
                                    no file under ROOT is video or an unexpected type
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import math
import re
import sys
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

PRIVATE_TITLE_FILES = ("flags.json", "idet.csv.gz", "idet_summary.txt", "match.csv.gz")
PUBLIC_TITLE_FILES = ("label.json", "summary.json")
DISC_FILES = ("lsdvd.yaml",)
ALLOWED_SUFFIXES = (".json", ".csv.gz", ".txt", ".yaml")
VIDEO_MAGIC = (b"\x1a\x45\xdf\xa3", b"\x00\x00\x01\xba", b"\x00\x00\x01\xb3", b"YUV4MPEG2")
COMBED = ("tff", "bff")
INTERLACED_MIN = 0.50
# Near-duplicate rule (user, 2026-11-06): frame n is a near-duplicate when
# VDecimateTotalDiff[n] <= NEAR_DUP_RATIO * max(VDecimateTotalDiff[n-1], VDecimateTotalDiff[n+1]).
# r is a thresholds.py number in Unit 2 (near_dup_ratio); the fixture summaries use 0.3.
NEAR_DUP_RATIO = 0.3
DUP_WINDOW = 5
LABEL_ORDER = ("kind", "action", "era", "notes", "confirmed", "disc")
# Evidence fields the capture cannot fill without a decision or the classifier. They are kept as
# null so the key set matches Design -> Recipe exactly.
PENDING = {
    "detected_pattern": "a classifier output (Unit 2)",
    "thresholds_version": "a classifier output (Unit 2)",
}
IDET_HEADER = ("frame", "pts_time", "single", "multiple", "repeated")
MATCH_HEADER = ("frame", "combed", "match", "scenechange", "drop", "maxblockdiff", "totaldiff")
IDET_KEYS = {
    "lavfi.idet.single.current_frame": "single",
    "lavfi.idet.multiple.current_frame": "multiple",
    "lavfi.idet.repeated.current_frame": "repeated",
}
SUMMARY_RE = re.compile(r"(Repeated Fields|Single frame detection|Multi frame detection):")
FRAME_RE = re.compile(r"^frame:(\d+)\s+pts:(\S+)\s+pts_time:(\S+)")
# Residual segments (Design -> Stage 4, as M0 ran them): 1-s buckets on the rff=True 30000/1001
# grid with >= 20% _Combed, gaps <= 1 s merged, padded 0.5 s. Reported here, decided in Unit 2.
GRID_NUM, GRID_DEN = 30000, 1001
BUCKET_MIN = 0.20
GAP_S = 1
PAD_S = 0.5
LABEL_DRAFT = {"kind": None, "action": None, "era": None, "notes": "", "confirmed": False}


# ---- shared ---------------------------------------------------------------------------------


def write_json(path: Path, obj: object) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_csv_gz(path: Path, header: Sequence[str], rows: Iterable[Sequence[object]]) -> int:
    """Write a gzip CSV with mtime 0 (reproducible bytes); return the data row count."""
    count = 0
    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz,
        io.TextIOWrapper(gz, encoding="utf-8", newline="") as text,
    ):
        w = csv.writer(text, lineterminator="\n")
        w.writerow(header)
        for row in rows:
            w.writerow(row)
            count += 1
    return count


def read_csv_gz(path: Path) -> list[dict[str, str]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def pct(part: int, whole: int) -> float | None:
    return round(100.0 * part / whole, 3) if whole else None


# ---- lsdvd ----------------------------------------------------------------------------------

# lsdvd 0.21 `-Oy` prints a Python literal; the disc-level fields sit at an indent of two.
LSDVD_TOP_RE = re.compile(r"^  '(device|title)' : '([^']*)'(,?)$")


def anonymize_lsdvd(text: str, slug: str, label: str) -> tuple[str, list[str]]:
    """Replace the disc's identity in lsdvd output with the slug.

    The top-level 'device' and 'title' values become the slug (on a directory lsdvd's 'title' is
    'unknown'; on an image it is the volume label), and so does every other occurrence of the
    volume label `label` (e.g. a provider_id equal to it). Returns (new text, what was replaced).
    """
    replaced: list[str] = []
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        m = LSDVD_TOP_RE.match(body)
        if m:
            replaced.append(f"{m.group(1)}={m.group(2)!r}")
            line = f"  '{m.group(1)}' : '{slug}'{m.group(3)}{line[len(body):]}"
        out.append(line)
    if len(replaced) != 2:
        raise ValueError(f"expected top-level 'device' and 'title' in the lsdvd output: {replaced}")
    new = "".join(out)
    if label.strip() and label in new:
        replaced.append(f"{new.count(label)} x {label!r}")
        new = new.replace(label, slug)
    return new, replaced


def cmd_lsdvd(args: argparse.Namespace) -> int:
    text = sys.stdin.read()
    new, replaced = anonymize_lsdvd(text, args.slug, args.label)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(new, encoding="utf-8", newline="\n")
    print(f"lsdvd: {', '.join(replaced)} -> {args.slug!r}; {len(new)} bytes")
    return 0


# ---- prior ----------------------------------------------------------------------------------


def parse_compact(lines: Iterable[str]) -> Iterator[dict[str, str]]:
    for line in lines:
        fields = dict(p.split("=", 1) for p in line.strip().split("|") if "=" in p)
        if fields:
            yield fields


def flags_summary(frames: Iterable[dict[str, str]]) -> dict[str, object]:
    total = interlaced = tff = rff = 0
    for f in frames:
        total += 1
        interlaced += f.get("interlaced_frame") == "1"
        tff += f.get("top_field_first") == "1"
        rff += f.get("repeat_pict", "0") not in ("0", "")
    return {
        "frames": total,
        "interlaced_frames": interlaced,
        "tff_frames": tff,
        "rff_frames": rff,
        "flag_interlaced_percent": pct(interlaced, total),
        "flag_rff_percent": pct(rff, total),
        "flag_tff_percent": pct(tff, total),
    }


def cmd_flags(args: argparse.Namespace) -> int:
    summary = flags_summary(parse_compact(sys.stdin))
    if not summary["frames"]:
        print("flags: no frames on stdin", file=sys.stderr)
        return 1
    write_json(Path(args.out), summary)
    print(f"flags: {summary}")
    return 0


# ---- pass 1 ---------------------------------------------------------------------------------


def parse_idet_print(lines: Iterable[str]) -> Iterator[tuple[int, str, str, str, str]]:
    """metadata=print lines -> (frame, pts_time, single, multiple, repeated), in order."""
    cur: dict[str, str] | None = None
    index = 0

    def emit(c: dict[str, str]) -> tuple[int, str, str, str, str]:
        return (int(c["frame"]), c["pts_time"], c.get("single", ""), c.get("multiple", ""),
                c.get("repeated", ""))

    for line in lines:
        m = FRAME_RE.match(line)
        if m:
            if cur is not None:
                yield emit(cur)
            cur = {"frame": str(index), "pts_time": m.group(3)}
            index += 1
            continue
        if cur is None or "=" not in line:
            continue
        key, _, value = line.strip().partition("=")
        if key in IDET_KEYS:
            cur[IDET_KEYS[key]] = value
    if cur is not None:
        yield emit(cur)


def cmd_idet(args: argparse.Namespace) -> int:
    n = write_csv_gz(Path(args.csv), IDET_HEADER, parse_idet_print(sys.stdin))
    log = Path(args.log).read_text(encoding="utf-8", errors="replace").splitlines()
    summary = [line for line in log if SUMMARY_RE.search(line)]
    Path(args.summary).write_text("".join(s + "\n" for s in summary), encoding="utf-8",
                                  newline="\n")
    if not n or len(summary) < 3:
        print(f"idet: {n} frames, {len(summary)} summary lines: incomplete", file=sys.stderr)
        return 1
    print(f"idet: {n} frames, {len(summary)} summary lines")
    return 0


def dominant_order(rows: Iterable[dict[str, str]]) -> str:
    tff = bff = 0
    for r in rows:
        tff += r["multiple"] == "tff"
        bff += r["multiple"] == "bff"
    return "bff" if bff > tff else "tff"


def cmd_order(args: argparse.Namespace) -> int:
    print(dominant_order(read_csv_gz(Path(args.idet_csv))))
    return 0


# ---- pass 2 (vapoursynth) -------------------------------------------------------------------


def cmd_match(args: argparse.Namespace) -> int:
    import vapoursynth as vs  # type: ignore[import-not-found]  # the image's /opt/venv stack (D12); only this subcommand needs it

    core = vs.core
    tff = args.order == "tff"
    src = core.bs.VideoSource(args.source, rff=True)
    src = core.std.SetFieldBased(src, 2 if tff else 1)
    matched = core.vivtc.VFM(src, order=1 if tff else 0, field=2)
    dec = core.vivtc.VDecimate(matched, dryrun=True)

    def rows() -> Iterator[tuple[int, ...]]:
        for n, f in enumerate(dec.frames()):
            p = f.props
            yield (n, int(p["_Combed"]), int(p["VFMMatch"]), int(p["VFMSceneChange"]),
                   int(p["VDecimateDrop"]), int(p["VDecimateMaxBlockDiff"]),
                   int(p["VDecimateTotalDiff"]))

    n = write_csv_gz(Path(args.out), MATCH_HEADER, rows())
    if n != src.num_frames:
        print(f"match: wrote {n} rows for {src.num_frames} frames", file=sys.stderr)
        return 1
    print(f"match: {n} frames, fps {src.fps}, order {args.order}")
    return 0


# ---- label ----------------------------------------------------------------------------------


def cmd_label(args: argparse.Namespace) -> int:
    """Create or update the public label.json: hand fields are kept, captured_with is refreshed.

    No DVD title number is written. Whether label.json carries it is open (plan step 5,
    2026-11-06); the private fixture map has it.
    """
    pub, priv = Path(args.dir), Path(args.private)
    path = pub / "label.json"
    label: dict[str, object] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for key, value in LABEL_DRAFT.items():
        label.setdefault(key, value)
    flags = json.loads((priv / "flags.json").read_text(encoding="utf-8"))
    match_rows = sum(1 for _ in read_csv_gz(priv / "match.csv.gz"))
    idet_rows = sum(1 for _ in read_csv_gz(priv / "idet.csv.gz"))
    tff = args.order == "tff"
    label["disc"] = args.disc
    label["captured_with"] = {
        "script": "scripts/capture_fixture.sh + scripts/capture_analysis.py",
        "plan": "dvd-pipeline_3f9c2e71 Unit 1 step 5",
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "versions": Path(args.versions).read_text(encoding="utf-8").strip().splitlines(),
        "coded_frames": flags["frames"],
        "idet_frames": idet_rows,
        "match_frames": match_rows,
        "pass2_field_order": args.order,
        "pass2_field_order_rule": "pass-1 multi-frame majority, tff if tied",
        "pass2_graph": (
            f"bs.VideoSource(rff=True) -> std.SetFieldBased({2 if tff else 1}) -> "
            f"vivtc.VFM(order={1 if tff else 0}, field=2) -> vivtc.VDecimate(dryrun=True)"
        ),
    }
    ordered = {k: label.pop(k) for k in LABEL_ORDER if k in label}
    ordered.update(label)
    write_json(path, ordered)
    print(f"label: {path}")
    return 0


# ---- summary: the Stage 4 evidence from the private per-frame tables -------------------------


def residual_segments(combed: Sequence[int]) -> list[tuple[float, float]]:
    """Stage 4's rule on the rff=True grid (seconds, padded, clamped to the title)."""
    buckets: dict[int, list[int]] = {}
    for n, c in enumerate(combed):
        buckets.setdefault(n * GRID_DEN // GRID_NUM, []).append(c)
    hot = sorted(b for b, v in buckets.items() if sum(v) / len(v) >= BUCKET_MIN)
    segs: list[list[int]] = []
    for b in hot:
        if segs and b - segs[-1][1] <= GAP_S:
            segs[-1][1] = b + 1
        else:
            segs.append([b, b + 1])
    dur = len(combed) * GRID_DEN / GRID_NUM
    return [(max(0.0, a - PAD_S), min(dur, b + PAD_S)) for a, b in segs]


def grid_frame(t: float, n: int) -> int:
    """The first frame on the 30000/1001 grid whose time is >= t, clamped to [0, n]."""
    return min(n, max(0, math.ceil(round(t * GRID_NUM / GRID_DEN, 6))))


def interlaced_segments(rows: Sequence[dict[str, str]]) -> list[dict[str, float | int]]:
    """Pass 1: 1-s buckets of pts_time with >= 50% multi-frame tff/bff, adjacent buckets merged."""
    buckets: dict[int, list[tuple[int, bool]]] = {}
    for i, r in enumerate(rows):
        buckets.setdefault(math.floor(float(r["pts_time"])), []).append(
            (i, r["multiple"] in COMBED))
    hot = sorted(b for b, v in buckets.items() if sum(c for _, c in v) / len(v) >= INTERLACED_MIN)
    merged: list[list[int]] = []
    for b in hot:
        if merged and b == merged[-1][1]:
            merged[-1][1] = b + 1
        else:
            merged.append([b, b + 1])
    out: list[dict[str, float | int]] = []
    for a, b in merged:
        frames = [i for k in range(a, b) for i, _ in buckets.get(k, [])]
        out.append({"start_s": float(a), "end_s": float(b),
                    "start_frame": min(frames), "end_frame": max(frames) + 1})
    return out


def near_duplicates(totaldiff: Sequence[int], ratio: float = NEAR_DUP_RATIO) -> list[bool]:
    """Per frame: at most `ratio` x the larger neighbouring diff. First and last frames: False."""
    n = len(totaldiff)
    return [0 < i < n - 1 and totaldiff[i] <= ratio * max(totaldiff[i - 1], totaldiff[i + 1])
            for i in range(n)]


def duplicate_period_score(near_dup: Sequence[bool]) -> float | None:
    """Share of non-overlapping 5-frame windows (from frame 0, full windows only) holding
    exactly one near-duplicate; None when the title has no full window."""
    windows = [sum(near_dup[i:i + DUP_WINDOW])
               for i in range(0, len(near_dup) - DUP_WINDOW + 1, DUP_WINDOW)]
    return round(sum(w == 1 for w in windows) / len(windows), 4) if windows else None


def run_length_histogram(combed: Sequence[int]) -> dict[str, int]:
    """Run length of consecutive combed frames -> count, keys in numeric order."""
    hist: dict[int, int] = {}
    run = 0
    for c in [*combed, 0]:
        if c:
            run += 1
        elif run:
            hist[run] = hist.get(run, 0) + 1
            run = 0
    return {str(k): hist[k] for k in sorted(hist)}


def build_summary(priv: Path, label: dict[str, object]) -> dict[str, object]:
    """The public summary of one title. It holds no timestamps, so it is byte-reproducible."""
    flags = json.loads((priv / "flags.json").read_text(encoding="utf-8"))
    idet = read_csv_gz(priv / "idet.csv.gz")
    match = read_csv_gz(priv / "match.csv.gz")
    captured = label.get("captured_with")
    if not isinstance(captured, dict):
        raise TypeError("label.json has no captured_with object")
    n1, n2 = len(idet), len(match)
    tff = sum(r["multiple"] == "tff" for r in idet)
    bff = sum(r["multiple"] == "bff" for r in idet)
    repeated = sum(r["repeated"] in ("top", "bottom") for r in idet)
    order = dominant_order(idet)
    if captured.get("pass2_field_order") != order:
        raise ValueError(f"pass-2 order {captured.get('pass2_field_order')} != pass-1 rule {order}")
    combed = [int(r["combed"]) for r in match]
    near_dup = near_duplicates([int(r["totaldiff"]) for r in match])
    seg_rows = [{"start_s": round(a, 3), "end_s": round(b, 3),
                 "start_frame": grid_frame(a, n2), "end_frame": grid_frame(b, n2)}
                for a, b in residual_segments(combed)]
    evidence: dict[str, object] = {
        "flag_interlaced_percent": flags["flag_interlaced_percent"],
        "flag_rff_percent": flags["flag_rff_percent"],
        "flag_tff_percent": flags["flag_tff_percent"],
        "interlaced_percent": pct(tff + bff, n1),
        "repeated_percent": pct(repeated, n1),
        "field_order_consistency": round(max(tff, bff) / (tff + bff), 4) if tff + bff else None,
        "interlaced_segments": interlaced_segments(idet),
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
                        "pass2_order": order, "rule": "pass-1 multi-frame majority, tff if tied"},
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
            "near_dup_ratio": NEAR_DUP_RATIO,
            "duplicate_period_score": "share of non-overlapping 5-frame windows from frame 0 "
                                      "(full windows only) with exactly one near-duplicate",
        },
        "capture_versions": captured.get("versions"),
    }


def dumps(obj: object) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def cmd_summary(args: argparse.Namespace) -> int:
    pub, priv = Path(args.dir), Path(args.private)
    label = json.loads((pub / "label.json").read_text(encoding="utf-8"))
    summary = build_summary(priv, label)
    (pub / "summary.json").write_text(dumps(summary), encoding="utf-8", newline="\n")
    evidence = summary["evidence"]
    assert isinstance(evidence, dict)
    print(f"summary: {pub / 'summary.json'}: residual {evidence['residual_percent']}%, "
          f"{len(evidence['residual_segments'])} segments")
    return 0


# ---- check ----------------------------------------------------------------------------------

CSV_HEADERS = (",".join(IDET_HEADER).encode(), ",".join(MATCH_HEADER).encode())


def dir_kb(d: Path) -> float:
    return sum(p.stat().st_size for p in d.rglob("*") if p.is_file()) / 1024


def check_dir(d: Path, required: Sequence[str], max_kb: float | None) -> list[str]:
    names = sorted(p.name for p in d.iterdir())
    problems = [f"missing {f}" for f in required if f not in names]
    problems += [f"unexpected {f}" for f in names if f not in required]
    kb = dir_kb(d)
    if max_kb is not None and kb > max_kb:
        problems.append(f"{kb:.0f} KB > {max_kb:.0f} KB")
    return problems


def video_problems(root: Path) -> list[str]:
    """Files under ROOT that are not fixture types, or whose bytes start like a video stream."""
    problems = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if not p.name.endswith(ALLOWED_SUFFIXES):
            problems.append(f"not a fixture file type: {p}")
            continue
        if p.suffix == ".gz":
            with gzip.open(p) as fh:
                head = fh.read(64)
        else:
            head = p.read_bytes()[:64]
        if any(head.startswith(m) for m in VIDEO_MAGIC):
            problems.append(f"video content: {p}")
        elif p.suffix == ".gz" and head.split(b"\n", 1)[0] not in CSV_HEADERS:
            problems.append(f"unexpected gz content: {p}")
    return problems


def cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.root)
    bad = 0
    targets = [("discs", root / "discs", DISC_FILES, args.max_kb),
               ("titles", root / "titles", PUBLIC_TITLE_FILES, args.max_kb),
               ("_private/titles", root / "_private" / "titles", PRIVATE_TITLE_FILES, None)]
    for name, base, required, cap in targets:
        for d in sorted(p for p in base.glob("*") if p.is_dir()):
            problems = check_dir(d, required, cap)
            bad += bool(problems)
            print(f"{name}/{d.name}: {dir_kb(d):.0f} KB {'OK' if not problems else problems}")
    public = {d.name for d in (root / "titles").glob("*") if d.is_dir()}
    private = {d.name for d in (root / "_private" / "titles").glob("*") if d.is_dir()}
    for slug in sorted(public ^ private):
        bad += 1
        print(f"titles/{slug}: present on only one of the public and private sides")
    for slug in sorted(public & private):
        pub, priv = root / "titles" / slug, root / "_private" / "titles" / slug
        if not all((pub / f).exists() for f in PUBLIC_TITLE_FILES) or not all(
                (priv / f).exists() for f in PRIVATE_TITLE_FILES):
            continue  # already reported as missing above
        label = json.loads((pub / "label.json").read_text(encoding="utf-8"))
        fresh = dumps(build_summary(priv, label))
        if (pub / "summary.json").read_text(encoding="utf-8") != fresh:
            bad += 1
            print(f"titles/{slug}: summary.json does not match the private tables")
    video = video_problems(root)
    bad += len(video)
    print("\n".join(video) if video else "no video content; every file is a fixture type")
    return 1 if bad else 0


# ---- main -----------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("lsdvd")
    s.add_argument("--slug", required=True)
    s.add_argument("--label", required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_lsdvd)
    s = sub.add_parser("flags")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_flags)
    s = sub.add_parser("idet")
    s.add_argument("--log", required=True)
    s.add_argument("--csv", required=True)
    s.add_argument("--summary", required=True)
    s.set_defaults(fn=cmd_idet)
    s = sub.add_parser("order")
    s.add_argument("idet_csv")
    s.set_defaults(fn=cmd_order)
    s = sub.add_parser("match")
    s.add_argument("--source", required=True)
    s.add_argument("--order", required=True, choices=("tff", "bff"))
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_match)
    s = sub.add_parser("label")
    s.add_argument("--dir", required=True)
    s.add_argument("--private", required=True)
    s.add_argument("--disc", required=True)
    s.add_argument("--order", required=True, choices=("tff", "bff"))
    s.add_argument("--versions", required=True)
    s.set_defaults(fn=cmd_label)
    s = sub.add_parser("summary")
    s.add_argument("--dir", required=True)
    s.add_argument("--private", required=True)
    s.set_defaults(fn=cmd_summary)
    s = sub.add_parser("check")
    s.add_argument("root")
    s.add_argument("--max-kb", type=float, default=500.0)
    s.set_defaults(fn=cmd_check)
    args = ap.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
