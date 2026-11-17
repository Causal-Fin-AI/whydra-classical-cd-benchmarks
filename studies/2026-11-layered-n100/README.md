# Five-seed, 100-node layered benchmark

Run classical causal discovery on five frozen SCMGen layered graphs, seeds 0–4, with 10,000 observations per graph. Each fit uses Fisher Z at α = 0.05, unrestricted conditioning depth and a 20-minute timeout.

| Job | What runs | Attempts |
| --- | --- | ---: |
| Single-worker baseline | All 22 library–algorithm settings on all five graphs, one worker and one CPU per fit | 110 |
| Multiprocessing sweep | The 19 parallel-capable settings at 32, 24, 16, 12, 8, 4 and 2 workers, one job per seed | 133 per seed, 665 total |

Each job runs one fit at a time. Within each worker count it tries historically faster settings first. The single-worker job measures causal-learn PC, causal-learn FCI and pcalg FCI+ once per graph. Use the measurement for the same algorithm and graph as the serial baseline across worker counts. Whydra’s own speedup is its one-worker time divided by its time at the selected worker count. When reusing the completed baseline, record that it was measured on a different machine.

## Prepare once

Use Linux x86-64 with a local Docker daemon, Git, GitHub CLI, uv 0.12.1 and a C++ compiler. Your GitHub account needs read access to this private repository, Whydra and SCMGen for the source build. The preparation host needs internet access. Put both the checkout and the work directory on storage mounted at the same absolute paths on the compute nodes. Use compatible Linux environments on the preparation host and the compute nodes so they can run the shared Python environment.

From the repository root, choose a writable shared directory outside the checkout. The example uses your home directory if it is shared.

```bash
work="$HOME/whydra-layered-work"
bench=benchmarking/synthetic/cluster_layered
bash "$bench/prepare.sh" "$work"
```

If you already have the original `image.tar.gz` from the benchmark, pass its path as a second argument to `prepare.sh`. This verifies the frozen base image and adds the worker code from the checked-out commit. The default builds the pinned environments from source.

Preparation verifies the released input archive and saves one worker image for all nodes. Each job loads this image on its own node if needed. To check the plan before requesting any nodes, run the following commands. Expect 110 attempts for the baseline and 133 for the selected seed.

```bash
"$work/venvs/core/bin/python" "$bench/launch.py" single --data "$work/datasets" --dry-run
"$work/venvs/core/bin/python" "$bench/launch.py" multi --seed 0 --data "$work/datasets" --dry-run
```

## Submit to Slurm

From the repository root, submit the five-seed multiprocessing sweep. Each array task requests one node with 32 CPUs and 250 GiB of allocatable memory for a 200 GiB fit limit. The original machines had 256 GiB RAM. Slurm can start the first seed as soon as one qualifying node is free and run up to five seeds concurrently. Each seed gets its own output directory.

```bash
sbatch --exclusive --array=0-4 "$bench/cluster.sbatch" multi "$work"
```

To reproduce the single-worker baseline as well, submit this separate job. It processes all five seeds with a 12 GiB fit limit.

```bash
sbatch --cpus-per-task=1 --mem=16G "$bench/cluster.sbatch" single "$work"
```

Add your site's partition or account flags to `sbatch` if required. Both jobs request 48 hours by default. A shorter scheduler limit can be set with `--time`. For another scheduler, allocate equivalent resources, load `$work/worker.tar.gz` into the node's Docker daemon, then run the matching `launch.py` command above with `--image "$(cat "$work/worker.id")" --output "$work/results"` in place of `--dry-run`. Give each multiprocessing job its own `--seed`.

## Check progress and resume

`squeue -u "$USER"` shows queued and active Slurm jobs. Under `$work/results`, the baseline writes `single/` and the array writes `multi/seed0/` through `multi/seed4/`. Each directory contains `progress.json` with completion counts by status and a `settings/` tree with individual records, logs and resource samples. Returned graphs are saved with their fit records. A finished queue includes errors, graph rejections and timeouts in its attempt count. Keep the whole results directory when handing off the measurements.

After an interruption, resubmit the same command with the same checkout, data, image and results directory. To resume only seed 3, use `--array=3`. Completed attempts are reused. If a job was forcibly killed and moved to another node, first check that its old worker container has exited. The run manifest records the hardware for each session.
