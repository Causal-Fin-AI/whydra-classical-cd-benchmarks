# Why the pilot and the five-seed results look different

Whydra's overall win count in the exploratory pilot was driven by small graphs. The later PC plot measured how much each library's own fit sped up on large graphs. The archived results support both findings.

## Which runs contributed to the pilot wins?

We kept all 333 planned peer comparisons. In 90 pairs, both outputs passed their structural checks and each matched the graph its library returned at its reference worker count. The two libraries could still produce different graphs. The reference was one worker on 8-vCPU machines and 32 workers on 80-vCPU machines.

| Nodes | Planned comparisons | Both outputs qualified | Whydra finished sooner | Identical valid outputs | Whydra faster on identical outputs |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 75 | 39 | 39 | 15 | 15 |
| 20 | 75 | 25 | 25 | 7 | 7 |
| 50 | 75 | 14 | 13 | 0 | — |
| 100 | 36 | 0 | — | 0 | — |
| 200 | 36 | 6 | 6 | 3 | 3 |
| 500 | 36 | 6 | 2 | 3 | 0 |

A worker count repeats the same graph. Eight of the 90 recorded worker-time differences were under 0.5 seconds, the polling interval. Six of those eight favored Whydra. The 100-node pilot used one mixed graph, distinct from the 25 inputs in the single-worker experiment.

## Compare the same clock, algorithm and worker count

Early reports used an outer clock, `total_seconds`, that also times coordinator setup and result-file writing. The revised figures consistently use `wall_seconds`, which covers worker preparation and startup through output handling and cleanup. In the early 500-node PC run with 32 workers, that choice changes the pcalg comparison. Whydra measured 21.10 seconds on the worker clock and 25.43 on the outer clock. pcalg measured 23.38 and 23.39. Both outputs failed structural checks. The records do not identify which outer step accounts for the difference.

| PC with 32 workers, worker clock | Whydra | pcalg | Tetrad | Andrey |
| --- | ---: | ---: | ---: | ---: |
| Early mixed graph, 80 vCPUs | 21.10 s | 23.38 s | 30.35 s | No returned fit time |
| Five later layered graphs, 32 vCPUs, median | 23.35 s | 45.91 s | 53.27 s | 12.86 s |

These are timings of returned searches, including structurally rejected outputs. On the later inputs Whydra finished PC sooner than pcalg and Tetrad on all five. Andrey finished sooner than Whydra on all five, including the three where their valid graphs were identical. Tetrad obtained the larger median fit speedup from eight to 32 workers (1.48× versus 1.14× for Whydra) while still taking longer at 32.

RFCI gives a comparison with identical valid graphs. At 32 workers the pilot favored pcalg over Whydra on its single graph (24.92 versus 29.77 seconds). The follow-up favored Whydra on four of five graphs (median times 38.22 seconds for Whydra and 49.71 for pcalg). pcalg's search alone was faster on all five.

## What the design establishes

Both series used Whydra at `fc387a37` and runtime image `sha256:ae65a456131523301dce1c794604960c534a3d93a56495acf1a56124bf993cbd`. The runner revisions were `17139a81` and `a6b81054`. The later runner preserved more diagnostic output on failed fits. Both used the same worker timer boundaries.

The early mixed 500-node graph (seed 0) had 1,000 edges, one connected component and a longest directed path of 28 edges. The five layered graphs (seeds 5–9) had 395–441 edges, 107–144 components and longest paths of three edges. The experiments shared only the 32-worker setting at 500 nodes. Both the workload and the hardware changed, so these measurements cannot attribute a difference to either factor alone or establish a software regression.

The paper compares peer times across the 28 pairs with identical valid outputs. The catalog also shows all 90 qualifying paired returns, Whydra's structural outcomes and settings where every planned peer qualified. A separate calculation of within-library scaling uses Whydra PC's own 1-worker or 32-worker time on the same machine. On 10, 20 and 50 nodes, going from one to 16 requested workers produced end-to-end speedups of 1.00×, 0.64× and 0.49×. On the 20-node graph the runner reported a serial backend at one, two and four requested workers. The supplement keeps the five-seed same-machine scaling curves, including Amdahl's model. Each of the five distinct layered inputs was timed at every worker count. This gives five within-graph measurements of scaling at 500 nodes. The pilot gives one.

Run `python3 reproduce/compare_studies.py .` in this study directory to print the counts, times, pair eligibility and within-library speedups from the archived CSVs. The [pilot data](data/seed0-exploratory/) and [later measurements](data/scaling-results/) retain timeouts and rejected outputs.
