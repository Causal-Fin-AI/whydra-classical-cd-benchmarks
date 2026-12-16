# Whydra Classical Causal Discovery Benchmarks

Compare Whydra and other causal discovery libraries on the same data. Each attempt records its outcome and any available timings, memory samples and estimated graph. For a short installation check, run the [three-fit Docker smoke test](#test-docker-locally).

New builds use [Whydra v0.2.0](https://github.com/sb-ai-lab/Whydra/releases/tag/v0.2.0) and [whydra-benchmark-metrics v0.3.0](https://github.com/Causal-Fin-AI/whydra-benchmark-metrics/tree/33b0cedae10ad0df168f867ac66d68d7a4f25108), both pinned by source revision and archive checksum. The collector covers all 27 rows of the metric specification, including scalar `sid_whydra` for CPDAG and PAG. [Metric coverage and interpretation](benchmarking/synthetic/README.md#interpret-collected-metrics)

The [Table II CPU comparison](benchmarking/synthetic/README.md#run-the-table-ii-cpu-comparison) covers 32 library–algorithm combinations on the five mixed graph sizes in the comparison sheet.

## ICDE demo results

The CPU rows in Tables II and III of the ICDE demo use the December 8, 2026 release for the six mixed graph sizes from 10 to 500 nodes. The runs used a dual Intel Xeon 6960P system. The release includes the frozen inputs, per-fit records, hardware and software versions, and timeout policy. The archive's `comparison/rai-v021/report/comment.md` is the combined CPU report. [CPU results release](https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks/releases/tag/riki-rai-v021-tables-2-4-2026-12-08)

The CUDA release provides the combined reproduction package for both final paper tables. It contains the per-fit CSV, regeneration scripts, and rendered tables. [CUDA results release](https://github.com/Causal-Fin-AI/whydra-classical-cd-cuda-benchmarks/releases/tag/cuda-benchmark-evidence-20261208)

### ICDE demo input data

The benchmark uses six synthetic directed acyclic graphs (DAGs), one each at 10, 50, 100, 150, 250 and 500 nodes. Each DAG combines five regions generated with Erdős–Rényi, scale-free, block, layered and copying graph models. The recipe adds causal motifs and limits node degree. SCMGen 0.10.0 samples 10,000 rows from each fully observed graph. Each variable is a weighted sum of its parents plus Gaussian noise. Graph generation uses seed 0. Each benchmark setting schedules five fits with seeds 0–4 on the same saved observations.

The CPU results ZIP contains the inputs used for the CPU runs. Inside it, look for `cases/scaling_mixed_n<N>_seed0/`, where `<N>` is the number of nodes. For 10, 50, 100 and 500 nodes, the case folders are under `comparison/inputs/frozen/datasets/`. For 150 and 250 nodes, they are under `comparison/inputs/n150/` and `comparison/inputs/n250/`, respectively. [Download the CPU results ZIP](https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks/releases/download/riki-rai-v021-tables-2-4-2026-12-08/whydra-riki-comparison-results-2026-12-08.zip)

In each case folder, `data.npy` and `data.csv` are the observations, `column-order.npy` records their variable order, and `adjacency.npy` is the generating DAG. The `truth_cpdag.json` and `truth_pag.json` files contain the reference graphs. The generator settings and serialized model are in `recipe.json` and `scm.json`. Each input directory also contains a manifest with the file checksums.

## Run selected experiments and collect metrics

The current study uses five 100-node layered graphs (seeds 0–4), each with 10,000 observations. The one-worker baseline has 110 fits. The parallel sweep has 665 fits across 32, 24, 16, 12, 8, 4 and 2 workers. The default timeout is **30 minutes per fit**.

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

Start with seed 0 and the `fast` group. In the earlier one-worker study, the fast group returned valid graphs in **75 of 90 attempts** across the five layered inputs, including **43 of 45 FCI-family attempts**. All 90 attempts ended within 54 seconds. The four `heavy` settings timed out on all five graphs at the old ten-minute limit. [Recorded attempts](studies/2026-11-classical-cpu/data/stage1/all-settings.csv)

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

## Review the two demo-paper figures

The [reviewer edition](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/demo-cpu-review-v1) contains the figure PDFs, paper source and frozen inputs. From a clone of this repository, two commands verify every printed ratio using only Python 3.

```sh
git switch --detach demo-cpu-review-v1
python3 review.py
```

For an agent, ask it to run `python3 review.py --json` at this tag and summarize which pairs qualified, who finished sooner and which timings were close. To run 22 actual fits locally, follow the [reviewer guide](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/blob/demo-cpu-review-v1/studies/2026-11-classical-cpu/REVIEW.md). The [local replay results](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/tree/demo-cpu-review-v1/studies/2026-11-classical-cpu/data/local-replay) compare the same inputs on the original machines and on a Mac.

## Original four-figure edition

The [first study](studies/2026-11-classical-cpu/) benchmarks PC, RAI, FCI, CFCI, RFCI, GFCI and FCI+. At 100 nodes, it compares one-worker runs across five SCMGen graph families. At 500 nodes, it measures how five layered graphs scale from 8 to 32 requested workers. The study records failed fits and timeouts alongside successful returns.

- [Download the original paper edition and its 30 frozen datasets](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/classical-cpu-2026-11).
- [Inspect the measurements](studies/2026-11-classical-cpu/data/) or [read the LaTeX source](studies/2026-11-classical-cpu/classical-results.tex).

To rebuild the four paper figures from the recorded measurements, start at the repository root with Python 3 and Matplotlib installed:

```sh
cd studies/2026-11-classical-cpu
python3 reproduce/figures.py
```

This uses the checked-in measurements and runs locally. To rerun fits, see the [runner setup and smoke run](benchmarking/synthetic/README.md). The pinned Whydra and SCMGen source archives require access to those repositories; rebuilding the figures does not.

## Track a new experiment

[Open a study issue](https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks/issues/new?template=benchmark-study.yml) and add a dated entry to the [study index](studies/README.md). Record the input and result archives there so each study can be traced to its data and measurements.

## Origin

The runner was extracted from [whydra-experiments at the revision used for the study](https://github.com/Causal-Fin-AI/whydra-experiments/tree/a6b81054e3d8e451c86db2aa305035bb266b7488/benchmarking/synthetic). The baseline used [Whydra at fc387a37](https://github.com/Causal-Fin-AI/Whydra/commit/fc387a37ab52e4fa658ebc310bd97c5c73f64231). The two repositories now have independent Git histories.

## License

The original benchmark code and documentation in this repository are licensed under the [Apache License, Version 2.0](LICENSE). Third-party components retain their own licenses.
