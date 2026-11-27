#!/usr/bin/env bash
# Install the reference evaluator independently of the timed worker environments.
set -euo pipefail
if [[ $# != 1 ]]; then
    echo "Usage: bash $0 WORKDIR" >&2
    exit 2
fi
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
mkdir -p -- "$1"
work=$(cd -- "$1" && pwd -P)
export UV_PYTHON_INSTALL_DIR="$work/python"
uv python install --no-bin 3.12.12
python="$work/venvs/metrics/bin/python"
uv venv --allow-existing --managed-python --python 3.12.12 "$work/venvs/metrics"
uv pip sync --python "$python" --require-hashes "$here/locks/metrics.txt"
scratch=$(mktemp -d "$work/.metrics.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
source_spec="$here/metrics-source.json"
repo=$("$python" -c 'import json,sys; print(json.load(open(sys.argv[1]))["repository"])' "$source_spec")
revision=$("$python" -c 'import json,sys; print(json.load(open(sys.argv[1]))["revision"])' "$source_spec")
archive_sha=$("$python" -c 'import json,sys; print(json.load(open(sys.argv[1]))["archive_sha256"])' "$source_spec")
gh api "repos/$repo/tarball/$revision" > "$scratch/source.tar.gz"
"$python" -c 'import hashlib,sys; actual=hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest(); actual == sys.argv[2] or sys.exit("Metrics source checksum mismatch")' "$scratch/source.tar.gz" "$archive_sha"
mkdir "$scratch/source"
tar -xzf "$scratch/source.tar.gz" --strip-components=1 -C "$scratch/source"
uv pip install --python "$python" --no-deps --no-build-isolation "$scratch/source"
"$python" -c 'import importlib.metadata,json,sys; from whydra_metrics import Attempt, score_graph, sid_whydra; expected=json.load(open(sys.argv[1]))["version"]; actual=importlib.metadata.version("whydra-benchmark-metrics"); actual == expected or sys.exit(f"Metrics version mismatch: {actual} != {expected}")' "$source_spec"
cp "$source_spec" "$work/metrics-source.json"
echo "Metrics evaluator ready: $python"
