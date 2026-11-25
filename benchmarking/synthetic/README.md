# Running a classical causal discovery experiment

For selectable experiment groups, the 30-minute fit limit and the independent metrics collector, use the [repository launch guide](../../README.md#run-selected-experiments-and-collect-metrics).

The runner reads a frozen dataset manifest and a JSON recipe listing algorithms, libraries, seeds, worker counts and resource limits. It starts one isolated fit at a time and writes a record for every attempt. A failed fit or timeout is recorded before the next setting starts.

## Run two PC fits locally

This example uses the same 10-node layered input for Whydra and causal-learn, one worker each, with 1,000 observations. It is a functionality check. The paper studies used 10,000 observations and separate recipes.

Use a Linux x86-64 machine with at least two available vCPUs, Docker, Git, GitHub CLI, uv 0.12.1 and a C++ toolchain for the host coordinator. The pinned Whydra and SCMGen revisions require GitHub read access when fetching sources. Their code and the resulting worker image belong in local storage. To reproduce plots from the checked-in measurements, use the repository's study instructions; those do not require access to these sources.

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

`--metric-timeout-seconds 60` is the separate default budget for each expensive calculation. `--max-orientations 100000` and `--max-path-visits 100000` bound exact enumeration and path search. These limits are configurable. The CPU study records accelerator memory as not applicable.

You can also supply `--pag-python /path/to/tetrad/bin/python` from a host-installed pinned Tetrad environment with Java 21. Both options enable independent checks of the reference against the full generating DAG and of the predicted PAG, allowing GAC to run even when exact PAG ancestry exceeds its enumeration budget. The chosen runtime must be accessible on the machine doing the scoring. An exceeded budget remains an explicit missing value with its reason. Exact PAG ancestry exceeded the default enumeration budget on all 30 archived reference graphs. [Recorded metric audit](https://github.com/Causal-Fin-AI/whydra-benchmark-metrics/blob/05bb84d7bebb233bcbc9695520c6671a4bc6128a/AUDIT.md)

The collector writes `metrics.csv`, `scaling.csv` and `metrics.json`. JSON includes per-attempt audit results, calculation statuses, source/input hashes, reliability, descriptive summaries of all computed quality values, validated quality summaries and paired scaling summaries. An unaudited result remains pending. An undefined ratio or missing score stays empty. Summary units are independent input graphs, with technical repeats combined first. Bootstrap intervals need at least three defined graph-level values.

Worker ratios require the same input, library, algorithm, repeat seed, parameters, limits, code, runtime and hardware. Size ratios additionally fix the generator settings except graph size and compare adjacent available sizes. Ratios retain graph-validity flags. An old one-worker baseline measured on different hardware stays visible as measurements and cannot provide a controlled worker-speedup denominator.
