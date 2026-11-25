#!/usr/bin/env bash
#SBATCH --job-name=whydra-layered
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=250G
#SBATCH --time=72:00:00
#SBATCH --signal=TERM@180
set -euo pipefail

# Submit from the repository root. Slurm runs a spool copy of this script.
cd "${SLURM_SUBMIT_DIR:?Submit this script with sbatch from the repository root}"
if [[ $# -lt 1 ]]; then
    echo 'Usage: sbatch [options] cluster.sbatch {single|multi} [WORKDIR] [launcher options]' >&2
    exit 2
fi
study=$1
shift
if [[ $# -gt 0 && $1 != -* ]]; then
    export WHYDRA_WORK=$1
    shift
fi
study_args=("$study")
case "$study" in
    multi)
        if [[ ${SLURM_CPUS_PER_TASK:-0} -lt 32 ]]; then
            echo 'Multi requires at least 32 CPUs per task.' >&2
            exit 2
        fi
        if [[ -n ${SLURM_ARRAY_TASK_ID:-} ]]; then
            if [[ ! $SLURM_ARRAY_TASK_ID =~ ^[0-4]$ ]]; then
                echo 'The array index must be a graph seed from 0 to 4.' >&2
                exit 2
            fi
            for option in "$@"; do
                if [[ $option == --seed || $option == --seed=* ]]; then
                    echo 'The array index selects the seed. Omit --seed when submitting an array.' >&2
                    exit 2
                fi
            done
            study_args+=(--seed "$SLURM_ARRAY_TASK_ID")
        fi
        ;;
    single)
        if [[ -n ${SLURM_ARRAY_TASK_ID:-} ]]; then
            echo 'Submit single as one job covering all five graphs.' >&2
            exit 2
        fi
        ;;
    *) echo 'Choose single or multi.' >&2; exit 2 ;;
esac

exec srun --nodes=1 --ntasks=1 --cpus-per-task="$SLURM_CPUS_PER_TASK" \
    bash benchmarking/synthetic/cluster_layered/run.sh "${study_args[@]}" "$@"
