# Five-seed, 100-node layered benchmark

Each of the five frozen SCMGen layered graphs has 100 nodes and 10,000 observations. Each fit uses Fisher Z at α = 0.05, unrestricted conditioning depth and a configurable 30-minute timeout for new launches.

| Job | What runs | Attempts |
| --- | --- | ---: |
| `multi` | 19 parallel-capable library–algorithm settings at 32, 24, 16, 12, 8, 4 and 2 workers, in that order | 133 per seed, 665 total |
| `single` | All 22 settings at one worker on all five graphs | 110 total |

The root README contains the setup, launch and resume commands for both Slurm and prepared Docker instances. [Run the five-seed layered benchmark](../../README.md#run-selected-experiments-and-collect-metrics)

## Comparing worker counts

Each seed runs one fit at a time. Within each worker count, the runner tries historically faster settings first. The multiprocessing jobs cap each fit at 200 GiB and the baseline caps each fit at 12 GiB.

The single-worker job measures causal-learn PC and FCI and pcalg FCI+ once per graph. Use each of those timings as the comparison for that algorithm and seed at every Whydra worker count. For Whydra's own speedup, divide its one-worker time by its time at the chosen worker count for the same algorithm and graph. The previously completed single-worker baseline used a different machine. Record that hardware difference if you reuse it.
