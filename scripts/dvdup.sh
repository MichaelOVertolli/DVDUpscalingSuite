#!/usr/bin/env bash
# Run dvdup inside the runtime image with no network (plan dvd-pipeline_3f9c2e71, Design -> Containers).
#
#   scripts/dvdup.sh <command> [args...]
#
# Environment:
#   DVDUP_WORK    host work directory, mounted at /work (default: ./work)
#   DVDUP_OUT     host output directory, mounted at /out (default: ./out)
#   DVDUP_DEVICE  optical drive to pass through, e.g. /dev/sr0 (Linux hosts only; default: none)
#   DVDUP_IMAGE   image to run (default: dvdup:dev, the tag `docker build -t dvdup:dev .` produces)
set -euo pipefail

work="${DVDUP_WORK:-./work}"
out="${DVDUP_OUT:-./out}"
image="${DVDUP_IMAGE:-dvdup:dev}"
mkdir -p -- "$work" "$out"
work="$(cd -- "$work" && pwd)"
out="$(cd -- "$out" && pwd)"

args=(run --rm --network none -v "$work:/work" -v "$out:/out")
if [[ -n "${DVDUP_DEVICE:-}" ]]; then
    args+=(--device "$DVDUP_DEVICE")
fi
# -i/-t only when attached to a terminal, so `label`'s prompts work interactively and pipes still work.
if [[ -t 0 && -t 1 ]]; then
    args+=(-it)
fi

exec docker "${args[@]}" "$image" "$@"
