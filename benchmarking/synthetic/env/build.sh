#!/bin/sh
set -eu
# Run from the repository root. IMAGE is a local tag; this script does not publish it.
if [ "$#" -ne 1 ]; then
    echo 'Usage: sh benchmarking/synthetic/env/build.sh IMAGE' >&2
    exit 2
fi
BENCH_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
command -v docker >/dev/null 2>&1 || { echo 'Docker is not installed.' >&2; exit 1; }
docker info >/dev/null
uv run --no-project --python 3.12.12 "$BENCH_DIR/env/prepare.py" --output "$BENCH_DIR/vendor"
image=$1
set -- --platform linux/amd64 --tag "$image"
if revision=$(git -C "$BENCH_DIR" rev-parse --verify HEAD 2>/dev/null) &&
   [ -z "$(git -C "$BENCH_DIR" status --porcelain -- .)" ]; then
    set -- "$@" --label "org.opencontainers.image.revision=$revision"
fi
docker build "$@" "$BENCH_DIR"
docker image inspect --format '{{.Id}}' "$image"
