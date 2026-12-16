# Running a classical causal discovery experiment

For both paper tables, start with the [ICDE demo results](../../README.md#icde-demo-results). The runner below uses saved observations to measure new fits.

## Rerun a Table II cell

This example reruns **Whydra PC at 10 nodes with two workers**. Table II displays **0.541 s** for this setting. New timings depend on the machine.

Extract the [CPU results ZIP](https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks/releases/download/riki-rai-v021-tables-2-4-2026-12-08/whydra-riki-comparison-results-2026-12-08.zip) so that `$HOME/icde-cpu/comparison/` exists. From the repository root on Linux x86-64 with two available CPUs, Docker, uv 0.12.1, Git, GitHub CLI and a C++ toolchain, prepare the Whydra 0.2.0 worker.

```sh
bench=benchmarking/synthetic
work="$(mktemp -d)"
image=whydra-classical:local
sh "$bench/env/build.sh" "$image"
uv run --no-project --python 3.12.12 "$bench/env/install.py" \
    --assets "$bench/vendor" --prefix "$work/venvs" --only core
```

The five fits completed in the initial 30-minute phase. This recipe uses the settings from `comparison/30m/manifest.json`, including the two-worker limit and seeds 0–4.

```sh
cat > "$work/pc.json" <<'JSON'
{
  "datasets": ["scaling_mixed_n10_seed0"], "jobs": [2], "repeat_seeds": [0, 1, 2, 3, 4],
  "capture_native_graph": true,
  "libraries": {"whydra": {"algorithms": ["PC"],
    "parameters": {"ci_test": "fisherz", "alpha": 0.05, "max_cond_vars": null}}},
  "limits": {"cpu_budget": 2, "timeout_seconds": 1800, "memory_bytes": 54760833024,
    "minimum_available_ram_bytes": 2147483648, "minimum_disk_free_bytes": 5368709120,
    "sample_seconds": 0.5, "pids": 2048}
}
JSON
"$work/venvs/core/bin/python" "$bench/run.py" --config "$work/pc.json" \
    --data "$HOME/icde-cpu/comparison/inputs/frozen/datasets" \
    --runtime docker --image "$image" --output "$work/fits"
```

Append `--dry-run` to the last command to check the plan before launching. Expect five fits on one dataset with 10,000 rows. After the run, take the median of `result.wall_seconds` across the five `$work/fits/settings/*/record.json` files.

## Optional launch examples

For layered graphs, selectable experiment groups and metric collection, use the [Docker and Slurm guide](../../README.md#run-selected-experiments-and-collect-metrics).

The runner reads a frozen dataset manifest and a JSON recipe listing algorithms, libraries, seeds, worker counts and resource limits. It starts one isolated fit at a time and writes a record for every attempt. A failed fit or timeout is recorded before the next setting starts.

## Run two PC fits locally

This example uses the same 10-node layered input for Whydra and causal-learn, one worker each, with 1,000 observations. It is a functionality check. The paper studies used 10,000 observations and separate recipes.

Use a Linux x86-64 machine with at least two available vCPUs, Docker, Git, GitHub CLI, uv 0.12.1 and a C++ toolchain for the host coordinator. The pinned SCMGen revision requires GitHub read access when fetching sources; Whydra v0.2.0 is public. Their code and the resulting worker image belong in local storage. To reproduce plots from the checked-in measurements, use the repository's study instructions; those do not require access to these sources.

Run from the checkout root. Set a separate workspace for the generated data and fits.

```sh
bench=benchmarking/synthetic
work="$(mktemp -d)"
image=whydra-classical:local
venvs="$work/venvs"
sh "$bench/env/build.sh" "$image"
uv run --no-project --python 3.12.12 "$bench/env/install.py" \
    --assets "$bench/vendor" --prefix "$venvs" --only core

sh "$bench/env/generate.sh" "$image" "$work/data" \
    --config /opt/benchmark/configs/local-smoke-data.json --suites topology
sh "$bench/env/generate.sh" "$image" "$work/data" --validate --replay
"$venvs/core/bin/python" "$bench/run.py" --data "$work/data" \
    --config "$bench/configs/local-smoke-run.json" --dry-run
"$venvs/core/bin/python" "$bench/run.py" --data "$work/data" \
    --config "$bench/configs/local-smoke-run.json" --runtime docker --image "$image" \
    --output "$work/fits"
```

The image builder fetches and verifies the pinned source archives in `vendor/`, then builds the worker from the local checkout. It runs Docker locally. The source revisions and archive digests are in `env/sources.json`, the package locks in `env/locks/`, and the R package sources in `env/r-sources.json`.

The dry run should list two planned fits. Inspect `$work/fits/progress.json` and `settings/*/record.json` for their actual statuses. The output directory also holds the run manifest, worker logs, sampled resources, estimated graphs when returned and reconstruction metrics when scored. To resume an interrupted run, pass the same inputs, output, image and recipe, adding `--resume`.

For native smoke testing with pinned environments and Java 21 installed, use `generate.py --config configs/local-smoke-data.json --suites topology --output DATA --pag-python VENVS/tetrad/bin/python` and run `run.py` with `--runtime native --venvs VENVS`. Invoke both scripts with the coordinator interpreter in `VENVS/core/bin/python`; paths in this native example are relative to this directory. The native smoke mode supports up to two workers and a fixed ceiling of 2 GiB per fit. The research recipes use Docker and a memory allowance of 80% of effective capacity.

## Optional five-size comparison

This [five-size recipe](configs/table-ii-cpu.json) schedules all 32 CPU library–algorithm rows in [the comparison sheet](https://docs.google.com/spreadsheets/d/1DzMJexUpM4_LWInx7O5qUIeppbF1-Cdqu1jCUmGkPno/edit?gid=0#gid=0). It uses the seed-zero mixed SCMGen graphs with 10, 50, 100, 250 and 500 variables, 10,000 observations, Fisher-Z at α = 0.05, and a 300-second timeout. The worker grid is 1, 2, 4, 8, 12, 16 and 32 where the library supports parallel search. Sequential methods run once per input. The sheet's bnlearn row uses the R package.

Build the full worker and install the core environment as above. On a host with 32 available logical CPUs, use fresh directories for the inputs and results.

```sh
sh "$bench/env/generate.sh" "$image" "$work/table-ii-data" \
    --suites scaling --sizes 10 50 100 250 500 --seeds 0
"$venvs/core/bin/python" "$bench/run.py" --config "$bench/configs/table-ii-cpu.json" \
    --data "$work/table-ii-data" --runtime docker --image "$image" --output "$work/table-ii-fits"
```

- **causality-lab** runs its sequential PC, RAI and FCI implementations.
- **ParallelPC** runs its stable PC, FCI and RFCI entry points at one worker and its parallel entry points at higher worker counts.
- **Tigramite** runs contemporaneous PC on independent observations at lag zero. The adapter supplies a Fisher-Z significance test through Tigramite's conditional-independence interface. A conflicting orientation (`x-x`) produces an `invalid_graph` result with its native output and fit time.

Read the saved fit times alongside the independent graph audit before using them in the sheet. See [metric collection](../../README.md#4-collect-and-read-results) for scoring a run.

## Define and preserve a run

Start with a copy of the two smoke configurations and give the generated data and results their own directories. The input recipe controls topology, size, sample count and graph seeds. The run recipe controls conditional-independence parameters, fit seeds, libraries, workers, limits and whether native outputs are retained. A run recipe's dataset patterns must match the case IDs in the generated manifest. Repeat `--config` to combine run recipes. The worker records the resolved resource limits and the coordinator records the source identity and input hashes.

`cloud/topology-plan.py` is the offline paper planner. It accepts a family pack containing `datasets/manifest.json`, `datasets.tar.gz` and a receipt with the family and both file hashes. Its `serial`, `pilot` and `remainder` phases write the job specification and `recipe-*.json` files consumed by `run.py`. It submits no jobs. In the paper design, seed 5 has an extra eight-worker reference for the intermediate worker counts on its second allocation.

```sh
"$venvs/core/bin/python" "$bench/archive_run.py" --study "$work/fits" --output "$work/smoke.tar.gz"
"$venvs/core/bin/python" "$bench/archive_run.py" --output "$work/smoke.tar.gz" --verify
"$venvs/core/bin/python" -m pytest -q "$bench/tests"
```

The generic report counts runner statuses. The paper figures use the study's post-run structural audit to distinguish a logged output from a structurally valid CPDAG or PAG. `configs/server80.json` identifies a historical input release used by compatibility checks; the 100/500-node study has its own recorded inputs and allocations.

## Choose experiment groups

Run the commands in this section from the repository root with `bench=benchmarking/synthetic/cluster_layered`.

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

### Prioritize work on a small cluster

Run fast layered settings on seed 0, inspect errors and metrics, then finish the fast settings on the other seeds. Try heavy settings on one seed before extending them. For broader studies, start with smaller graphs, then layered and blocks/ER, followed by scale-free and copying. Recheck a seed when increasing graph size. The fast designation at 100 nodes does not predict performance at 500 nodes.

| Archived 100-node family | Attempts | Timeouts at 600 seconds | Total observed wall minutes |
| --- | ---: | ---: | ---: |
| Layered | 110 | 20 | 218.86 |
| Blocks | 110 | 20 | 246.62 |
| ER | 110 | 20 | 250.24 |
| Scale-free | 110 | 27 | 341.96 |
| Copying | 110 | 110 | 1100.90 |

The 20 heavy layered fits consumed about 200 of the 219 minutes. These are measurements from the earlier one-worker machines. They establish the initial execution order. At the new 30-minute cap, all heavy multiprocessing fits have a worst-case budget of 70 node-hours plus overhead, and the complete multiprocessing matrix has a 332.5 node-hour ceiling. Actual elapsed time depends on completions and available nodes. [Recorded attempts](../../studies/2026-11-classical-cpu/data/stage1/all-settings.csv)

## Interpret collected metrics

The evaluator is [whydra-benchmark-metrics v0.3.0](https://github.com/Causal-Fin-AI/whydra-benchmark-metrics/tree/33b0cedae10ad0df168f867ac66d68d7a4f25108). Its 27 specification rows expand into the following individual scores. Graph scores and resource measurements appear in `metrics.csv`; scaling pairs appear in `scaling.csv`; reliability and summaries appear in `metrics.json`.

| Family | Outputs |
| --- | --- |
| Skeleton | TP, TN, FP, FN, precision, recall, F1, adjacency SHD |
| Orientations | Directed precision/recall/F1 for CPDAG; arrowhead and tail precision/recall/F1 for PAG; endpoint SHD |
| Causal quality | Exact ancestry errors, Ancestor-AID for CPDAG, scalar `sid_whydra`, canonical GAC errors for PAG |
| Cost | End-to-end wall time, fit time, peak process-tree PSS and RSS; accelerator memory is not applicable to this CPU study |
| Scaling | Worker speedup and PSS growth; time and PSS growth by problem size, from matched configurations |
| Reliability | Graph-return, timeout and validated-result rates over all started attempts |
| Summaries | Mean, median, sample SD, quartiles, IQR, coverage and optional 95% bootstrap intervals |

`sid_whydra` counts intervention-formula errors as one integer for all output classes. Its identification oracle is fixed by the task: `truth_cpdag.json` for fully observed data, `truth_pag.json` when `hidden_nodes` is nonempty. It is shared across algorithms, independently of the graph class they return. The collector verifies that oracle against the full generating DAG and records its file hash and validation separately. A missing or uncertified SID oracle leaves this score empty while other eligible scores remain available. Published SID remains under `sid` (including CPDAG bounds), with `sid_lower` and `sid_upper` in summaries; those bounds cannot substitute for `sid_whydra`.

Recollect saved fits with `--metrics all` after updating the evaluator. The source hashes select a new scoring cache automatically; old measured fit times are not rerun or relabelled as results from v0.2.0. Historical study tables retain their original versions.

For full metrics, the layered launcher uses the prepared worker image to run Tetrad. To select a different installed runtime, pass `--pag-image IMAGE` or `--pag-python /path/to/tetrad/bin/python` (pinned Tetrad with Java 21). Tetrad checks the reference PAG against the generating DAG and checks that the predicted PAG represents a valid, complete equivalence class under the benchmark's no-selection model. For a certified pair, the collector computes exact ancestry by testing compatible orientations around one source node at a time. [Method](https://proceedings.mlr.press/v202/wang23ag.html)

`--metric-timeout-seconds 60` is the separate default deadline for each expensive calculation. `--max-orientations 100000` limits the configurations considered and `--max-path-visits 100000` limits GAC path search. A calculation that exceeds a limit has an empty score and a reason in `metrics.csv`. The CPU study records accelerator memory as not applicable.

The collector writes `metrics.csv`, `scaling.csv` and `metrics.json`. JSON includes per-attempt audit results, calculation statuses, source/input hashes, reliability, descriptive summaries of all computed quality values, validated quality summaries and paired scaling summaries. An unaudited result remains pending. An undefined ratio or missing score stays empty. Summary units are independent input graphs, with technical repeats combined first. Bootstrap intervals need at least three defined graph-level values.

Worker ratios require the same input, library, algorithm, repeat seed, parameters, limits, code, runtime and hardware. Size ratios additionally fix the generator settings except graph size and compare adjacent available sizes. Ratios retain graph-validity flags. An old one-worker baseline measured on different hardware stays visible as measurements and cannot provide a controlled worker-speedup denominator.
