#!/usr/bin/env bash
# Classifier fixture capture (plan dvd-pipeline_3f9c2e71, Unit 1 step 5). Runs inside the runtime
# image on an already decrypted disc and writes the stage-4 inputs of one title (layout decided
# 2026-11-06: public summaries, private per-frame tables):
#
#   <out>/_private/titles/<slug>/{flags.json, idet.csv.gz, idet_summary.txt, match.csv.gz}
#                                        (gitignored, never staged)
#   <out>/titles/<slug>/{label.json, summary.json}
#   <out>/discs/<disc>/lsdvd.yaml        (lsdvd -x -Oy, the volume label replaced by <disc>)
#
# usage: capture_fixture.sh [--disc DISC_SLUG] [--label LABEL] [--out DIR] [--work DIR]
#                           VIDEO_TS_PARENT TITLE SLUG
#   --disc   slug of the disc fixture (default: SLUG); also recorded in label.json
#   --label  the disc's volume label, replaced by DISC_SLUG wherever lsdvd prints it (default: the
#            VIDEO_TS parent's name, which is the label passed to `dvdbackup -n`)
#   --out    fixture root (default: tests/fixtures)
#   --work   scratch directory for the video-only source.mkv (default: /tmp/dvdup-capture);
#            emptied afterwards. No video is ever written under --out.
#
# The analysis is scripts/capture_analysis.py next to this script: `match` (pass 2) runs under the
# image's /opt/venv python with VapourSynth (D4 = C, D12); the rest is stdlib. Decrypting the disc
# is the stage-0 recipe of scripts/survey_iso.sh. Example (Git Bash on Windows, repo root):
#
#   MSYS_NO_PATHCONV=1 docker run --rm --network none --entrypoint bash \
#     -v 'D:\ISOs\_capture:/work' -v "$(pwd -W)/scripts:/scripts:ro" \
#     -v "$(pwd -W)/tests/fixtures:/fixtures" dvdup:dev \
#     /scripts/capture_fixture.sh --disc tv-z --out /fixtures --work /work/tmp \
#       /work/MY_DISC/dec/MY_DISC 3 hard_telecine-z
#
# Steps: lsdvd; demux the title's video stream (stream copy, the Stage 2 command without audio,
# subtitles or -preindex, which only affect chapters); the ffprobe prior and pass 1 (idet) in
# parallel; pass 2 with pass 1's dominant field order; label.json's captured_with; summary.json.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
an() { python3 -I "$here/capture_analysis.py" "$@"; }
log() { printf '%s %s\n' "$(date +%T)" "$*"; }

disc=""
label=""
out="tests/fixtures"
work="/tmp/dvdup-capture"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --disc) disc="$2"; shift 2 ;;
        --label) label="$2"; shift 2 ;;
        --out) out="$2"; shift 2 ;;
        --work) work="$2"; shift 2 ;;
        --) shift; break ;;
        -*) echo "unknown option $1" >&2; exit 2 ;;
        *) break ;;
    esac
done
[[ $# -eq 3 ]] || { echo "usage: capture_fixture.sh [options] VIDEO_TS_PARENT TITLE SLUG" >&2; exit 2; }
src_dir="$1" title="$2" slug="$3"
disc="${disc:-$slug}"
label="${label:-$(basename "$src_dir")}"
[[ "$title" =~ ^[0-9]+$ ]] || { echo "TITLE must be a number" >&2; exit 2; }
[[ "$slug" =~ ^[a-z0-9][a-z0-9_-]*$ && "$disc" =~ ^[a-z0-9][a-z0-9_-]*$ ]] \
    || { echo "slugs are [a-z0-9][a-z0-9_-]*" >&2; exit 2; }
[[ -f "$src_dir/VIDEO_TS/VIDEO_TS.IFO" ]] || { echo "no VIDEO_TS/VIDEO_TS.IFO in $src_dir" >&2; exit 2; }

tdir="$out/_private/titles/$slug"
pdir="$out/titles/$slug"
mkdir -p -- "$tdir" "$pdir" "$work"
tmp="$work/$slug"
rm -rf -- "$tmp"; mkdir -p -- "$tmp"
trap 'rm -rf -- "$tmp"' EXIT
t0=$(date +%s)

log "== $slug (title $title of $disc)"
lsdvd -x -Oy "$src_dir" 2>"$tmp/lsdvd.err" | an lsdvd --slug "$disc" --label "$label" --out "$out/discs/$disc/lsdvd.yaml"

log "demux (video only)"
ffmpeg -hide_banner -nostdin -nostats -v error -y -f dvdvideo -title "$title" -i "$src_dir" \
    -map 0:v:0 -c copy -an -sn -dn "$tmp/source.mkv"

log "prior + pass 1"
ffprobe -v error -select_streams v:0 \
    -show_entries frame=interlaced_frame,top_field_first,repeat_pict -of compact=p=0 \
    "$tmp/source.mkv" | an flags --out "$tdir/flags.json" &
prior=$!
ffmpeg -hide_banner -nostdin -nostats -i "$tmp/source.mkv" -map 0:v:0 \
    -vf "idet,metadata=mode=print:file=/dev/stdout" -an -f null - 2>"$tmp/idet.log" \
    | an idet --log "$tmp/idet.log" --csv "$tdir/idet.csv.gz" --summary "$tdir/idet_summary.txt"
wait "$prior"

order=$(an order "$tdir/idet.csv.gz")
log "pass 2 (VFM + VDecimate dry run), order $order"
/opt/venv/bin/python -I "$here/capture_analysis.py" match --source "$tmp/source.mkv" \
    --order "$order" --out "$tdir/match.csv.gz"

{
    ffmpeg -hide_banner -version | head -1
    lsdvd -V 2>&1 | head -1
    /opt/venv/bin/python -I -c 'import vapoursynth as vs; c = vs.core; print(f"VapourSynth core {c.core_version}"); [print(p.namespace, p.identifier, p.version) for p in c.plugins() if p.namespace in ("bs", "vivtc")]'
} >"$tmp/versions.txt"
an label --dir "$pdir" --private "$tdir" --disc "$disc" --order "$order" --versions "$tmp/versions.txt"
an summary --dir "$pdir" --private "$tdir"
log "== $slug done in $(( $(date +%s) - t0 )) s"
