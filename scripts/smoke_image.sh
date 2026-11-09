#!/usr/bin/env bash
# Smoke-test the runtime image end to end on a synthetic clip (plan dvd-pipeline_3f9c2e71, Unit 4
# step 3). Runs on the host; needs docker and a built image (`docker build -t dvdup:dev .`).
#
#   scripts/smoke_image.sh <scratch_dir> [seconds]
#
# <scratch_dir> must not exist yet or be empty; keep it outside the repo. seconds defaults to 90,
# which clears the 60-s too_short floor. Steps: ffmpeg (in the image) makes a hard-telecined
# 720x480 NTSC MPEG-2 clip with stereo AC-3 and two chapters; then, through scripts/dvdup.sh with
# --network none: import, label, classify, filter, encode (--preset ultrafast), mux, qc. It checks
# the output (HEVC 10-bit at the recipe's plan.target, 1440x1080 for this 4:3 clip; the recipe's
# frame rate as Matroska's default duration; the AC-3 track; the chapters; the duration), then
# re-runs classify, filter, encode, mux and checks that encode and mux were skipped by their stamps
# (outputs not rewritten). `run` is not used for the re-run: it cannot continue an imported title
# (docs/usage.md, `run`).
#
# Synthetic clips validate plumbing, never classifier decisions: VFM flags every testsrc2 frame as
# combed (docs/reference/tool-dumps/vs-props.txt), so this clip classifies as `interlaced` -> `bob`
# (QTempGaussMC), which is the slowest path. If classify exits 2 (manual), the recipe is switched
# to `bob` with cadence.override, the documented way (docs/recipe.md).
#
# Environment: DVDUP_IMAGE (default dvdup:dev).
set -euo pipefail

repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
scratch="${1:?usage: smoke_image.sh <scratch_dir> [seconds]}"
seconds="${2:-90}"
image="${DVDUP_IMAGE:-dvdup:dev}"
name="Smoke Test - Clip"

mkdir -p -- "$scratch/work/rip" "$scratch/out"
if [[ -n "$(ls -A -- "$scratch/out")" ]]; then
    echo "error: $scratch/out is not empty" >&2
    exit 1
fi
# Git Bash on Windows: keep /work as a container path, and hand docker a host path it can map.
# `pwd` there may print an MSYS mount (/tmp/... for %TEMP%), which docker cannot map, so convert
# to C:/... and then to /c/..., the form dvdup.sh's own `cd && pwd` keeps.
export MSYS_NO_PATHCONV=1
work="$(cd -- "$scratch/work" && pwd)"
out="$(cd -- "$scratch/out" && pwd)"
if command -v cygpath >/dev/null 2>&1; then
    to_host() { cygpath -m "$1" | sed -E 's#^([A-Za-z]):/#/\L\1/#'; }
    work="$(to_host "$work")"
    out="$(to_host "$out")"
fi

in_image() {  # in_image <entrypoint> args...: a tool from the image, /work mounted, no network
    local entry="$1"
    shift
    docker run --rm --network none -v "$work:/work" --entrypoint "$entry" "$image" "$@"
}
dv() { DVDUP_WORK="$work" DVDUP_OUT="$out" DVDUP_IMAGE="$image" "$repo/scripts/dvdup.sh" "$@"; }

rc=0
step() {  # step <label> <allowed exit codes, comma-separated> cmd...: time it, print its tail
    local label="$1" allowed="$2" t0 t1 log
    shift 2
    log="$scratch/$label.log"
    t0=$(date +%s)
    set +e
    "$@" >"$log" 2>&1
    rc=$?
    set -e
    t1=$(date +%s)
    printf '== %-14s exit %s  %ss\n' "$label" "$rc" "$((t1 - t0))"
    tail -n 3 -- "$log" | sed 's/^/   /'
    if [[ ",$allowed," != *",$rc,"* ]]; then
        echo "FAIL: $label exited $rc (full output: $log)" >&2
        exit 1
    fi
}
check() {  # check <description> <condition...>
    local what="$1"
    shift
    if "$@"; then echo "ok   $what"; else echo "FAIL $what" >&2; failed=1; fi
}

# 1. The synthetic source (the tests/clips.py "telecine" shape, stretched to $seconds).
half=$((seconds * 500))
printf ';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=%s\ntitle=One\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=%s\nEND=%s\ntitle=Two\n' \
    "$half" "$half" "$((seconds * 1000))" >"$scratch/work/rip/clip.ffmeta"
step make_clip 0 in_image ffmpeg -nostdin -hide_banner -v error -y \
    -f lavfi -i "testsrc2=size=720x480:rate=24000/1001:duration=$seconds" \
    -f lavfi -i "sine=frequency=440:sample_rate=48000:duration=$seconds" \
    -i /work/rip/clip.ffmeta -map 0:v -map 1:a -map_chapters 2 \
    -vf "telecine=first_field=top:pattern=23" \
    -c:v mpeg2video -b:v 6M -g 15 -bf 2 -flags +ilme+ildct+cgop -top 1 \
    -sc_threshold 1000000000 -aspect 4:3 -c:a ac3 -b:a 192k -ac 2 /work/rip/smoke_clip.mkv

# 2. The pipeline, through the wrapper.
step versions 0 dv versions
step import 0 dv import /work/rip/smoke_clip.mkv
disc="$(awk '{print $1}' "$scratch/import.log" | tail -n 1)"
[[ "$disc" =~ ^[0-9a-f]{16}$ ]] || { echo "FAIL: no disc id in import output" >&2; exit 1; }
tdir="$scratch/work/$disc/titles/1"
step label 0 dv label "$disc" --set 1 "$name"
step classify 0,2 dv classify "$disc"
if [[ $rc -eq 2 ]]; then
    echo "   classify said manual: switching the recipe to bob with cadence.override"
    in_image python -c '
import json, sys
p = sys.argv[1]
r = json.load(open(p, encoding="utf-8"))
r["cadence"]["override"] = True
r["cadence"]["field_order"] = "tff"
r["plan"].update(action="bob", output_fps="60000/1001", rff=True)
json.dump(r, open(p, "w", encoding="utf-8"), indent=2)
' "/work/$disc/titles/1/recipe.json"
fi
step filter 0 dv filter "$disc"
step encode 0 dv encode "$disc" --preset ultrafast
step mux 0 dv mux "$disc"
step qc 0,2 dv qc "$disc"
cat -- "$tdir/qc/report.json"
echo

# 3. The output.
failed=0
mkv="/out/$name.mkv"
# The recipe's target size, output rate, and that rate as a Matroska default duration in ns.
read -r tw th fps dd < <(in_image python -c '
import json, sys
p = json.load(open(sys.argv[1], encoding="utf-8"))["plan"]
num, den = (int(x) for x in p["output_fps"].split("/"))
print(p["target"][0], p["target"][1], p["output_fps"], round(1e9 * den / num))
' "/work/$disc/titles/1/recipe.json" | tr -d '\r')
docker run --rm --network none -v "$out:/out" --entrypoint ffprobe "$image" -v error \
    -show_entries stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate:format=duration \
    -of default=noprint_wrappers=1 "$mkv" | tr -d '\r' >"$scratch/ffprobe.txt"
docker run --rm --network none -v "$out:/out" --entrypoint mkvmerge "$image" -J "$mkv" \
    | tr -d '\r' >"$scratch/mkvmerge.json"
cat -- "$scratch/ffprobe.txt"
has() { grep -qx -- "$1" "$scratch/ffprobe.txt"; }
check "HEVC video" has codec_name=hevc
check "${tw}x${th} (recipe plan.target)" eval 'has width=$tw && has height=$th'
check "10-bit" has pix_fmt=yuv420p10le
check "frame rate $fps (recipe): default_duration $dd ns" \
    grep -q "\"default_duration\": $dd," "$scratch/mkvmerge.json"
check "AC-3 audio track" grep -q '"codec": "AC-3"' "$scratch/mkvmerge.json"
check "2 chapters" grep -q '"num_entries": 2' "$scratch/mkvmerge.json"
dur="$(sed -n 's/^duration=//p' "$scratch/ffprobe.txt")"
check "duration $dur s within 0.2 s of $seconds s" \
    awk -v d="$dur" -v s="$seconds" 'BEGIN { exit !((d - s) < 0.2 && (s - d) < 0.2) }'

# 4. Re-run: encode and mux must be skipped by their stamps.
before="$(stat -c '%Y %s' -- "$tdir/video.mkv" "$scratch/out/$name.mkv")"
for s in classify filter; do step "re_$s" 0,2 dv "$s" "$disc"; done
step re_encode 0 dv encode "$disc" --preset ultrafast
step re_mux 0 dv mux "$disc"
after="$(stat -c '%Y %s' -- "$tdir/video.mkv" "$scratch/out/$name.mkv")"
check "re-run rewrote neither video.mkv nor the output" test "$before" = "$after"

if [[ $failed -ne 0 ]]; then
    echo "smoke test FAILED" >&2
    exit 1
fi
echo "smoke test passed (disc $disc)"
