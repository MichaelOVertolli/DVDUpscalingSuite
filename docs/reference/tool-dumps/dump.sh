#!/usr/bin/env bash
# Regenerate every file in docs/reference/tool-dumps/ (plan dvd-pipeline_3f9c2e71, Unit 0 step 4).
# Runs INSIDE the runtime image; the clips come from make_clips.sh. From the repo root on the host:
#
#   docs/reference/tool-dumps/make_clips.sh "$CLIPS"
#   MSYS_NO_PATHCONV=1 docker run --rm --network none --entrypoint bash \
#     -v "$PWD/docs/reference/tool-dumps:/dumps" -v "$CLIPS:/clips" dvdup:dev \
#     /dumps/dump.sh "dvdup:dev ($(docker inspect --format '{{.Id}}' dvdup:dev | cut -c1-19))"
set -euo pipefail
image_label="${1:?usage: dump.sh <image label>}"
out=/dumps
clips=/clips
cd /tmp  # bestsource writes its index cache next to the cwd/user dir, never into /dumps

header() {  # header <command>
    printf '# dvdup tool/API dump (plan dvd-pipeline_3f9c2e71, Unit 0 step 4)\n'
    printf '# image: %s\n# date: %s\n# command: %s\n\n' "$image_label" "$(date -u +%Y-%m-%d)" "$1"
}

dump() {  # dump <file> <command...>
    local file="$1"; shift
    # Some tools (x265 --help) exit non-zero after printing help; record the status, keep going.
    { header "$*"; "$@" 2>&1 || echo "[exit status $?]"; } > "$out/$file"
}

dump ffmpeg-demuxer-dvdvideo.txt ffmpeg -hide_banner -h demuxer=dvdvideo
dump ffmpeg-filter-idet.txt ffmpeg -hide_banner -h filter=idet
dump ffmpeg-filter-fieldmatch.txt ffmpeg -hide_banner -h filter=fieldmatch
dump ffmpeg-filter-mpdecimate.txt ffmpeg -hide_banner -h filter=mpdecimate
dump x265-help.txt x265 --help
dump mkvmerge-help.txt mkvmerge --help

# Version table (markdown).
{
    header "dump.sh (versions block)"
    echo "## Apt packages (dpkg-query)"
    echo
    echo "| package | version |"
    echo "|---|---|"
    for p in ffmpeg x265 mkvtoolnix mediainfo lsdvd dvdbackup gddrescue libdvdread8t64 libdvdnav4 \
             libdvdcss2; do
        echo "| $p | $(dpkg-query -W -f='${Version}' "$p") |"
    done
    echo
    echo "## Tool --version first lines"
    echo
    echo '```'
    ffmpeg -hide_banner -version | head -1
    x265 --version 2>&1 | grep -E "version|build info"
    mkvmerge --version
    mediainfo --version | tail -1
    lsdvd -h 2>&1 | grep -m1 lsdvd
    dvdbackup --version | head -1
    ddrescue --version | head -1
    vspipe --version | grep -E "Core|API"
    python --version
    echo "libdvdcss: $(ldconfig -p | grep libdvdcss.so.2)"
    echo '```'
    echo
    echo "libdvd-pkg source tarball check (from the image's dvdcss build stage): libdvdcss_1.5.0.orig.tar.bz2"
    echo "sha256 f204a9d8ac8a8414095d556373e5af9b95bb7cc72bf1467d936a48c961e8c474 (the .sha256 shipped in"
    echo "libdvd-pkg 1.5.0-1-1; checked with sha256sum --check --strict in the Dockerfile)."
    echo
    echo "## Python packages in /opt/venv"
    echo
    echo "| distribution | version |"
    echo "|---|---|"
    python - <<'EOF'
import importlib.metadata as m
for d in sorted(m.distributions(), key=lambda d: d.metadata["Name"].lower()):
    print(f"| {d.metadata['Name']} | {d.version} |")
EOF
    echo
    echo "## VapourSynth plugins loaded by the core"
    echo
    echo "| namespace | identifier | name |"
    echo "|---|---|---|"
    python - <<'EOF'
import vapoursynth as vs
for p in vs.core.plugins():
    print(f"| {p.namespace} | {p.identifier} | {p.name} |")
EOF
} > "$out/versions.md"

python "$out/dump_vs_api.py" "$out" "$(header 'python dump_vs_api.py' | sed '/^# command/d')"

{
    python "$out/props_dump.py" "$clips/soft_telecine.mkv" "$clips/hard_telecine_mixed.mkv" \
        "$(header 'python props_dump.py' | sed '/^# command/d')"
} > "$out/vs-props.txt" 2>&1

# Tier-2 property: y4m stream sha256 identical at core.num_threads 1 and 4 (each run twice).
{
    header "vspipe -c y4m -a src=hard_telecine_mixed.mkv -a threads=N -a part=P tier2_ivtc.vpy - | sha256sum"
    echo "nproc in the container: $(nproc)"
    for part in out deint; do
        for t in 1 4 1 4; do
            h=$(vspipe -c y4m -a src="$clips/hard_telecine_mixed.mkv" -a threads="$t" -a part="$part" \
                "$out/tier2_ivtc.vpy" - 2>/tmp/vspipe.err | sha256sum | cut -c1-64)
            echo "part=$part threads=$t sha256=$h  ($(grep -E '^Output' /tmp/vspipe.err || tail -1 /tmp/vspipe.err))"
        done
    done
} > "$out/tier2-determinism.txt"
ls -l "$out"
