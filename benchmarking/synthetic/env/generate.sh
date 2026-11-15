#!/bin/sh
set -eu
if [ "$#" -lt 2 ]; then
    echo 'Usage: sh benchmarking/synthetic/env/generate.sh IMAGE DATA_DIR [generator options]' >&2
    exit 2
fi
IMAGE=$1
DATA_DIR=$2
shift 2
if [ "$(id -u)" -eq 0 ]; then
    echo 'Run data generation as a regular user so the container also runs without root.' >&2
    exit 1
fi
mkdir -p "$DATA_DIR"
DATA_DIR=$(CDPATH= cd -- "$DATA_DIR" && pwd)
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    --memory 6g --cpus 2 --pids-limit 128 --tmpfs /tmp:rw,nosuid,size=2g \
    --user "$(id -u):$(id -g)" --mount "type=bind,source=$DATA_DIR,target=/output" \
    --entrypoint /opt/venvs/core/bin/python "$IMAGE" /opt/benchmark/generate.py \
    --output /output --pag-python /opt/venvs/tetrad/bin/python "$@"
