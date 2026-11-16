# Whydra Classical Benchmarks

CPU benchmarks of Whydra and other libraries for classical causal discovery. This repository keeps the runner, study designs and measurements together so a later Whydra release can be compared with a recorded baseline.

## Verify the demo-paper figures

From the repository root, select the edition used in the paper and run its numerical check.

```sh
git switch --detach demo-cpu-review-v1
python3 review.py
```

The check uses the Python standard library and reads only the three small archived tables. It verifies file checksums, joins runs on matching inputs and worker counts, and compares all 21 printed time and memory ratios with the paper. `python3 review.py --json` gives per-row ratios, coverage counts and the graph sizes without a match. An agent can use this output to summarize the figures and identify close timings.

For a fresh run, [replay the small selection of measured fits](studies/2026-11-classical-cpu/REVIEW.md). On an Apple M5 Max the [two local replays](studies/2026-11-classical-cpu/data/local-replay/) reproduced all 22 graph hashes each time. Whydra finished sooner in 11 of 11 pairs on the first replay and 10 of 11 on the second. The 20-node Andrey PC result changed between replays. For the three selected 100-node RFCI inputs, the search-only ranking also differed from the cloud result.

The [reviewer release](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/demo-cpu-review-v1) includes the plots, LaTeX source, a quick input pack and the six original mixed inputs. Repository read access suffices for the numerical check. Building the pinned runtime from source also requires read access to Whydra and SCMGen.

## November 2026 study

The [first study](studies/2026-11-classical-cpu/) benchmarks PC, RAI, FCI, CFCI, RFCI, GFCI and FCI+. At 100 nodes, it compares one-worker runs across five SCMGen graph families. At 500 nodes, it measures how five layered graphs scale from 8 to 32 requested workers. The study records failed fits and timeouts alongside successful returns.

- [Download the original paper edition and the 30 frozen datasets](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/classical-cpu-2026-11).
- [Inspect the measurements](studies/2026-11-classical-cpu/data/) or [read the LaTeX source](studies/2026-11-classical-cpu/classical-results.tex).

To rebuild the two demo-paper figures from the recorded measurements, start at the repository root with Python 3, Matplotlib and the Linux Libertine font installed.

```sh
cd studies/2026-11-classical-cpu
python3 reproduce/figures.py
```

This uses the checked-in measurements and runs locally. To rerun fits, see the [runner setup and smoke run](benchmarking/synthetic/README.md). The pinned Whydra and SCMGen source archives require access to those repositories; rebuilding the figures does not.

## Track a new experiment

[Open a study issue](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/issues/new?template=benchmark-study.yml), then add the recipe, versions and results under a new dated folder in [the study index](studies/README.md). This keeps later measurements alongside the historical baseline. Store generated datasets, logs, figure PDFs and other large artifacts outside Git; link published artifacts from the corresponding study.

## Origin

The runner was extracted from [whydra-experiments at the revision used for the study](https://github.com/Causal-Fin-AI/whydra-experiments/tree/a6b81054e3d8e451c86db2aa305035bb266b7488/benchmarking/synthetic). The baseline used [Whydra at fc387a37](https://github.com/Causal-Fin-AI/Whydra/commit/fc387a37ab52e4fa658ebc310bd97c5c73f64231). The two repositories now have independent Git histories.
