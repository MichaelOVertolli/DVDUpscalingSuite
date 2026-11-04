"""Disc survey analysis (plan dvd-pipeline_3f9c2e71, Unit 1 step 2, P7). Stdlib only.

A survey heuristic, not the stage-4 classifier: it measures every title of a decrypted disc so
fixtures can be picked on evidence, and keeps the per-frame CSVs so later thresholds can be
recomputed without decoding again. `scripts/survey_iso.sh` runs the tools inside the runtime image
and calls the subcommands below; `report` and `window` also run on the host:

    uv run --no-project --python 3.12 python -I scripts/survey_analyze.py report E:/ISOs/_survey

Subcommands:
  keydir RIP_JSON                       print the archive's image_cache_dirname
  decrypt --log L --video-ts D --exit N --out J
                                        CSS log counts + the stage-0 scrambled-sector check;
                                        exit 1 (FAILED) on any "Error cracking", scrambled sector
                                        or non-zero dvdbackup exit
  title-count IFO                       title count from VIDEO_TS.IFO (riplib.parse_title_count)
  inventory --probe-dir P --count N --out J [--titles LIST]
                                        ffprobe results -> skipped / short / same-as / measure;
                                        prints the titles to measure
  title --tmp T --title N --out-dir D   per-frame logs -> tNN.csv.gz, tNN.match.csv.gz, tNN.json
  disc --dir D --stem S --rip-json R --wall-s W ...  assemble D/survey.json
  report ROOT [--out F]                 markdown for every ROOT/*/survey.json (UTF-8)
  window --dir D --title N --start S --dur S [--every S] [--count K]
                                        raw comb%/rep% and post-match resid% over time windows

Per-title numbers (plan step 2.4):
  comb%   idet single-frame TFF+BFF over all frames (branch a)
  rep%    idet repeated-field top+bottom over all frames (branch a)
  resid%  combed (idet TFF/BFF) after fieldmatch+decimate (branch b) over its frames
  resid_s total seconds of 1-s buckets of branch b (frame index / 23.976) with >= 20% combed,
          flagged buckets joined across gaps <= 1 s; each joined segment counts start to end
  dup_score  over non-overlapping 5-frame windows of branch c (tblend difference YAVG) whose
          median is >= 1.0, the share with exactly one value <= 0.6 x the median
Branch b is computed for both field orders; the one used is (a)'s majority, TFF if tied.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import statistics
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "windows"))
import riplib  # our own module, in scripts/windows/

SECTOR = 2048
MIN_MEASURE_S = 30.0
FILM_FPS = 24000 / 1001
RESID_BUCKET_MIN = 0.20
RESID_GAP_S = 1
RESID_SEGMENTS_SHOWN = 8
DUP_WINDOW = 5
DUP_MEDIAN_MIN = 1.0
DUP_RATIO = 0.6

# survey_class thresholds (plan step 2.5); a survey heuristic, labelled as such.
CLASS_COMB_MAX = 1.0
CLASS_SOFT_RFF_MIN = 30.0
CLASS_DUP_MIN = 0.8
CLASS_HARD_RESID_MAX = 3.0
CLASS_INTERLACED_RESID_MIN = 80.0

COMBED = ("tff", "bff")
# libdvdread/libdvdnav chatter that ffprobe prints for every directory input.
NOISE = ("Couldn't find device name", "Can't read name block")


def write_json(path: Path, obj: object) -> None:
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def clean_err(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not any(n in ln for n in NOISE)]
    return " / ".join(lines)[:300]


# --- decrypt -----------------------------------------------------------------------------------


def css_log_counts(text: str) -> dict[str, int]:
    return {
        "key_found_in_cache": text.count("key found in cache"),
        "cracking_title_key": text.count("cracking title key"),
        "error_cracking": text.count("Error cracking"),
    }


def is_scrambled(sector: bytes) -> bool:
    """The stage-0 rule: a pack header, a video/private-1/MPEG-audio PES, scrambling bits set."""
    if sector[:4] != b"\x00\x00\x01\xba":
        return False
    sid = sector[0x11]
    if not (sid in (0xE0, 0xBD) or 0xC0 <= sid <= 0xC7):
        return False
    return bool(sector[0x14] & 0x30)


def scan_vob(path: Path) -> tuple[int, int]:
    sectors = scrambled = 0
    chunk_size = 512 * SECTOR
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            for off in range(0, len(chunk) - SECTOR + 1, SECTOR):
                sectors += 1
                if chunk[off + 3] == 0xBA and is_scrambled(chunk[off : off + 0x15]):
                    scrambled += 1
    return sectors, scrambled


def cmd_decrypt(args: argparse.Namespace) -> int:
    log = Path(args.log).read_text(encoding="utf-8", errors="replace")
    counts = css_log_counts(log)
    vobs = sorted(Path(args.video_ts).glob("*.VOB"))
    per_vob = {}
    for vob in vobs:
        sectors, scrambled = scan_vob(vob)
        per_vob[vob.name] = {"sectors": sectors, "scrambled": scrambled}
    total_sectors = sum(v["sectors"] for v in per_vob.values())
    total_scrambled = sum(v["scrambled"] for v in per_vob.values())
    reasons = []
    if args.exit != 0:
        reasons.append(f"dvdbackup exit {args.exit}")
    if counts["error_cracking"]:
        reasons.append(f"{counts['error_cracking']} x Error cracking")
    if total_scrambled:
        reasons.append(f"{total_scrambled} scrambled sectors")
    if not vobs:
        reasons.append("no VOBs")
    result = {
        "status": "FAILED" if reasons else "ok",
        "reasons": reasons,
        "dvdbackup_exit": args.exit,
        **counts,
        "vobs": len(vobs),
        "sectors": total_sectors,
        "scrambled": total_scrambled,
        "per_vob": per_vob,
    }
    write_json(Path(args.out), result)
    print(decrypt_line(result))
    return 1 if reasons else 0


def decrypt_line(d: dict) -> str:
    line = (
        f"keys: {d['key_found_in_cache']} found in cache, {d['cracking_title_key']} cracked, "
        f"{d['error_cracking']} Error cracking; dvdbackup exit {d['dvdbackup_exit']}; "
        f"{d['vobs']} VOBs, {d['sectors']:,} sectors, scrambled = {d['scrambled']}"
    )
    if d["status"] != "ok":
        line = "FAILED (" + "; ".join(d["reasons"]) + "). " + line
    return line


# --- inventory ---------------------------------------------------------------------------------


def parse_list(text: str | None) -> set[int] | None:
    if not text:
        return None
    return {int(x) for x in text.split(",") if x.strip()}


def build_inventory(probe_dir: Path, count: int, only: set[int] | None) -> list[dict]:
    titles: list[dict] = []
    for n in range(1, count + 1):
        row: dict = {"t": n}
        raw = probe_dir / f"t{n:02d}.json"
        err = probe_dir / f"t{n:02d}.err"
        data = {}
        if raw.exists() and raw.stat().st_size:
            try:
                data = json.loads(raw.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                data = {}
        streams = data.get("streams") or []
        duration = (data.get("format") or {}).get("duration")
        if not streams or duration is None:
            msg = clean_err(err.read_text(encoding="utf-8", errors="replace")) if err.exists() else ""
            row.update(status="skipped", error=msg or "no video stream")
            titles.append(row)
            continue
        v = streams[0]
        row.update(
            duration=round(float(duration), 3),
            size=f"{v.get('width')}x{v.get('height')}",
            field_order=v.get("field_order", "unknown"),
            dar=v.get("display_aspect_ratio", "?"),
        )
        same = next(
            (
                o["t"]
                for o in titles
                if "duration" in o and round(o["duration"], 1) == round(row["duration"], 1)
            ),
            None,
        )
        if same is not None:
            row.update(status="same", same_as=same)
        elif row["duration"] < MIN_MEASURE_S:
            row.update(status="short")
        elif only is not None and n not in only:
            row.update(status="filtered")
        else:
            row.update(status="measure")
        titles.append(row)
    return titles


def cmd_inventory(args: argparse.Namespace) -> int:
    titles = build_inventory(Path(args.probe_dir), args.count, parse_list(args.titles))
    write_json(Path(args.out), titles)
    print(" ".join(str(t["t"]) for t in titles if t["status"] == "measure"))
    return 0


def cmd_title_count(args: argparse.Namespace) -> int:
    print(riplib.parse_title_count(Path(args.ifo).read_bytes()))
    return 0


def cmd_keydir(args: argparse.Namespace) -> int:
    print(read_json(Path(args.rip_json))["image_cache_dirname"])
    return 0


# --- per-title measurement ---------------------------------------------------------------------

FRAME_RE = re.compile(r"^frame:(\d+)\s+pts:(\S+)\s+pts_time:(\S+)")


def parse_metadata_print(path: Path, keys: Sequence[str]) -> list[dict[str, str]]:
    """Frames from ffmpeg's `metadata=print:file=` output, in order, with the wanted keys."""
    frames: list[dict[str, str]] = []
    if not path.exists():
        return frames
    with path.open(encoding="utf-8", errors="replace") as fh:
        cur: dict[str, str] | None = None
        for line in fh:
            m = FRAME_RE.match(line)
            if m:
                cur = {"pts_time": m.group(3)}
                frames.append(cur)
                continue
            if cur is None or "=" not in line:
                continue
            key, _, value = line.strip().partition("=")
            if key in keys:
                cur[key] = value
    return frames


def parse_ffprobe_frames(path: Path) -> list[dict[str, str]]:
    rows = []
    if not path.exists():
        return rows
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            fields = dict(p.split("=", 1) for p in line.strip().split("|") if "=" in p)
            if fields:
                rows.append(fields)
    return rows


SINGLE = "lavfi.idet.single.current_frame"
REPEATED = "lavfi.idet.repeated.current_frame"
YAVG = "lavfi.signalstats.YAVG"


def pct(part: int, whole: int) -> float | None:
    return round(100.0 * part / whole, 2) if whole else None


def resid_segments(combed: Sequence[bool]) -> list[tuple[int, int]]:
    """1-s buckets (index / 23.976) with >= 20% combed, joined across gaps <= 1 s: [start, end)."""
    buckets: dict[int, list[int]] = {}
    for i, c in enumerate(combed):
        b = buckets.setdefault(int(i / FILM_FPS), [0, 0])
        b[0] += c
        b[1] += 1
    flagged = sorted(k for k, (c, n) in buckets.items() if n and c / n >= RESID_BUCKET_MIN)
    segments: list[list[int]] = []
    for k in flagged:
        if segments and k - segments[-1][1] <= RESID_GAP_S:
            segments[-1][1] = k + 1
        else:
            segments.append([k, k + 1])
    return [(s, e) for s, e in segments]


def dup_score(diffs: Sequence[float]) -> tuple[float | None, int]:
    eligible = hits = 0
    for i in range(0, len(diffs) - DUP_WINDOW + 1, DUP_WINDOW):
        window = diffs[i : i + DUP_WINDOW]
        med = statistics.median(window)
        if med < DUP_MEDIAN_MIN:
            continue
        eligible += 1
        if sum(1 for d in window if d <= DUP_RATIO * med) == 1:
            hits += 1
    return (round(hits / eligible, 3) if eligible else None), eligible


def survey_class(s: dict) -> str:
    comb, rff, dup, resid = s["comb_pct"], s["rff_pct"], s["dup_score"], s["resid_pct"]
    if comb is None:
        return "unmeasured"
    if comb <= CLASS_COMB_MAX and rff is not None and rff >= CLASS_SOFT_RFF_MIN:
        return "soft_telecine"
    if comb <= CLASS_COMB_MAX and dup is not None and dup >= CLASS_DUP_MIN:
        return "deinterlaced_telecine"
    if comb <= CLASS_COMB_MAX:
        return "progressive"
    if resid is not None and resid <= CLASS_HARD_RESID_MAX:
        return "hard_telecine"
    if resid is not None and resid >= CLASS_INTERLACED_RESID_MIN:
        return "interlaced"
    return "mixed"


def hms(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def cmd_title(args: argparse.Namespace) -> int:
    tmp, out_dir, n = Path(args.tmp), Path(args.out_dir), args.title
    errors = {}
    retries = {}
    for branch in ("a", "b_tff", "b_bff", "c", "p"):
        tries_file = tmp / f"{branch}.tries"
        tries = int(tries_file.read_text().strip() or 1) if tries_file.exists() else 1
        if tries > 1:
            retries[branch] = tries - 1
        rc_file = tmp / f"{branch}.rc"
        rc = int(rc_file.read_text().strip() or 1) if rc_file.exists() else 1
        if rc != 0:
            err = tmp / f"{branch}.err"
            text = err.read_text(errors="replace") if err.exists() else ""
            errors[branch] = f"exit {rc}: {clean_err(text)}"

    a = parse_metadata_print(tmp / "a.txt", (SINGLE, REPEATED))
    b = {
        order: parse_metadata_print(tmp / f"b_{order}.txt", (SINGLE,)) for order in ("tff", "bff")
    }
    c = parse_metadata_print(tmp / "c.txt", (YAVG,))
    p = parse_ffprobe_frames(tmp / "p.txt")

    frames = len(a)
    single = [f.get(SINGLE, "") for f in a]
    repeated = [f.get(REPEATED, "") for f in a]
    tff_n, bff_n = single.count("tff"), single.count("bff")
    order = "bff" if bff_n > tff_n else "tff"
    matched = [f.get(SINGLE, "") in COMBED for f in b[order]]
    diffs = [float(f[YAVG]) for f in c if YAVG in f]
    segments = resid_segments(matched)
    dup, eligible = dup_score(diffs)
    np_ = len(p)

    stats = {
        "t": n,
        "frames": frames,
        "probe_frames": np_,
        "rff_pct": pct(sum(1 for r in p if r.get("repeat_pict", "0") not in ("0", "")), np_),
        "prog_pct": pct(sum(1 for r in p if r.get("interlaced_frame") == "0"), np_),
        "tff_pct": pct(sum(1 for r in p if r.get("top_field_first") == "1"), np_),
        "comb_pct": pct(tff_n + bff_n, frames),
        "idet_tff": tff_n,
        "idet_bff": bff_n,
        "idet_progressive": single.count("progressive"),
        "idet_undetermined": single.count("undetermined"),
        "rep_pct": pct(sum(1 for r in repeated if r in ("top", "bottom")), frames),
        "match_order": order,
        "match_frames": len(b[order]),
        "resid_pct": pct(sum(matched), len(matched)),
        "resid_pct_other_order": pct(
            sum(f.get(SINGLE, "") in COMBED for f in b["bff" if order == "tff" else "tff"]),
            len(b["bff" if order == "tff" else "tff"]),
        ),
        "resid_s": sum(e - s for s, e in segments),
        "resid_segment_count": len(segments),
        "resid_segments": [f"{hms(s)}–{hms(e)}" for s, e in segments[:RESID_SEGMENTS_SHOWN]],
        "dup_score": dup,
        "dup_eligible": eligible,
        "errors": errors,
        "retries": retries,
    }
    stats["survey_class"] = survey_class(stats) if frames else "unmeasured"

    out_dir.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_dir / f"t{n:02d}.csv.gz", "wt", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            ["frame", "pts_time", "single", "repeated", "diff_yavg",
             "repeat_pict", "interlaced_frame", "top_field_first"]
        )
        for i in range(max(frames, np_)):
            fa = a[i] if i < frames else {}
            fp = p[i] if i < np_ else {}
            diff = c[i - 1].get(YAVG, "") if 0 < i <= len(c) else ""
            w.writerow(
                [i, fa.get("pts_time", ""), fa.get(SINGLE, ""), fa.get(REPEATED, ""), diff,
                 fp.get("repeat_pict", ""), fp.get("interlaced_frame", ""),
                 fp.get("top_field_first", "")]
            )
    with gzip.open(out_dir / f"t{n:02d}.match.csv.gz", "wt", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["frame", "pts_time_tff", "single_tff", "pts_time_bff", "single_bff"])
        for i in range(max(len(b["tff"]), len(b["bff"]))):
            ft = b["tff"][i] if i < len(b["tff"]) else {}
            fb = b["bff"][i] if i < len(b["bff"]) else {}
            w.writerow(
                [i, ft.get("pts_time", ""), ft.get(SINGLE, ""),
                 fb.get("pts_time", ""), fb.get(SINGLE, "")]
            )
    write_json(out_dir / f"t{n:02d}.json", stats)
    print(
        f"t{n:02d}: frames {frames}, comb {stats['comb_pct']}%, rep {stats['rep_pct']}%, "
        f"resid {stats['resid_pct']}% ({order}), dup {dup} ({eligible}), rff {stats['rff_pct']}% "
        f"-> {stats['survey_class']}" + (f"; errors {errors}" if errors else "")
    )
    return 0


# --- disc + report -----------------------------------------------------------------------------


def cmd_disc(args: argparse.Namespace) -> int:
    d = Path(args.dir)
    rip = read_json(Path(args.rip_json)) if args.rip_json else {}
    survey = {
        "stem": args.stem,
        "label": rip.get("label", ""),
        "serial": rip.get("serial", ""),
        "wall_s": args.wall_s,
        "decrypt_s": args.decrypt_s,
        "limit_s": args.limit_s,
        "decrypt": read_json(d / "decrypt.json") if (d / "decrypt.json").exists() else None,
        "titles": read_json(d / "inventory.json") if (d / "inventory.json").exists() else [],
    }
    for row in survey["titles"]:
        stats_file = d / f"t{row['t']:02d}.json"
        if row["status"] == "measure" and stats_file.exists():
            row["stats"] = read_json(stats_file)
    write_json(d / "survey.json", survey)
    return 0


def fmt(v: object, suffix: str = "") -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.2f}{suffix}"
    return f"{v}{suffix}"


def title_row(row: dict) -> tuple[str, list[str]]:
    t, status = row["t"], row["status"]
    dur = fmt(row.get("duration"))
    fo = row.get("field_order", "–")
    blank = ["–"] * 9
    if status == "skipped":
        return "", [str(t), "–", "–", "–", *blank[:8], f"skipped: {row.get('error', '')}"]
    if status == "same":
        return "", [str(t), dur, "–", fo, *blank[:8], f"same as t{row['same_as']}"]
    if status in ("short", "filtered"):
        note = "short (< 30 s), not measured" if status == "short" else "not in --titles"
        return "", [str(t), dur, "–", fo, *blank[:8], note]
    s = row.get("stats")
    if not s:
        return "", [str(t), dur, "–", fo, *blank[:8], "measure missing"]
    notes = [f"{row.get('size')} {row.get('dar')}", f"tff {fmt(s['tff_pct'], '%')}",
             f"match {s['match_order']}"]
    if s.get("retries"):
        notes.append("retried after a crash: " + ", ".join(f"{k} x{v}" for k, v in s["retries"].items()))
    if s["errors"]:
        notes.append("errors: " + "; ".join(f"{k} {v}" for k, v in s["errors"].items()))
    segs = ""
    if s["resid_segments"]:
        more = s["resid_segment_count"] - len(s["resid_segments"])
        segs = f"t{t}: " + ", ".join(s["resid_segments"]) + (f" (+{more} more)" if more > 0 else "")
    dup = f"{fmt(s['dup_score'])} ({s['dup_eligible']})"
    return segs, [
        str(t), dur, str(s["frames"]), fo, fmt(s["rff_pct"]), fmt(s["prog_pct"]),
        fmt(s["comb_pct"]), fmt(s["rep_pct"]), fmt(s["resid_pct"]), str(s["resid_s"]), dup,
        s["survey_class"], "; ".join(notes),
    ]


HEADER = ["t", "duration", "frames", "fo", "rff%", "prog%", "comb%", "rep%", "resid%", "resid_s",
          "dup_score (eligible)", "survey_class", "notes"]


def disc_section(survey: dict) -> Iterator[str]:
    yield f"## {survey['stem']} (label {survey['label']}, serial {survey['serial']})"
    yield ""
    dec = survey["decrypt"]
    wall = f"wall {survey['wall_s']} s (decrypt {survey['decrypt_s']} s)"
    if survey.get("limit_s"):
        wall += f"; DEV RUN, titles limited to {survey['limit_s']} s"
    yield f"**Decrypt:** {decrypt_line(dec) if dec else 'missing'}. {wall}."
    yield ""
    if dec is None or dec["status"] != "ok":
        yield "**FAILED: no title measured.**"
        yield ""
        return
    yield "| " + " | ".join(HEADER) + " |"
    yield "|" + "---|" * len(HEADER)
    seg_lines = []
    for row in survey["titles"]:
        segs, cells = title_row(row)
        yield "| " + " | ".join(c.replace("|", "/") for c in cells) + " |"
        if segs:
            seg_lines.append(segs)
    yield ""
    if seg_lines:
        yield "Residual-combing segments (first 8 per title):"
        yield ""
        for line in seg_lines:
            yield f"- {line}"
        yield ""


def cmd_report(args: argparse.Namespace) -> int:
    root = Path(args.root)
    lines = []
    for path in sorted(root.glob("*/survey.json")):
        if path.parent.name.startswith("_"):
            continue
        lines.extend(disc_section(read_json(path)))
    text = "\n".join(lines) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


# --- windows (cross-checks) --------------------------------------------------------------------


def read_csv_gz(path: Path) -> list[dict[str, str]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def cmd_window(args: argparse.Namespace) -> int:
    d, n = Path(args.dir), args.title
    stats = read_json(d / f"t{n:02d}.json")
    order = stats["match_order"]
    raw = read_csv_gz(d / f"t{n:02d}.csv.gz")
    match = read_csv_gz(d / f"t{n:02d}.match.csv.gz")
    for k in range(args.count):
        start = args.start + k * args.every
        end = start + args.dur
        rows = [r for r in raw if r["pts_time"] and start <= float(r["pts_time"]) < end]
        mrows = [
            r for r in match
            if r[f"pts_time_{order}"] and start <= float(r[f"pts_time_{order}"]) < end
        ]
        if not rows:
            break
        comb = sum(r["single"] in COMBED for r in rows)
        rep = sum(r["repeated"] in ("top", "bottom") for r in rows)
        resid = sum(r[f"single_{order}"] in COMBED for r in mrows)
        print(
            f"{hms(start)}+{args.dur:g}s: frames {len(rows)}, comb {pct(comb, len(rows))}%, "
            f"rep {pct(rep, len(rows))}%, matched {len(mrows)}, resid {pct(resid, len(mrows))}%"
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("keydir")
    s.add_argument("rip_json")
    s.set_defaults(func=cmd_keydir)

    s = sub.add_parser("decrypt")
    s.add_argument("--log", required=True)
    s.add_argument("--video-ts", required=True)
    s.add_argument("--exit", type=int, required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(func=cmd_decrypt)

    s = sub.add_parser("title-count")
    s.add_argument("ifo")
    s.set_defaults(func=cmd_title_count)

    s = sub.add_parser("inventory")
    s.add_argument("--probe-dir", required=True)
    s.add_argument("--count", type=int, required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--titles")
    s.set_defaults(func=cmd_inventory)

    s = sub.add_parser("title")
    s.add_argument("--tmp", required=True)
    s.add_argument("--title", type=int, required=True)
    s.add_argument("--out-dir", required=True)
    s.set_defaults(func=cmd_title)

    s = sub.add_parser("disc")
    s.add_argument("--dir", required=True)
    s.add_argument("--stem", required=True)
    s.add_argument("--rip-json")
    s.add_argument("--wall-s", type=int, required=True)
    s.add_argument("--decrypt-s", type=int, default=None)
    s.add_argument("--limit-s", type=float, default=None)
    s.set_defaults(func=cmd_disc)

    s = sub.add_parser("report")
    s.add_argument("root")
    s.add_argument("--out", help="write UTF-8 markdown here instead of stdout")
    s.set_defaults(func=cmd_report)

    s = sub.add_parser("window")
    s.add_argument("--dir", required=True)
    s.add_argument("--title", type=int, required=True)
    s.add_argument("--start", type=float, required=True)
    s.add_argument("--dur", type=float, required=True)
    s.add_argument("--every", type=float, default=0.0)
    s.add_argument("--count", type=int, default=1)
    s.set_defaults(func=cmd_window)

    args = ap.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
