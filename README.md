# Whydra Classical Causal Discovery Benchmarks

CPU benchmarks of Whydra and other libraries for classical causal discovery. This repository keeps the runner, study designs and measurements together so a later Whydra release can be compared with a recorded baseline.

## Run selected experiments and collect metrics

The five-seed layered study uses 100-node graphs with 10,000 observations each. The one-worker baseline has 110 fits. The multiprocessing sweep has 133 fits per seed, 665 total, at 32, 24, 16, 12, 8, 4 and 2 workers. Each fit now has a **30-minute timeout**, configurable with `--timeout-minutes`. A fit is one library–algorithm, input graph, worker count and repeat seed.

Clone the repository and run commands from its root.

```bash
git clone https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks.git
cd whydra-classical-cd-benchmarks
bench=benchmarking/synthetic/cluster_layered
export WHYDRA_WORK="$HOME/whydra-layered-work"
export WHYDRA_OUTPUT="$WHYDRA_WORK/results-30m"
```

### Prepare the runtime and data

Use Linux x86-64 and a local Docker daemon. The multiprocessing profile requires 32 logical CPUs and a memory allocation of at least 250 GiB, with a 200 GiB limit per fit. The small one-worker profile uses one CPU and a 12 GiB fit limit on a 16 GiB instance. For controlled worker scaling, run the baseline with `--resource-profile multi` on the same hardware and worker image as the sweep.

For a fresh installation, use an internet-connected host with Git, uv 0.12.1, a C++ compiler and GitHub CLI authenticated for the benchmark, metrics, Whydra and SCMGen repositories. This prepares the frozen inputs, coordinator, Docker worker and a separate metrics environment.

```bash
bash "$bench/prepare.sh" "$WHYDRA_WORK"
```

If you have the original benchmark `image.tar.gz`, pass its path as the second argument. On Slurm, mount the checkout and work directory at the same absolute paths on each compute node. Keep results on persistent storage outside the checkout.

On a prepared instance, set `WHYDRA_PYTHON`, `WHYDRA_IMAGE`, `WHYDRA_DATA` and `WHYDRA_OUTPUT` to the site's coordinator Python, installed benchmark Docker image, extracted `datasets/` directory and results root. Use the same immutable worker image on all nodes. `WHYDRA_METRICS_PYTHON` selects the evaluator Python. The Python, data and result defaults are under `WHYDRA_WORK`. The worker image comes from `worker.id`, with `whydra-layered:cluster` as the local-tag fallback. To add metrics to an existing installation, run the following.

```bash
bash benchmarking/synthetic/env/prepare_metrics.sh "$WHYDRA_WORK"
```

### Choose a group and launch

The groups use earlier measurements on these five layered graphs. `fast` includes settings that returned quickly even when the returned graph failed validation.

| Group | One-worker fits across five seeds | Multiprocessing fits per seed | Historical evidence |
| --- | ---: | ---: | --- |
| `fast` | 90 | 105 | 18 settings returned within 53.42 seconds, including errors and rejected graphs |
| `heavy` | 20 | 28 | Whydra CFCI/GFCI and pcalg CFCI/FCI timed out on every seed at the old 600-second limit |
| `all` | 110 | 133 | Runs the fast group before the heavy group |

Begin with the fast baseline and one multiprocessing seed. The dry run verifies inputs and prints selected counts and timeout budgets.

```bash
bash "$bench/run.sh" --list-groups
bash "$bench/run.sh" single --resource-profile multi --group fast --seed 0 --dry-run
bash "$bench/run.sh" single --resource-profile multi --group fast --seed 0
bash "$bench/run.sh" multi --group fast --seed 0
```

For Slurm, the following runs the fast sweep on all five seeds with at most **one node active at once**. Change `%1` to `%2` when two nodes are available. Each node runs one fit at a time. Add the site's partition/account flags before the script path.

```bash
sbatch --exclusive --array=0-4%1 "$bench/cluster.sbatch" multi --group fast
```

To finish the comparable baseline across all five seeds, run `single --resource-profile multi --group fast` without `--seed`, or submit it as one Slurm job.

```bash
sbatch --exclusive "$bench/cluster.sbatch" single --resource-profile multi --group fast
```

After inspecting those results, try the heavy group on one seed. `--workers` can restrict the selected worker counts while preserving the rest of the plan for later.

```bash
bash "$bench/run.sh" multi --group heavy --seed 0 --workers 32
```

Group selections share the same plan and output directory. Running `--group all` later reuses already recorded fits. To change the timeout, pass, for example, `--timeout-minutes 10` and use a new output root such as `--output "$WHYDRA_WORK/results-10m"`. The timeout is part of the experiment identity, so runs with different limits stay distinguishable. The layered launcher and Slurm session limits default to 72 hours and can also be configured. Container startup and shutdown grace can extend the measured end-to-end time beyond the per-fit limit.

### Define your own experiment groups

Copy `benchmarking/synthetic/cluster_layered/groups.json` to a writable configuration file and edit its named groups. Each group can select `pairs`, `workers`, `seeds` and `datasets`. For example, this file selects PC from two libraries for two graph seeds.

```json
{
  "schema_version": 1,
  "groups": {
    "pc_pilot": {
      "pairs": [["whydra", "PC"], ["pgmpy", "PC"]],
      "workers": [32, 16],
      "seeds": [0, 1],
      "datasets": ["topology_layered_n100_seed*"]
    }
  }
}
```

```bash
bash "$bench/run.sh" multi --seed 0 --groups-file /path/to/groups.json --group pc_pilot --dry-run
```

The layered launcher uses the five frozen 100-node inputs. Other graph families or sizes use the generic runner with their own recipe and input manifest. The same group selectors and timeout override apply.

```bash
"$WHYDRA_WORK/venvs/core/bin/python" benchmarking/synthetic/run.py \
  --config /path/to/experiment.json --data /path/to/datasets --runtime docker \
  --groups-file /path/to/groups.json --group pc_pilot --timeout-minutes 30 --dry-run
```

For execution, supply `--image` and `--output` and omit `--dry-run`. Historical recipes retain their explicitly recorded limits. The generic runner's override sets the new limit for a chosen run.

### Collect the metrics

The evaluator uses the pinned `whydra-benchmark-metrics` package. It reads saved records and input graphs, calculates each applicable metric independently, and caches graph scores. Evaluation takes place outside the discovery timers. It covers structural counts and scores, ancestry errors, Ancestor-AID, SID or SID bounds, PAG GAC errors, timings, PSS/RSS, worker/size scaling, reliability and summaries with mean, median, SD, quartiles, IQR and 95% bootstrap intervals. [Metric definitions](https://github.com/Causal-Fin-AI/whydra-benchmark-metrics)

Start with the inexpensive structural and resource calculations. Pass the actual run directories containing `manifest.json`. The example collects the comparable baseline and seed 0, and more seed directories can follow `--runs`.

```bash
bash "$bench/run.sh" metrics \
  --runs "$WHYDRA_OUTPUT/single-32cpu" "$WHYDRA_OUTPUT/multi/seed0" \
  --data "$WHYDRA_WORK/datasets" --output "$WHYDRA_WORK/metrics" --metrics structural
```

For the full pass, use the already-prepared worker image for independent PAG validation. The image must be installed in the local Docker daemon. The launcher loads it automatically on nodes used for discovery. On another scoring node, load `$WHYDRA_WORK/worker.tar.gz` with `docker image load --input` first.

```bash
bash "$bench/run.sh" metrics \
  --runs "$WHYDRA_OUTPUT/single-32cpu" "$WHYDRA_OUTPUT/multi/seed0" \
  --data "$WHYDRA_WORK/datasets" --output "$WHYDRA_WORK/metrics" \
  --metrics all --pag-image "$(cat "$WHYDRA_WORK/worker.id")"
```

For a site-provided image, pass its immutable ID to `--pag-image`. `--metric-timeout-seconds 60` is the separate default budget for each expensive calculation. `--max-orientations 100000` and `--max-path-visits 100000` bound exact enumeration and path search. These limits are configurable. The CPU study records accelerator memory as not applicable.

You can also supply `--pag-python /path/to/tetrad/bin/python` from a host-installed pinned Tetrad environment with Java 21. Both options enable independent checks of the reference against the full generating DAG and of the predicted PAG, allowing GAC to run even when exact PAG ancestry exceeds its enumeration budget. The chosen runtime must be accessible on the machine doing the scoring. An exceeded budget remains an explicit missing value with its reason. Exact PAG ancestry exceeded the default enumeration budget on all 30 archived reference graphs. [Recorded metric audit](https://github.com/Causal-Fin-AI/whydra-benchmark-metrics/blob/05bb84d7bebb233bcbc9695520c6671a4bc6128a/AUDIT.md)

The collector writes `metrics.csv`, `scaling.csv` and `metrics.json`. JSON includes per-attempt audit results, calculation statuses, source/input hashes, reliability, descriptive summaries of all computed quality values, validated quality summaries and paired scaling summaries. An unaudited result remains pending. An undefined ratio or missing score stays empty. Summary units are independent input graphs, with technical repeats combined first. Bootstrap intervals need at least three defined graph-level values.

Worker ratios require the same input, library, algorithm, repeat seed, parameters, limits, code, runtime and hardware. Size ratios additionally fix the generator settings except graph size and compare adjacent available sizes. Ratios retain graph-validity flags. An old one-worker baseline measured on different hardware stays visible as measurements and cannot provide a controlled worker-speedup denominator.

### Prioritize work on a small cluster

Run fast layered settings on seed 0, inspect errors and metrics, then finish the fast settings on the other seeds. Try heavy settings on one seed before extending them. For broader studies, start with smaller graphs, then layered and blocks/ER, followed by scale-free and copying. Recheck a seed when increasing graph size. The fast designation at 100 nodes does not predict performance at 500 nodes.

| Archived 100-node family | Attempts | Timeouts at 600 seconds | Total observed wall minutes |
| --- | ---: | ---: | ---: |
| Layered | 110 | 20 | 218.86 |
| Blocks | 110 | 20 | 246.62 |
| ER | 110 | 20 | 250.24 |
| Scale-free | 110 | 27 | 341.96 |
| Copying | 110 | 110 | 1100.90 |

The 20 heavy layered fits consumed about 200 of the 219 minutes. These are measurements from the earlier one-worker machines. They establish the initial execution order. At the new 30-minute cap, all heavy multiprocessing fits have a worst-case budget of 70 node-hours plus overhead, and the complete multiprocessing matrix has a 332.5 node-hour ceiling. Actual elapsed time depends on completions and available nodes. [Recorded attempts](studies/2026-11-classical-cpu/data/stage1/all-settings.csv)

### Check progress and resume

`progress.json` distinguishes completion of the selected group from completion of the whole study. Multiprocessing results are in `multi/seed0/` through `multi/seed4/`, the comparable baseline in `single-32cpu/`, and the small-machine baseline in `single/`. Each `settings/` tree keeps records, logs, process samples and returned graphs.

After an interruption, rerun with the same checkout, image, inputs, limits and output root. The launcher reuses finished attempts, including errors and timeouts. To resume seed 3 on Slurm, use `--array=3`. Confirm an old worker container has exited before moving a forcibly stopped job to another node. The metrics collector includes archived retries and reports unfinished attempts when startup files exist without a final record.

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

[Open a study issue](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/issues/new?template=benchmark-study.yml), then add the recipe, versions and results under a new dated folder in [the study index](studies/README.md). This keeps later measurements alongside the historical baseline. Store generated datasets, logs, figure PDFs and other large artifacts outside Git; link published artifacts from the corresponding study.

## Origin

The runner was extracted from [whydra-experiments at the revision used for the study](https://github.com/Causal-Fin-AI/whydra-experiments/tree/a6b81054e3d8e451c86db2aa305035bb266b7488/benchmarking/synthetic). The baseline used [Whydra at fc387a37](https://github.com/Causal-Fin-AI/Whydra/commit/fc387a37ab52e4fa658ebc310bd97c5c73f64231). The two repositories now have independent Git histories.
