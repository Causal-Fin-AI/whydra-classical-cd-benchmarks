#!/usr/bin/env bash
#SBATCH --job-name=whydra-layered
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=250G
#SBATCH --time=48:00:00
#SBATCH --signal=TERM@180
set -euo pipefail

# Submit from the repository root. Slurm runs a spool copy of this script.
cd "${SLURM_SUBMIT_DIR:?Submit this script with sbatch from the repository root}"
if [[ $# != 2 ]]; then
    echo 'Usage: sbatch [options] cluster.sbatch {single|multi} SHARED_WORKDIR' >&2
    exit 2
fi
study=$1
work=$(cd -- "$2" && pwd -P)
study_args=("$study")
case "$study" in
    multi)
        if [[ ! ${SLURM_ARRAY_TASK_ID:-} =~ ^[0-4]$ || ${SLURM_CPUS_PER_TASK:-0} -lt 32 ]]; then
            echo 'Multi requires an array index 0..4 and at least 32 CPUs per task.' >&2
            exit 2
        fi
        study_args+=(--seed "$SLURM_ARRAY_TASK_ID")
        ;;
    single)
        if [[ -n ${SLURM_ARRAY_TASK_ID:-} ]]; then
            echo 'Submit single as one job covering all five graphs.' >&2
            exit 2
        fi
        ;;
    *) echo 'Choose single or multi.' >&2; exit 2 ;;
esac

image=$(cat "$work/worker.id")
if [[ ! $image =~ ^sha256:[0-9a-f]{64}$ ]]; then
    echo 'The prepared worker image ID is invalid.' >&2
    exit 1
fi
if ! docker image inspect "$image" >/dev/null 2>&1; then
    docker image load --input "$work/worker.tar.gz"
    docker image inspect "$image" >/dev/null
fi
exec srun --nodes=1 --ntasks=1 --cpus-per-task="$SLURM_CPUS_PER_TASK" \
    "$work/venvs/core/bin/python" -B benchmarking/synthetic/cluster_layered/launch.py \
    "${study_args[@]}" --image "$image" --data "$work/datasets" --output "$work/results"
