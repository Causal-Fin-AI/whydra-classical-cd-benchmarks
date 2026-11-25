#!/usr/bin/env bash
# Run from a prepared instance or as a Slurm job step.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
export WHYDRA_WORK=${WHYDRA_WORK:-"$HOME/whydra-layered-work"}
if [[ ${1:-} == metrics ]]; then
    shift
    python=${WHYDRA_METRICS_PYTHON:-"$WHYDRA_WORK/venvs/metrics/bin/python"}
    exec "$python" -B "$here/../collect_metrics.py" "$@"
fi
python=${WHYDRA_PYTHON:-"$WHYDRA_WORK/venvs/core/bin/python"}
if [[ -z ${WHYDRA_PYTHON:-} && ! -x $python ]]; then
    python=python3
fi
exec "$python" -B "$here/launch.py" "$@"
