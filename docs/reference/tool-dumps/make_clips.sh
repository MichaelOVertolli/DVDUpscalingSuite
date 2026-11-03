#!/usr/bin/env bash
# Make the two synthetic clips the props dump and the tier-2 check use (plan dvd-pipeline_3f9c2e71,
# Unit 0 step 4). Runs on the host; needs docker and the dvdup:dev image. Synthetic clips validate
# plumbing only (props, frame counts, hashes), never classifier decisions.
#
#   docs/reference/tool-dumps/make_clips.sh <clips_dir>
#
# soft_telecine.mkv       72 progressive frames at 24000/1001 with 3:2 RFF flags. ffmpeg cannot
#                         write RFF flags, so mjpegtools' mpeg2enc -p encodes it in a throwaway
#                         ubuntu:26.04 container (mjpegtools is not part of either image).
# hard_telecine_mixed.mkv 90 TFF interlaced MPEG-2 frames at 30000/1001: 1.5 s of telecine=23 film,
#                         then 1.5 s of true interlace (tinterlace), so VFM leaves combed frames
#                         and the ivtc graph really substitutes QTempGaussMC frames.
set -euo pipefail
clips="$(cd -- "${1:?usage: make_clips.sh <clips_dir>}" && pwd)"
image="${DVDUP_IMAGE:-dvdup:dev}"
# Git Bash on Windows: keep /clips as a container path, and hand docker a C:/... host path.
export MSYS_NO_PATHCONV=1
if command -v cygpath >/dev/null 2>&1; then clips="$(cygpath -m "$clips")"; fi

docker run --rm --network none -v "$clips:/clips" --entrypoint ffmpeg "$image" \
  -nostdin -hide_banner -loglevel error -y \
  -f lavfi -i "testsrc2=size=720x480:rate=24000/1001:duration=3" \
  -pix_fmt yuv420p -f yuv4mpegpipe /clips/film24.y4m

docker run --rm -v "$clips:/clips" ubuntu:26.04 bash -c '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends mjpegtools >/dev/null
  mpeg2enc -v 0 -f 8 -F 1 -a 2 -p -o /clips/soft.m2v < /clips/film24.y4m'

docker run --rm --network none -v "$clips:/clips" --entrypoint bash "$image" -c '
  set -e
  mkvmerge -q -o /clips/soft_telecine.mkv /clips/soft.m2v
  ffmpeg -nostdin -hide_banner -loglevel error -y \
    -f lavfi -i "testsrc2=size=720x480:rate=24000/1001:duration=1.5" \
    -f lavfi -i "testsrc2=size=720x480:rate=60000/1001:duration=1.5" \
    -filter_complex "[0:v]format=yuv420p,telecine=first_field=top:pattern=23[a];[1:v]format=yuv420p,tinterlace=mode=interleave_top[b];[a][b]concat=n=2:v=1:a=0,setfield=tff[v]" \
    -map "[v]" -c:v mpeg2video -flags +ilme+ildct -top 1 -b:v 8M -maxrate 9M -bufsize 1835k \
    -aspect 4:3 /clips/hard_telecine_mixed.mkv
  rm -f /clips/film24.y4m /clips/soft.m2v'
ls -l "$clips"
