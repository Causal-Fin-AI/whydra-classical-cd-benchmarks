# Check the combined classical CPU figure

From the paper checkout, run the numerical check. It takes less than a second here and needs only Python 3.

```sh
python3 review.py
```

For a reviewing agent, ask “Run `python3 review.py --json` from this checkout. For each study, report how many pairs qualified and which library finished sooner. Mention exclusions and close timings.” The script checks the three archived CSV checksums, recomputes each printed ratio and sample count, and exits with an error if any value differs.

| Study | What the records show |
| --- | --- |
| Single worker · Five seeds per graph family, 100 nodes, one worker | 47 peer–Whydra pairs on 15 of 25 inputs returned identical, structurally valid graphs. Whydra finished sooner and used less sampled peak process-tree memory in all 47. |
| Worker sweep, one seed per graph size | Of 333 planned pairs, 90 passed the validity and worker-reference checks. In 28 of those pairs the peer and Whydra returned the same graph. Whydra finished sooner in 25, including three margins of 0.5 s or less. pcalg RFCI finished sooner at all three worker counts on the 500-node input. At 50 and 100 nodes, no pair passed both checks and returned identical graphs. |

The time ratio divides the peer’s end-to-end time by Whydra’s on the same input and machine. A ratio of 2 means the peer took twice as long. The left-hand bars give median ratios across matched graphs. The heatmaps on the right show 48 comparisons. The nine columns are Whydra worker counts. Parallel peers use the same count. Starred causal-learn PC/FCI and pcalg FCI+ rows reuse their one-worker baseline, adding 45 candidate comparisons, of which 20 qualify. Whydra finishes sooner in 45 displayed cells and uses less peak memory in 36. White gaps mark worker counts outside the band tested at that size. The JSON `heatmap` field lists each peer's worker count, the reused baselines and independently verified `coverage_by_size`.

All six sizes have archived attempts. The figure now includes a six-size coverage header and explicit zero-match entries at 50 and 100 nodes. Ratios require identical valid outputs. At 50 nodes, 24 pairs returned valid but different graphs, and 66 contained a rejected output or timeout. At 100 nodes, all 36 pairs contained a rejected output or timeout. This is the early seed-zero 100-node input. The left-hand bars use the separate five-seed study.

| Nodes | Attempts | Valid outputs | Rejected outputs | Timeouts | Ratios shown / available comparisons |
| --- | --- | --- | --- | --- | --- |
| 10 | 150 | 101 | 49 | 0 | 30 / 90 |
| 20 | 150 | 51 | 81 | 18 | 12 / 90 |
| 50 | 150 | 57 | 69 | 24 | 0 / 90 |
| 100 | 72 | 9 | 48 | 15 | 0 / 36 |
| 200 | 72 | 15 | 24 | 33 | 3 / 36 |
| 500 | 72 | 12 | 30 | 30 | 3 / 36 |

Rejected outputs combine rejections during the run and the later structural audit. An available comparison pairs two archived attempts. Reused one-worker baselines increase the number of comparisons without adding attempts.

## Run actual fits locally

The quick replay runs 22 fits sequentially on six frozen datasets. It covers PC and RFCI at 10, 20 and 100 nodes with one or eight requested workers. It checks each returned graph against the archived output and prints median peer/Whydra ratios for time and memory, plus a count of end-to-end wins. The JSON report includes both libraries’ individual measurements. [See both local replays and the selection rule](data/local-replay/).

From the repository root, with the original Docker image already installed and GitHub CLI authenticated for this repository, run the following command. Give Docker at least eight logical CPUs. We tested on a Mac with about 8 GB available to its Linux VM using Linux AMD64 emulation. The six inputs download once per invocation (73 MiB). The 22 timed worker calls took about 73 seconds here, plus download and setup.

```sh
python3 studies/2026-11-classical-cpu/reproduce/replay.py --output work/reviewer-run
```

The output directory must be new. To use a previously downloaded input archive, add `--inputs /path/to/whydra-reviewer-inputs.tar.gz`. The launcher verifies the archive and every input, then starts an offline container. Use `--plan` to inspect the settings. For structured results, run the checker on the output directory.

```sh
python3 studies/2026-11-classical-cpu/reproduce/summarize_replay.py work/reviewer-run --json
```

If you need to build the image, install Docker, GitHub CLI and uv. The source build needs read access to the pinned Whydra and SCMGen repositories and an internet connection. Run the build from the repository root.

```sh
sh benchmarking/synthetic/env/build.sh whydra-classical:local
image_id=$(docker image inspect --format '{{.Id}}' whydra-classical:local)
python3 studies/2026-11-classical-cpu/reproduce/replay.py --image "$image_id" --output work/reviewer-run
```

The [earlier two-figure release](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/demo-cpu-review-v1) includes the two figures, TeX files, the quick input archive and the six original mixed inputs. The [original study release](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/classical-cpu-2026-11) contains all five 100-node input packs. To redraw the combined figure PDF from the CSVs, see the [study instructions](README.md#reproduce-the-demo-paper).
