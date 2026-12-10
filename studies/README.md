# Studies

| Study | Whydra revision | Design | Status |
| --- | --- | --- | --- |
| [ICDE demo CPU results](https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks/releases/tag/riki-rai-v021-tables-2-4-2026-12-08) | 0.2.0 and 0.2.1, with revisions recorded in the archive | Six mixed graph sizes from 10 to 500 nodes, five fit seeds per setting | Published December 8, 2026 |
| [Classical causal discovery on CPUs](2026-11-classical-cpu/) | `fc387a37` | 550 single-worker settings at 100 nodes and 475 parallel settings at 500 nodes | Complete |
| [Layered 100-node cluster benchmark](2026-11-layered-n100/) | `fc387a37` | Five seeds, one-worker baseline and seven multiprocessing settings | Baseline complete, sweep interrupted |

## Track another study

1. [Open a benchmark study issue](https://github.com/Causal-Fin-AI/whydra-classical-cd-benchmarks/issues/new?template=benchmark-study.yml) to record the question and planned comparison.
2. Add a dated folder such as `studies/YYYY-MM-short-name/` and link it here. Record the recipe, software revisions, dataset identity and seeds, machine configuration, worker counts and limits. For a version comparison, run both Whydra revisions on the same inputs and machine configuration.
3. After the run, commit the compact measurements and outcome counts in that folder. Publish generated datasets, raw logs, process traces, and rendered figures as release assets. Link the assets and their SHA-256 checksums from the study. Close the tracking issue with the outcome and the commit or release.
