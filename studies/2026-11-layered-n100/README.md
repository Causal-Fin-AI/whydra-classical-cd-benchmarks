# Five-seed, 100-node layered benchmark

Each of the five frozen SCMGen layered graphs has 100 nodes and 10,000 observations. Each fit uses Fisher Z at α = 0.05, unrestricted conditioning depth and a 20-minute timeout.

| Job | What runs | Attempts |
| --- | --- | ---: |
| `multi` | 19 parallel-capable library–algorithm settings at 32, 24, 16, 12, 8, 4 and 2 workers, in that order | 133 per seed, 665 total |
| `single` | All 22 settings at one worker on all five graphs | 110 total |

## Run directly on a prepared instance

Use a Linux x86-64 instance with access to its local Docker daemon. Each multiprocessing job needs 32 logical CPUs and at least 250 GiB of effective RAM. The runner reserves 20% of memory and caps each fit at 200 GiB. For the baseline, allocate one CPU and 16 GiB of RAM for a 12 GiB fit limit.

Start from the repository root. If the instance was set up with `prepare.sh`, use its defaults. For a site-provided image, set the paths to the Python environment that runs the launcher, the extracted inputs and persistent output storage outside the checkout. Use the same immutable Docker worker image ID on all seed nodes. The example looks up that ID from a locally installed tag.

```bash
bench=benchmarking/synthetic/cluster_layered
export WHYDRA_PYTHON=/opt/whydra/venvs/core/bin/python
export WHYDRA_DATA=/mnt/whydra/datasets
export WHYDRA_OUTPUT=/mnt/whydra/results
WHYDRA_IMAGE=$(docker image inspect --format '{{.Id}}' whydra-layered:cluster)
export WHYDRA_IMAGE
```

The coordinator Python needs the packages in `benchmarking/synthetic/env/locks/core.txt`. The worker image needs the benchmark code and its library environments. To verify the inputs and print the plan before running any fits, use `--dry-run`. Expect 133 attempts for one seed.

```bash
bash "$bench/run.sh" multi --seed 0 --dry-run
bash "$bench/run.sh" multi --seed 0
```

For five instances in parallel, run the second command once on each instance, using a different seed from 0 through 4. Each instance runs one fit at a time and tries historically faster settings first within each worker count.

The one-worker baseline is a separate job. Run it once if you need fresh baseline measurements on this cluster.

```bash
bash "$bench/run.sh" single
```

## Submit the same work through Slurm

From the repository root, use the same environment settings as above. Make the checkout and configured paths available on every selected node. Use a shared output directory to collect all five seeds in one place.

```bash
bench=benchmarking/synthetic/cluster_layered
sbatch --exclusive --array=0-4 "$bench/cluster.sbatch" multi
```

Slurm can run up to five seeds concurrently as nodes become available. Each array task requests a separate node with 32 CPUs and 250 GiB of RAM. To reproduce the one-worker baseline, submit one job covering all five graphs.

```bash
sbatch --cpus-per-task=1 --mem=16G "$bench/cluster.sbatch" single
```

Add your site's `--partition` or `--account` options before the script path as needed. The default Slurm time limit is 48 hours. Both launch modes also accept `--data`, `--output` and `--image` after the study name to override the environment.

## Prepare a new instance or shared work directory

If you need the runtime and inputs, run this on an internet-connected Linux x86-64 host with Docker, Git, GitHub CLI, uv 0.12.1 and a C++ compiler. The source build requires GitHub read access to the benchmark, Whydra and SCMGen repositories.

```bash
bench=benchmarking/synthetic/cluster_layered
export WHYDRA_WORK="$HOME/whydra-layered-work"
bash "$bench/prepare.sh" "$WHYDRA_WORK"
```

Preparation verifies the released data, installs the coordinator under `$WHYDRA_WORK/venvs/core` and exports the Docker image to `$WHYDRA_WORK/worker.tar.gz`. If you have the original benchmark `image.tar.gz`, pass its path as a second argument to `prepare.sh` to reuse the frozen library environments. To supply only the inputs to an existing installation, extract `classical-100-layered-inputs.tar.gz` and set `WHYDRA_DATA` to its `datasets/` directory. [Input archive](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/download/classical-cpu-2026-11/classical-100-layered-inputs.tar.gz)

With this layout, set only `WHYDRA_WORK` on the compute nodes. It defaults to `$HOME/whydra-layered-work`. The launcher reads its `datasets/` directory, writes to `results/` and loads the image identified by `worker.id` from the saved archive if needed. If you share the prepared Python environment, mount it at the same absolute path on compatible Linux nodes.

## Read results and resume

Under the output directory, `multi/seed0/` through `multi/seed4/` each contain a `progress.json` with counts by status. The `single/` directory holds the baseline. Each job's `settings/` tree contains the individual fit records, logs, resource samples and any returned graphs. A completed queue includes errors, rejected graphs and timeouts. Preserve these directories when sharing results.

After an interruption, rerun the same command with the same checkout, data, worker image and output directory. The launcher skips completed attempts. To resume just seed 3 under Slurm, submit the array with `--array=3`. If a job was forcibly killed and moves to another node, check that its old worker container has exited. The run manifest records hardware for each session.

The single-worker job measures causal-learn PC and FCI and pcalg FCI+ once per graph. Use each of those timings as the comparison for that algorithm and seed at every Whydra worker count. For Whydra's own speedup, divide its one-worker time by its time at the chosen worker count for the same algorithm and graph. The previously completed single-worker baseline used a different machine. Record that hardware difference if you reuse it.
