# Local check of the demo figures, 16 November 2026

We ran the same 22 fits twice on six archived datasets with 10,000 observations each, one fit at a time. All 44 fits returned their original structurally valid graphs. Whydra finished sooner end to end in 11 of 11 comparisons on the first replay and 10 of 11 on the second. At 100 nodes it finished sooner and used less sampled process-tree PSS on every pair in both replays.

## Same inputs, two machines

The ratios below divide the peer's measurement by Whydra's on the same dataset and worker count. A value of 2 means the peer took twice as long or used twice the memory. Rows with several inputs report the median of their paired ratios. The paper column uses precisely the selected inputs. The local column gives the first replay.

| Figure and comparison | Pairs | End-to-end, paper | End-to-end, local | Peak PSS, paper | Peak PSS, local |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 · 100-node PC, causal-learn, one worker | 3 | 12.95× | 7.91× | 2.33× | 3.96× |
| 1 · 100-node RFCI, pcalg, one worker | 3 | 2.00× | 4.96× | 1.88× | 1.52× |
| 2 · 10-node PC, causal-learn, one worker | 1 | 11.23× | 3.47× | — | — |
| 2 · 20-node PC, causal-learn, one worker | 1 | 7.30× | 3.95× | — | — |
| 2 · 10-node PC, Andrey, eight workers | 1 | 2.99× | 1.97× | — | — |
| 2 · 20-node PC, Andrey, eight workers | 1 | 1.49× | 1.32× | — | — |
| 2 · 10-node RFCI, pcalg, eight workers | 1 | 1.50× | 1.49× | — | — |

The 20-node Andrey PC and 10-node pcalg RFCI comparisons at eight workers differed by about half a second locally, close to the worker monitor's polling interval. For the three 100-node RFCI inputs the median **search-only** ratio for pcalg was 0.39× on the original machine and 9.70× locally. That ordering reversed on all three. The paper plots the entire worker run.

## What changed on the second replay

We tested the documented launcher from a clean checkout, using the packaged inputs and the same Docker image. Andrey PC on the 20-node graph at eight workers changed order. Whydra finished about 0.50 s sooner on the first replay and 1.54 s later on the second (3.57 s for Whydra and 2.03 s for Andrey). Whydra finished sooner in the other ten pairs both times.

At 100 nodes the median end-to-end ratios on the second replay were 7.85× for causal-learn PC and 4.96× for pcalg RFCI. The memory ratios were 3.88× and 1.65×. The pcalg RFCI search-only reversal also repeated. The [second replay measurements](second-run.json) contain both libraries’ times, memory and graph hashes for every pair.

## How we selected settings

For Figure 1, we took the first three dataset IDs in lexicographic order among the identical-valid PC pairs with causal-learn and the first three among the identical-valid RFCI pairs with pcalg. PC selected block seed 1 and Erdős–Rényi seeds 1 and 2. RFCI selected block seed 2 and the same two Erdős–Rényi inputs. For Figure 2 we used both one-worker PC/causal-learn pairs and all three identical-valid eight-worker pairs in the original 8-vCPU band. The last three were chosen after the one-worker check and before running any eight-worker fits. The [five recipes](../../design/reviewer/) list the exact settings.

The hardware was an Apple M5 Max running the archived Linux AMD64 image through Docker Desktop emulation. Eight logical CPUs were exposed to the container. The runner measured 8,317,202,432 bytes of effective RAM and applied a 6,653,761,945-byte worker-group limit. The first replay’s 22 worker intervals totaled 73.3 seconds. Each replay timed each setting once. This check covers six inputs through 100 nodes and worker counts of one and eight. It gives no fresh measurement of the 500-node pcalg lead in Figure 2.

- [First replay measurements](replay-evidence.csv) include worker time, fit time, peak PSS, graph hashes and the original value for each fit.
- [First replay runtime receipt](runtime-evidence.json) records the image, source pins, CPU allocation, measured memory cap, recipe checksums, environment fingerprints and monitor status.
