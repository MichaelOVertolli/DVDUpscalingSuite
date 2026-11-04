#!/usr/bin/env bash
# Disc survey (plan dvd-pipeline_3f9c2e71, Unit 1 step 2, P7): decrypt each archived raw ISO the
# stage-0 way, check for scrambled sectors, then measure every title frame by frame. Evidence for
# picking fixtures, not the classifier. Runs inside the runtime image; the analysis is
# scripts/survey_analyze.py (stdlib only, run by the image's python3).
#
# One container per category directory (Git Bash on Windows; run from the repo root):
#
#   MSYS_NO_PATHCONV=1 docker run --rm --network none --entrypoint bash \
#     -v 'D:\ISOs\Movies:/isos:ro' -v "$(pwd -W)/scripts:/scripts:ro" -v 'D:\ISOs\_survey:/work' \
#     dvdup:dev /scripts/survey_iso.sh FILM_A_16X9LB FILM_B FILM_C
#
# Options (before the stems):
#   --keep-decrypted     keep /work/<stem>/dec afterwards (default: deleted after the disc)
#   --reuse-decrypted    skip dvdbackup when /work/<stem>/dec exists (the sector check still runs)
#   --titles 1,4         measure only these titles (development)
#   --limit S            decode only the first S seconds of each title (development)
#
# Per stem it reads /isos/<stem>.raw.iso and /isos/<stem>.dvdcss/<image_cache_dirname>/ (the name
# is in /isos/<stem>.rip.json) and writes /work/<stem>/: dvdbackup.log, decrypt.json, probe/,
# inventory.json, tNN.csv.gz, tNN.match.csv.gz, tNN.json, survey.log and survey.json. The ISO
# mount is read-only; nothing under /isos is ever written. Build the markdown afterwards with
# `survey_analyze.py report E:/ISOs/_survey` on the host.
set -uo pipefail

analyze() { python3 -I /scripts/survey_analyze.py "$@"; }
log() { printf '%s %s\n' "$(date +%T)" "$*"; }

keep=0
reuse=0
titles=""
limit=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --keep-decrypted) keep=1; shift ;;
        --reuse-decrypted) reuse=1; shift ;;
        --titles) titles="$2"; shift 2 ;;
        --limit) limit="$2"; shift 2 ;;
        --) shift; break ;;
        -*) echo "unknown option $1" >&2; exit 2 ;;
        *) break ;;
    esac
done
[[ $# -gt 0 ]] || { echo "usage: survey_iso.sh [options] STEM..." >&2; exit 2; }

in_limit=()
probe_limit=()
if [[ -n "$limit" ]]; then
    in_limit=(-t "$limit")
    probe_limit=(-read_intervals "%+$limit")
fi

# One title: ffprobe flags plus four ffmpeg branches as parallel processes (a serial split graph
# measured ~95 fps here, separate processes ~160 fps). Branch b runs for both field orders; the
# analysis keeps (a)'s majority as the order used and the other as data.
measure_title() {
    local src="$1" t="$2" tmp="$3"
    rm -rf -- "$tmp"; mkdir -p -- "$tmp"
    local ff=(ffmpeg -hide_banner -nostdin -v error -nostats "${in_limit[@]}"
              -f dvdvideo -title "$t" -i "$src" -an -sn -dn -fps_mode passthrough)
    local match="fieldmatch=combmatch=full,decimate,idet"
    local key="metadata=print:key=lavfi.idet.single.current_frame"
    # ffmpeg 8.0.1 sometimes segfaults at start-up on the fieldmatch,decimate,idet,metadata chain
    # (about 1 run in 12 on a 31-s title, with no frame written). A run killed by a signal is
    # retried, up to 3 attempts; the attempt count is kept in <branch>.tries.
    branch() {
        local name="$1" rc try; shift
        for try in 1 2 3; do
            "$@" >/dev/null 2>"$tmp/$name.err"
            rc=$?
            echo "$try" >"$tmp/$name.tries"
            (( rc < 128 )) && break
        done
        echo "$rc" >"$tmp/$name.rc"
    }
    branch a "${ff[@]}" -vf "idet,metadata=print:file=$tmp/a.txt" -f null - &
    branch b_tff "${ff[@]}" -vf "${match/fieldmatch=/fieldmatch=order=tff:},$key:file=$tmp/b_tff.txt" -f null - &
    branch b_bff "${ff[@]}" -vf "${match/fieldmatch=/fieldmatch=order=bff:},$key:file=$tmp/b_bff.txt" -f null - &
    branch c "${ff[@]}" -vf "tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=$tmp/c.txt" -f null - &
    branch p ffprobe -v error "${probe_limit[@]}" -f dvdvideo -title "$t" -i "$src" \
        -select_streams v:0 -show_entries frame=repeat_pict,interlaced_frame,top_field_first \
        -of compact=p=0 -o "$tmp/p.txt" &
    wait
}

survey_disc() {
    local stem="$1"
    local out="/work/$stem" t0 t1 rc
    t0=$(date +%s)
    mkdir -p -- "$out"
    log "== $stem"
    local iso="/isos/$stem.raw.iso" rip="/isos/$stem.rip.json"
    if [[ ! -f "$iso" || ! -f "$rip" ]]; then
        log "missing $iso or $rip"; return 1
    fi
    local keydir
    keydir=$(analyze keydir "$rip") || { log "no image_cache_dirname in $rip"; return 1; }

    # 1. Decrypt (stage-0 behaviour). libdvdcss may write to its cache, so it gets a copy.
    local dec="$out/dec"
    if [[ $reuse -eq 1 && -d "$dec/$stem/VIDEO_TS" ]]; then
        log "reusing $dec"
        rc=0
    else
        rm -rf -- "$dec" /tmp/dvdcss
        mkdir -p -- "$dec" /tmp/dvdcss
        cp -r -- "/isos/$stem.dvdcss/$keydir" /tmp/dvdcss/
        log "dvdbackup -M"
        DVDCSS_CACHE=/tmp/dvdcss DVDCSS_VERBOSE=2 \
            dvdbackup -M -i "$iso" -n "$stem" -o "$dec" >"$out/dvdbackup.log" 2>&1
        rc=$?
    fi
    t1=$(date +%s)
    local video_ts="$dec/$stem/VIDEO_TS"
    local decrypt_ok=1
    analyze decrypt --log "$out/dvdbackup.log" --video-ts "$video_ts" --exit "$rc" \
        --out "$out/decrypt.json" || decrypt_ok=0
    local decrypt_s=$(( $(date +%s) - t0 ))

    if [[ $decrypt_ok -eq 1 ]]; then
        # 2. Inventory: every title in VIDEO_TS.IFO through ffprobe's dvdvideo demuxer.
        local count
        count=$(analyze title-count "$video_ts/VIDEO_TS.IFO")
        log "titles: $count"
        rm -rf -- "$out/probe"; mkdir -p -- "$out/probe"
        local t
        for (( t = 1; t <= count; t++ )); do
            ffprobe -v error -f dvdvideo -title "$t" -i "$dec/$stem" -select_streams v:0 \
                -show_entries format=duration:stream=field_order,display_aspect_ratio,width,height \
                -of json >"$out/probe/t$(printf %02d "$t").json" \
                2>"$out/probe/t$(printf %02d "$t").err"
        done
        local todo
        todo=$(analyze inventory --probe-dir "$out/probe" --count "$count" \
            --out "$out/inventory.json" ${titles:+--titles "$titles"})
        log "measure: ${todo:-none}"

        # 3-4. Measure each remaining title, whole title.
        for t in $todo; do
            local ts; ts=$(date +%s)
            measure_title "$dec/$stem" "$t" "/tmp/survey/$stem/t$t"
            analyze title --tmp "/tmp/survey/$stem/t$t" --title "$t" --out-dir "$out"
            log "t$t done in $(( $(date +%s) - ts )) s"
            rm -rf -- "/tmp/survey/$stem/t$t"
        done
    else
        log "decrypt FAILED; no title measured"
    fi

    # 6. Delete the decrypted copy unless asked to keep it.
    if [[ $keep -eq 0 ]]; then
        rm -rf -- "$dec"
    fi
    analyze disc --dir "$out" --stem "$stem" --rip-json "$rip" --wall-s $(( $(date +%s) - t0 )) \
        --decrypt-s "$decrypt_s" ${limit:+--limit-s "$limit"}
    log "== $stem done in $(( $(date +%s) - t0 )) s (decrypt+check $decrypt_s s, dvdbackup $(( t1 - t0 )) s)"
}

status=0
for stem in "$@"; do
    mkdir -p -- "/work/$stem"
    survey_disc "$stem" 2>&1 | tee "/work/$stem/survey.log" || status=1
done
exit $status
