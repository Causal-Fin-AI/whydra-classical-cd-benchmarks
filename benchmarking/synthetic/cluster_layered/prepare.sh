#!/usr/bin/env bash
# Prepare shared inputs, the coordinator Python and a portable Docker image.
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: bash $0 SHARED_WORKDIR [FROZEN_IMAGE_TAR_GZ]" >&2
    exit 2
fi
if [[ $(uname -sm) != 'Linux x86_64' ]]; then
    echo 'Prepare the portable runtime on a Linux x86-64 host.' >&2
    exit 1
fi
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
repo=$(git -C "$here" rev-parse --show-toplevel)
bench=$repo/benchmarking/synthetic
# git archive below contains only committed files. Never silently run old pins
# while the coordinator reads edited files from the working tree.
if [[ -n $(git -C "$repo" status --porcelain --untracked-files=all -- \
    benchmarking/synthetic studies/2026-11-classical-cpu/reproduce/verify_inputs.py) ]]; then
    echo 'Commit or remove local benchmark source changes before preparing the runtime; preparation exports the committed source tree.' >&2
    exit 1
fi
mkdir -p -- "$1"
work=$(cd -- "$1" && pwd -P)
exec 9>"$work/.prepare.lock"
flock 9
scratch=$(mktemp -d "$work/.prepare.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT

asset=classical-100-layered-inputs.tar.gz
data_sha=e000cf00cd6bdaf2be21529fd01f5c665b27e41a3708f9c1d4f873dc5e88acda
manifest_sha=046906f5650d63ebf4e01aca44e0667be083b422db7aff7426a3ea16745ff565
verify() { printf '%s  %s\n' "$1" "$2" | sha256sum -c -; }
if [[ ! -d $work/datasets ]]; then
    if [[ ! -f $work/$asset ]]; then
        gh release download classical-cpu-2026-11 --repo Causal-Fin-AI/whydra-classical-benchmarks \
            --pattern "$asset" --dir "$scratch"
        verify "$data_sha" "$scratch/$asset"
        mv -- "$scratch/$asset" "$work/$asset"
    fi
    verify "$data_sha" "$work/$asset"
    tar --no-same-owner -xzf "$work/$asset" -C "$scratch"
    mv -- "$scratch/datasets" "$work/datasets"
fi
verify "$manifest_sha" "$work/datasets/manifest.json"

# Install the interpreter on shared storage as well as its virtual environment.
export UV_PYTHON_INSTALL_DIR="$work/python"
uv python install --no-bin 3.12.12
core=$work/venvs/core
mkdir -p -- "$work/venvs"
uv venv --allow-existing --managed-python --python 3.12.12 "$core"
uv pip install --python "$core/bin/python" --require-hashes -r "$bench/env/locks/core.txt"
"$core/bin/python" "$repo/studies/2026-11-classical-cpu/reproduce/verify_inputs.py" "$work/datasets"
bash "$bench/env/prepare_metrics.sh" "$work"

# Export only the committed source tree, including the worker and its adapters.
tree=$(git -C "$repo" rev-parse HEAD:benchmarking/synthetic)
if [[ -f $work/worker.id ]]; then
    if [[ $(cat "$work/worker.source") != "$tree" ]]; then
        echo 'This work directory contains an image for another runner revision. Use a new directory for the new revision.' >&2
        exit 1
    fi
    (cd "$work" && sha256sum -c worker.tar.gz.sha256)
    echo "Ready: $work"
    exit 0
fi
source_dir=$scratch/source
mkdir -- "$source_dir"
git -C "$repo" archive "$tree" | tar --same-permissions -x -C "$source_dir"
tag=whydra-layered:prepare-${scratch##*.}
docker info >/dev/null
if [[ $# -eq 2 ]]; then
    base_id=sha256:ae65a456131523301dce1c794604960c534a3d93a56495acf1a56124bf993cbd
    verify 155e040a169c64dca079d5da058d29768e8bdf53843b4c6227b0372faa717a14 "$2"
    docker image load --input "$2"
    [[ $(docker image inspect --format '{{.Id}}' whydra-synthetic:yc80-v1) == "$base_id" ]]
    # An overlay cannot upgrade installed packages. The immutable base image's
    # installation inputs must match before replacing its source and receipts.
    if ! docker run --rm --network none -i \
        --mount "type=bind,src=$source_dir,dst=/expected,readonly" \
        --entrypoint /opt/venvs/core/bin/python "$base_id" \
        - /opt/benchmark/env /expected/env <<'PYTHON'
import hashlib
import json
from pathlib import Path
import sys

installed, expected = map(Path, sys.argv[1:])
versions = json.loads((expected / 'versions.json').read_text())
files = ['sources.json', 'versions.json', 'r-sources.json', 'pcalg.Makevars', 'uv.txt', 'install.py']
for name in versions['environments']:
    lock = versions.get('platform_locks', {}).get(name, {}).get('Linux', name)
    files.append(f'locks/{lock}.txt')
for name in files:
    actual, wanted = installed / name, expected / name
    if not actual.is_file() or hashlib.sha256(actual.read_bytes()).digest() != hashlib.sha256(wanted.read_bytes()).digest():
        sys.exit(f'Frozen image environment differs from the requested source: {name}')
PYTHON
    then
        echo 'The frozen image cannot supply this release. Rerun prepare.sh without FROZEN_IMAGE_TAR_GZ to build the pinned environments.' >&2
        exit 1
    fi
    # Keep the validated package environments and overlay the current worker source.
    docker build --platform linux/amd64 --network none --pull=false --tag "$tag" --file - "$source_dir" <<'DOCKERFILE'
FROM whydra-synthetic:yc80-v1
COPY *.py /opt/benchmark/
COPY adapters /opt/benchmark/adapters
COPY configs /opt/benchmark/configs
COPY env /opt/benchmark/env
DOCKERFILE
else
    bash "$source_dir/env/build.sh" "$tag"
fi
id=$(docker image inspect --format '{{.Id}}' "$tag")
[[ $id =~ ^sha256:[0-9a-f]{64}$ ]]
docker image tag "$id" whydra-layered:cluster
docker image rm "$tag" >/dev/null
docker image save "$id" | gzip -1 > "$scratch/worker.tar.gz"
(cd "$scratch" && sha256sum worker.tar.gz > worker.tar.gz.sha256)
printf '%s\n' "$id" > "$scratch/worker.id"
printf '%s\n' "$tree" > "$scratch/worker.source"
# worker.id is the completion marker read by the Slurm jobs.
for file in worker.tar.gz worker.tar.gz.sha256 worker.source worker.id; do
    mv -- "$scratch/$file" "$work/$file"
done
echo "Ready: $work"
