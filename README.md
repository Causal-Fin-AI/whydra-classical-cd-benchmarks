# Whydra Classical Benchmarks

CPU benchmarks of Whydra and other libraries for classical causal discovery. This repository keeps the runner, study designs and measurements together so a later Whydra release can be compared with a recorded baseline.

## Run the five-seed layered benchmark

Run the 100-node multiprocessing sweep directly on prepared Docker instances or submit five Slurm jobs, one per graph. The study guide also covers the one-worker baseline, input data and resuming interrupted jobs. [Setup and launch commands](studies/2026-11-layered-n100/)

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
