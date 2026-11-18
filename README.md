# Whydra Classical Causal Discovery Benchmarks

CPU benchmarks of Whydra and other libraries for classical causal discovery. This repository keeps the runner, study designs and measurements together so a later Whydra release can be compared with a recorded baseline.

## Run the five-seed layered benchmark

Each of the five jobs processes one 100-node graph. It runs 19 library–algorithm settings at 32, 24, 16, 12, 8, 4 and 2 workers, in that order. That is 133 fits per seed and 665 total, with a 20-minute timeout per fit. Each job needs a Linux x86-64 node with a local Docker daemon, 32 logical CPUs and a memory allocation of at least 250 GiB.

Clone the repository and run the following commands from its root.

```bash
git clone https://github.com/Causal-Fin-AI/whydra-classical-benchmarks.git
cd whydra-classical-benchmarks
bench=benchmarking/synthetic/cluster_layered
```

### Set up the inputs and runtime

Choose one of the following setups.

**On a prepared instance**, point these settings at your site's installation. The coordinator Python needs the packages in `benchmarking/synthetic/env/locks/core.txt`. Use the same benchmark Docker image on each node. Extract the input archive and set `WHYDRA_DATA` to the extracted `datasets/` directory containing `manifest.json`. [Download the five graphs](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/download/classical-cpu-2026-11/classical-100-layered-inputs.tar.gz)

```bash
export WHYDRA_PYTHON=/opt/whydra/venvs/core/bin/python
export WHYDRA_IMAGE=whydra-layered:cluster
export WHYDRA_DATA=/mnt/whydra/datasets
export WHYDRA_OUTPUT=/mnt/whydra/results
```

**For a fresh installation**, run the following once on an internet-connected Linux x86-64 host with Docker, Git, uv 0.12.1, a C++ compiler and GitHub CLI authenticated for this repository, Whydra and SCMGen. This command downloads the graphs, installs Python and prepares the worker image. On Slurm, put the checkout and work directory on shared storage mounted at the same absolute paths on every node.

```bash
export WHYDRA_WORK="$HOME/whydra-layered-work"
bash "$bench/prepare.sh" "$WHYDRA_WORK"
```

The fresh installation uses `$WHYDRA_WORK` for the data, image and results. If you already have the original benchmark `image.tar.gz`, pass its path as the second argument to `prepare.sh`.

### Launch the sweep

First, check the inputs and plan for one seed. The dry run should report `"experiments": 133`.

```bash
bash "$bench/run.sh" multi --seed 0 --dry-run
```

Launch through Slurm or directly on the instances.

**With Slurm**, submit this array once from the repository root. Each seed receives its own node. Up to five can run at once as nodes become available. The checkout, inputs, coordinator Python and results directory must be accessible on each node. Add your site's partition or account flags before the script path if required.

```bash
sbatch --exclusive --array=0-4 "$bench/cluster.sbatch" multi
```

**For direct launch**, run this command on each of five prepared instances. Change `0` to a different seed on each instance, using seeds 0 through 4.

```bash
bash "$bench/run.sh" multi --seed 0
```

The **one-worker baseline** already covers all five graphs. To repeat its 110 fits on your hardware, run `bash "$bench/run.sh" single` once, or submit `sbatch --cpus-per-task=1 --mem=16G "$bench/cluster.sbatch" single` once.

### Check progress and resume

Look under `$WHYDRA_OUTPUT`, or `$WHYDRA_WORK/results` with the fresh installation. Each `multi/seed0/` through `multi/seed4/` directory contains a `progress.json` with counts by status and a `settings/` tree with fit records, logs, resource samples and returned graphs. Baseline results go in `single/`. Keep this output on persistent storage outside the checkout.

After an interruption, rerun the same command with the same checkout, image, inputs and output path. The launcher skips recorded attempts, including failures and timeouts. To resume just seed 3 on Slurm, use `--array=3`. If a job was forcibly killed, confirm its old worker container has exited before resuming on another node.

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
