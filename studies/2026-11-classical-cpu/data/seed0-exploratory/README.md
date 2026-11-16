# Exploratory seed-zero worker sweep

The first six jobs ran one 10,000-row SCMGen input at each of 10, 20, 50, 100, 200 and 500 nodes. Every graph and fit seed was zero. The three smaller jobs ran on 8-vCPU instances at 1, 2, 4, 8, 12 and 16 requested workers. The three larger jobs ran on 80-vCPU instances at 32, 64 and 128 workers. One machine served each input size. Each setting had a five-minute ceiling. Whydra was pinned to fc387a37ab52e4fa658ebc310bd97c5c73f64231 and whydra-experiments to 17139a819b1668b675f01495afdf06a080ed0abb.

`seed0-attempts.csv` contains every setting, joined by its unique identifier to the independent structural audit. The fit clock measures the algorithm call. The archived pilot report used `total_seconds`, the outer clock that includes setting-file preparation and writing the result. The revised paper uses the worker clock, `wall_seconds`, for all end-to-end comparisons in both studies. It includes worker preparation and startup, loading, the search, handling the output and cleanup. Both clocks exclude later accuracy scoring. An empty fit time indicates that no duration for a returned search was available. Recorded wall/total times still exist for stopped attempts. An empty graph hash indicates that no scored graph hash was retained. A structural pass means that the estimate satisfied the audited rules of the declared graph class. The `profile_id` is the runner's original parameter profile. Nine rows used the depth-five wrapper comparison. The `protocol_scientific_valid` flag records adapter/protocol eligibility. Each input was timed once per library, algorithm, profile and requested worker setting.

`seed0-primary-pairs.csv` links the 333 prespecified unrestricted and comparable algorithm/peer settings to the attempt table. The 215 pairs marked `both_fit_times` are the exact original resource comparison set. Both sides returned a timed search, including some rejected outputs. The 90 pairs marked `eligible_pair` passed the historical structural and within-library worker-reference screens. Peer and Whydra outputs may differ. Every row reuses one of six datasets, so these are setting counts and cannot be treated as independent graphs.

## Frozen observations

The [reviewer release](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/demo-cpu-review-v1) includes all six original mixed inputs in `whydra-seed0-mixed-inputs.tar.gz`. It contains the observations, input graphs, recipes, ground truth and a portable dataset manifest.

## Source and integrity

Input archive: `whydra-seed0-data-graphs-and-report.zip` (sha256 `6ffccdc57bfb39f3087598d9c11cd48c790f7cfb65e388fe117674ce6ed1cd84`). The following are exact archive member names and SHA-256 hashes.

- `whydra-seed0/results.csv` – `b5b07197f8e7f54af78f92b865945879a92d4004c2ca606b6546de7f2607e0cf`
- `whydra-seed0/analysis/paper-audit/all-666-settings.csv` – `221e3f0d0220452f128b512d990ce2c642c7ca79fa839af6a7ebbea1c16b6535`
- `whydra-seed0/analysis/paper-audit/primary-333-pairs-audited.csv` – `99c1ae698a0951533ffb83626518b19637a0bb5fd2c874f74437c997717e5e02`
- `whydra-seed0/analysis/paper-audit/matched-time-and-memory.csv` – `c4ce067368b77ebef93073f6f2bdd3d31e915704ce63a16f021acd9ac2b8b76c`

The extracted setting and pair files preserve source IDs and numeric strings. Generated SHA-256 hashes follow.

- `seed0-attempts.csv` – `40bf50e576d99130622669ae1209450731749de145327df60648e96479da8a0f`
- `seed0-primary-pairs.csv` – `b6c92863bade374fa14ef92f0982bc7c3c6fb3f1b123528882a58759972225e9`
