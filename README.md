# Whydra Classical Causal Discovery Benchmarks

## ICDE demo results

[Download the ICDE reproduction package](https://github.com/Causal-Fin-AI/whydra-classical-cd-cuda-benchmarks/releases/download/cuda-benchmark-evidence-20261208/whydra-icde-benchmark-reproduction.zip), extract it and open `tables/generated/paper-tables.html` for **Table II (runtime)** and **Table III (peak memory)**. The package covers both CPU and GPU.

From the extracted directory, rebuild both tables offline with Python 3.9+ (`python3` on some systems).

```sh
python tables/build_tables.py --out regenerated
```

Open `regenerated/paper-tables.html`. To verify a measured cell, look up its median and worker count in `regenerated/paper-cells.csv`. Filter `tables/runs.csv` by device, algorithm, library ID (e.g. `whydra`), nodes and workers. The `asset`, `source` and `setting_id` columns identify the original records. See `tables/README.md` to rebuild from the raw archives.

## CPU setup for the paper

We used **one mixed graph at each of 10, 50, 100, 150, 250 and 500 nodes**. SCMGen 0.10.0 sampled 10,000 fully observed rows per graph from a linear Gaussian model. Each graph combines Erdős–Rényi, scale-free, block, layered and copying regions, with added causal motifs and bounded node degrees. We fixed the graph seed at 0 and scheduled five fits per setting (seeds 0–4) on the same observations. We used Fisher–Z tests at α = 0.05 with unrestricted conditioning depth.

The CPU runs used Linux on two Intel Xeon 6960P processors, with one logical CPU per worker. We compared PC, FCI, RFCI and RAI.

| Paper result | CPU measurement |
| --- | --- |
| Table II, seconds | End-to-end wall time from worker startup through cleanup. Take the median of five fits at each worker count, then the fastest median. |
| Table III, MiB | At 100 and 500 nodes, use 32 requested workers and take the median peak proportional set size (PSS) summed over the process tree. |

Parallel runs used **1, 2, 4, 8, 12 or 16 workers** at 10 and 50 nodes and **32, 64 or 128** at 100–500 nodes. Sequential methods used one worker. The 100-node comparison also includes selected one-worker baselines. Gray entries flag a directed cycle in at least one fit. TMO marks a measured or inferred three-hour timeout.

### ICDE demo input data

[Download the CPU results ZIP](https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks/releases/download/riki-rai-v021-tables-2-4-2026-12-08/whydra-riki-comparison-results-2026-12-08.zip). Under `comparison/inputs/`, open `frozen/datasets/` for 10, 50, 100 and 500 nodes, `n150/` for 150 or `n250/` for 250. Each contains a manifest and `cases/scaling_mixed_n<N>_seed0/`.

In each case folder, `data.npy` and `data.csv` are the observations, `column-order.npy` records their variable order, and `adjacency.npy` is the generating DAG. The `truth_cpdag.json` and `truth_pag.json` files contain the reference graphs. The generator settings and serialized model are in `recipe.json` and `scm.json`. Each input directory also contains a manifest with the file checksums.

### Rerun CPU fits

The [CPU release](https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks/releases/tag/riki-rai-v021-tables-2-4-2026-12-08) lists the versions and run directories. The paper uses completed fits from the initial 30-minute runs and three-hour retries for timed-out settings. RAI used the warning patch on Whydra 0.2.0 through 150 nodes and 0.2.1 at 250 and 500 nodes.

[Rerun Whydra PC at 10 nodes with two workers](benchmarking/synthetic/README.md#rerun-a-table-ii-cell) · [GPU runs and logs](https://github.com/Causal-Fin-AI/whydra-classical-cd-cuda-benchmarks/releases/tag/cuda-benchmark-evidence-20261208)

## Optional launches

[Two-fit installation check](benchmarking/synthetic/README.md#run-two-pc-fits-locally) · [Five-size comparison](benchmarking/synthetic/README.md#optional-five-size-comparison)

<details>
<summary>Docker smoke test and layered graph sweeps on one machine or Slurm</summary>

### Run selected experiments and collect metrics

This example uses five layered graphs (100 nodes, graph seeds 0–4) and a 30-minute default timeout. [Test Docker locally](#test-docker-locally) before launching a sweep.

### 1. Set up the machine

Run the five-seed study on a Linux x86-64 machine with Docker. The parallel sweep needs 32 logical CPUs and at least 250 GiB of allocated RAM per node. To run only the baseline on a 16 GiB machine, use `single` with the default one-CPU profile. On Slurm, use paths available at the same location on each compute node.

Clone the repository if needed. If you received a checkout command for a specific revision, use that command.

```bash
git clone https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks.git
cd whydra-classical-cd-benchmarks
```

From the repository root, set the paths used in the commands below.

```bash
bench=benchmarking/synthetic/cluster_layered
export WHYDRA_WORK="$HOME/whydra-layered-v020"
export WHYDRA_DATA="$WHYDRA_WORK/datasets"
export WHYDRA_OUTPUT="$WHYDRA_WORK/results-30m"
```

On a prepared machine, point these variables at the work directory, the extracted graphs (the directory containing `manifest.json`) and persistent result storage. Upgrading from the historical worker requires a new work directory and a rebuilt image; changing the checkout does not update installed packages. Frozen datasets may be reused. If your site supplies its own installation, set `WHYDRA_IMAGE` to its rebuilt worker image ID, `WHYDRA_PYTHON` to the launcher Python and `WHYDRA_METRICS_PYTHON` to the evaluator Python.

<details>
<summary>First installation on a new machine</summary>

Install Git, Docker, uv 0.12.1, a C++ compiler and GitHub CLI. Sign in with an account that can read the benchmark, metrics and SCMGen repositories; the Whydra release is public. Run this once on an internet-connected host from a clean, committed checkout to download the frozen inputs and install both Python environments and the worker image.

```bash
bash "$bench/prepare.sh" "$WHYDRA_WORK"
```

The optional frozen-image shortcut requires identical package installation inputs. The original benchmark `image.tar.gz` contains the older Whydra and cannot be used for this upgrade; omit the second argument to build v0.2.0. To update only the evaluator for rescoring saved fits, run `bash benchmarking/synthetic/env/prepare_metrics.sh "$WHYDRA_WORK"`; this leaves the discovery worker version unchanged.

</details>

### Test Docker locally

With the frozen inputs and worker image installed, this smoke test runs three fits on seed 0. It runs Whydra PC with one and two workers and causal-learn FCI with one worker. Each fit gets two CPUs, 3 GiB of RAM and a two-minute timeout. The generic runner also supports Docker Desktop on Apple Silicon with the Linux amd64 worker image.

```bash
runner=benchmarking/synthetic
image="${WHYDRA_IMAGE:-$(cat "$WHYDRA_WORK/worker.id")}"
"${WHYDRA_PYTHON:-$WHYDRA_WORK/venvs/core/bin/python}" "$runner/run.py" \
    --config "$runner/configs/docker-smoke.json" --data "$WHYDRA_DATA" \
    --runtime docker --image "$image" --output "$WHYDRA_OUTPUT/docker-smoke"

bash "$bench/run.sh" metrics --runs "$WHYDRA_OUTPUT/docker-smoke" \
    --data "$WHYDRA_DATA" --output "$WHYDRA_WORK/smoke-metrics" --pag-image "$image"
```

Check both discovery and scoring before launching the pilot.

- In `$WHYDRA_OUTPUT/docker-smoke/progress.json`, all three fits should report `ok`.
- In `$WHYDRA_WORK/smoke-metrics/metrics.csv`, find the `causal-learn` / `FCI` row for `ancestry_errors`. On the frozen input with the pinned worker, expect **status `ok`, value `163`** across 9,900 ordered pairs of variables. The `reason` column explains a missing score.

You can rerun the metrics command on saved fits. To resume discovery, add `--resume` to the discovery command. The two PC fits supply a worker timing ratio in `smoke-metrics/scaling.csv`. Each fit records the backend Whydra actually used in `record.json`.

### 2. Run a pilot on one graph

Start with seed 0 and the `fast` group. [Recorded attempts](studies/2026-11-classical-cpu/data/stage1/all-settings.csv)

```bash
bash "$bench/run.sh" single --seed 0 --group fast --resource-profile multi --dry-run
bash "$bench/run.sh" single --seed 0 --group fast --resource-profile multi
bash "$bench/run.sh" multi  --seed 0 --group fast --workers 32
```

The dry run should print `"experiments": 18`. The next two commands run those 18 one-worker fits and the 15 parallel-capable settings at 32 workers. Use the same machine profile and Docker image for both. [Collect the pilot results](#4-collect-and-read-results) before expanding the sweep.

### 3. Expand to all five graphs

**Direct launch.** On one prepared machine, run the baseline once and one sweep per seed. To use several machines, assign each a different seed.

```bash
bash "$bench/run.sh" single --group fast --resource-profile multi
for seed in 0 1 2 3 4; do
    bash "$bench/run.sh" multi --seed "$seed" --group fast
done
```

**Slurm.** Submit from the repository root. With one node available, run the baseline first, then submit the array. The array runs one seed at a time. Change `%1` to `%2` for two concurrent seeds.

```bash
sbatch --exclusive "$bench/cluster.sbatch" single --group fast --resource-profile multi
sbatch --exclusive --array=0-4%1 "$bench/cluster.sbatch" multi --group fast
```

Inspect `progress.json` in each run directory. Then try `--group heavy` on seed 0. To finish the entire matrix, repeat the baseline and all five sweeps with `--group all`. Using the same inputs, image, settings and output directory reuses completed fits. To change the timeout, use `--timeout-minutes 10` and a new output directory. [Custom groups and scheduling by graph size](benchmarking/synthetic/README.md#choose-experiment-groups)

### 4. Collect and read results

After the pilot, run the collector on the two saved run directories. It uses the prepared worker image for independent graph checks. For a site-provided worker, set `WHYDRA_IMAGE` to its installed ID.

```bash
bash "$bench/run.sh" metrics \
    --runs "$WHYDRA_OUTPUT/single-32cpu" "$WHYDRA_OUTPUT/multi/seed0" \
    --data "$WHYDRA_DATA" --output "$WHYDRA_WORK/metrics" \
    --metrics all
```

After the full sweep, replace `"$WHYDRA_OUTPUT/multi/seed0"` with `"$WHYDRA_OUTPUT"/multi/seed*` to include every completed seed directory. For a quick first pass that skips causal scoring, use `--metrics structural`.

For a partial sweep, the report counts the settings requested across its launch sessions and includes any additional fits found on disk. It records timeouts, rejected graphs and requested fits that never started. The run provenance in `metrics.json` also shows the size of the full experiment plan.

| File or directory | What to look for |
| --- | --- |
| Run directory → `progress.json`, `settings/` | Completion counts and individual graphs, logs, timeouts and process samples |
| Metrics directory → `metrics.csv` | Scores, timings and memory per attempt, with a reason for missing values |
| Metrics directory → `scaling.csv` | Worker speedups and memory growth for comparable runs |
| Metrics directory → `metrics.json` | Graph audits, failure rates, coverage and summaries across independent input graphs |

</details>

<details>
<summary>Rebuild figures from previous studies</summary>

### Two-figure demo

The [reviewer edition](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/demo-cpu-review-v1) contains the figure PDFs, paper source and frozen inputs. From a clone of this repository, two commands verify every printed ratio using only Python 3.

```sh
git switch --detach demo-cpu-review-v1
python3 review.py
```

Use `python3 review.py --json` for machine-readable results. To run 22 actual fits locally, follow the [reviewer guide](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/blob/demo-cpu-review-v1/studies/2026-11-classical-cpu/REVIEW.md). The [local replay results](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/tree/demo-cpu-review-v1/studies/2026-11-classical-cpu/data/local-replay) compare the same inputs on the original machines and on a Mac.

### Four-figure edition

The [first study](studies/2026-11-classical-cpu/) benchmarks PC, RAI, FCI, CFCI, RFCI, GFCI and FCI+. At 100 nodes, it compares one-worker runs across five SCMGen graph families. At 500 nodes, it measures how five layered graphs scale from 8 to 32 requested workers. The study records failed fits and timeouts alongside successful returns.

- [Download the original paper edition and its 30 frozen datasets](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/classical-cpu-2026-11).
- [Inspect the measurements](studies/2026-11-classical-cpu/data/) or [read the LaTeX source](studies/2026-11-classical-cpu/classical-results.tex).

To rebuild the four paper figures from the recorded measurements, start at the repository root with Python 3 and Matplotlib installed:

```sh
cd studies/2026-11-classical-cpu
python3 reproduce/figures.py
```

This uses the checked-in measurements and runs locally. To rerun fits, see the [runner setup and smoke run](benchmarking/synthetic/README.md). The pinned Whydra and SCMGen source archives require access to those repositories; rebuilding the figures does not.

</details>

## Track a new experiment

New builds use [Whydra v0.2.0](https://github.com/sb-ai-lab/Whydra/releases/tag/v0.2.0) and [whydra-benchmark-metrics v0.3.0](https://github.com/Causal-Fin-AI/whydra-benchmark-metrics/tree/33b0cedae10ad0df168f867ac66d68d7a4f25108), both pinned by source revision and archive checksum. The collector covers all 27 rows of the metric specification, including scalar `sid_whydra` for CPDAG and PAG. [Metric coverage and interpretation](benchmarking/synthetic/README.md#interpret-collected-metrics)

[Open a study issue](https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks/issues/new?template=benchmark-study.yml) and add a dated entry to the [study index](studies/README.md). Record the input and result archives there so each study can be traced to its data and measurements.

## Origin

The runner was extracted from [whydra-experiments at the revision used for the study](https://github.com/Causal-Fin-AI/whydra-experiments/tree/a6b81054e3d8e451c86db2aa305035bb266b7488/benchmarking/synthetic). The baseline used [Whydra at fc387a37](https://github.com/Causal-Fin-AI/Whydra/commit/fc387a37ab52e4fa658ebc310bd97c5c73f64231). The two repositories now have independent Git histories.

## License

Original benchmark code and documentation are licensed under [Apache 2.0](LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md) for software included in the releases.
