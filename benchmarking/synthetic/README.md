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
