# Studies

| Study | Whydra revision | Design | Status |
| --- | --- | --- | --- |
| [Classical causal discovery on CPUs](2026-11-classical-cpu/) | `fc387a37` | 550 single-worker settings at 100 nodes and 475 parallel settings at 500 nodes | Complete |
| [Layered 100-node cluster benchmark](2026-11-layered-n100/) | `fc387a37` | Five seeds, one-worker baseline and seven multiprocessing settings | Baseline complete, sweep interrupted |

## Track another study

1. [Open a benchmark study issue](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/issues/new?template=benchmark-study.yml) to record the question and planned comparison.
2. Add a dated folder such as `studies/YYYY-MM-short-name/` and link it here. Record the recipe, software revisions, dataset identity and seeds, machine configuration, worker counts and limits. For a version comparison, run both Whydra revisions on the same inputs and machine configuration.
3. After the run, commit the compact measurements and outcome counts in that folder. Link larger inputs and outputs by checksum and artifact location. Close the tracking issue with the result and its commit or release.
