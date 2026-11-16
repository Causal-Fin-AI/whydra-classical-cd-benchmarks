# Classical CPU benchmark, November 2026

The study compared seven causal discovery algorithms on CPU using frozen linear Gaussian SCMGen datasets with 10,000 observations and no hidden variables. The first stage compared graph families and single-worker costs. The second stage measured scaling on new graphs from the selected family.

| Study | Inputs | Settings | Time limit | Structurally valid | Returned but rejected | Fit error | Timeout |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Single worker | 5 graph families × 5 seeds, 100 nodes | 550 | 600 s | 180 | 156 | 17 | 197 |
| Parallel | 5 new layered graphs, 500 nodes | 475 | 300 s | 145 | 55 | 15 | 260 |

The [demo paper section](classical-results.tex) covers the 100-node single-worker study and the [six-graph, seed-zero worker experiment](data/seed0-exploratory/). The left panels summarize time and memory across matched 100-node inputs. The right panels show time and peak memory at each Whydra worker count in the seed-zero experiment. Starred rows reuse a peer measured at one worker. Every colored cell comes from a pair with identical valid outputs and two successful worker-reference checks.

[Reviewer quick start and local replay instructions](REVIEW.md)

## Reproduce the demo paper

The combined figure uses Arial. Install its regular and bold faces, or set `WHYDRA_FIGURE_FONT_DIR` to the directory containing them. From this directory, redraw the vector PDF with Python 3 and Matplotlib, then compile the preview.

```sh
python3 reproduce/figures.py
latexmk -pdf main.tex
```

For an existing Overleaf ACM paper, put `classical-results.tex` in the project root and `classical-cpu-time-memory.pdf` in `figures/classic_causal_discovery_scmgen/`. Add `\input{classical-results}` where the section belongs. The figure spans both columns. Its 12 single-worker medians and 96 worker-cell ratios can be checked with `python3 review.py --json` from the repository root.

## Other archived analyses

The five-seed 500-node study, its [scaling analysis](scaling-supplement.tex), the [cross-study timing check](clock-and-workload-check.md), and the earlier [figure catalog](figure-catalog.tex) are available here as research records. To regenerate the archive views, use:

```sh
python3 reproduce/plot_scaling.py data/scaling-results/attempts.csv figures/S1-500-node-scaling.pdf
python3 reproduce/plot_pilot_catalog.py data/seed0-exploratory figures
python3 reproduce/plot_rank.py data/seed0-exploratory figures/option-d-first-place.pdf
latexmk -pdf scaling-supplement.tex
latexmk -pdf figure-catalog.tex
```

The [original four-figure edition and frozen inputs](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/classical-cpu-2026-11) remain available.

## Measurements

- [Early worker sweep](data/seed0-exploratory/) contains all 666 attempts and all 333 planned peer comparisons. To check the counts and the like-for-like timing comparisons, run `python3 reproduce/compare_studies.py .` from this directory.

- [Single-worker attempts](data/stage1/all-settings.csv) contains all 550 fits. The 22 library–algorithm combinations span Whydra, causal-learn, pgmpy, gCastle, pcalg, Tetrad via py-tetrad, bnlearn (R) and Andrey.
- [Parallel attempts](data/scaling-results/attempts.csv) contains 494 physical measurements of 475 distinct settings. Select rows with `primary=True` to count settings. To reconstruct speedups, first find the eight-worker baseline on the same graph, library and allocation, including the 19 extra references for seed 5. The `job` column assigns anonymous allocation IDs. The supplemental scaling ratio is eight-worker fit time divided by fit time at the requested worker count.
- [Single-worker peer comparisons](data/comparison-counts.csv) contains counts and medians for each of 15 peer comparisons under each of two filters. `identical_valid` requires identical graph hashes and two structural passes. `all_paired_returns` includes all returned graphs, including structurally rejected ones. An empty median means no pair qualified.
- Fit time covers the algorithm call. Wall time includes fresh-worker startup, library and data loading, output and cleanup. Sampled process-tree peak PSS is in bytes and apportions shared pages across the worker and children. Resource sampling was nominally every 0.5 seconds. Structural validity checks graph class; adjacency and endpoint SHD compare an output with the generating reference.

## Frozen design and runtime

[Input checksums](design/input-checksums.json) lists the 30 graph IDs, seeds, four independent RNG streams, structural descriptors and seven scientific-file SHA-256 hashes per graph. The [generator configurations](design/inputs/) are the original five serial packs and the 500-node layered pack. All fit seeds were zero. The serial input seeds were 0 through 4. The [selection protocol](design/selection-protocol.md) ranked the five families using the 19 configurations eligible for both stages; layered won. The prospective parallel seeds were 5 through 9.

The [fit recipes](design/recipes/) are the unmodified inputs from all 11 allocations, covering libraries, algorithms, dataset IDs, order, worker counts, seed, cutoffs and the 80% RAM policy. The first stage used one worker on four-vCPU jobs. The 500-node jobs used 32 vCPUs (16 physical cores), with workers 8, 12, 16, 24 and 32. For seed 5, the pilot ran 8 and 32; the continuation repeated 8 and ran 12, 16 and 24. causal-learn PC/FCI and pcalg FCI+ were single-worker comparisons only.

[Provenance](design/provenance.json) records runner and Whydra revisions, input and result archive hashes for each allocation, the cloud image, generator dependencies and peer pins. All 11 archives record the same Whydra revision (`fc387a37`) and runner revision (`a6b81054`). The same cloud image and shared library-environment fingerprints were used across stages; the parallel roster omitted the causal-learn environment. Whydra’s native Fisher module was active.

## Download and verify the frozen input graphs

The [study release](https://github.com/Causal-Fin-AI/whydra-classical-benchmarks/releases/tag/classical-cpu-2026-11) includes the original observations and ground-truth graphs. You can reuse them without access to SCMGen. Each archive contains one `datasets/` directory with `manifest.json` and five case directories below `cases/`.

| Nodes | Input archives |
| ---: | --- |
| 100 | `classical-100-blocks-inputs.tar.gz`, `classical-100-copying-inputs.tar.gz`, `classical-100-er-inputs.tar.gz`, `classical-100-layered-inputs.tar.gz`, `classical-100-scale-free-inputs.tar.gz` |
| 500 | `classical-500-layered-inputs.tar.gz` |

From the repository root, set `WORK` to an external, absolute output directory. This downloads the six packs and their release checksums, then extracts each into its own directory.

```sh
STUDY=studies/2026-11-classical-cpu
: "${WORK:?Set an absolute output directory}"
(
  set -e
  mkdir -p "$WORK/packs"
  gh release download classical-cpu-2026-11 --repo Causal-Fin-AI/whydra-classical-benchmarks \
    --pattern 'classical-*-inputs.tar.gz' --pattern SHA256SUMS.txt --dir "$WORK/packs"
  (cd "$WORK/packs" && awk '/-inputs[.]tar[.]gz$/ {print}' SHA256SUMS.txt | shasum -a 256 -c -)
  for name in 100-blocks 100-copying 100-er 100-layered 100-scale-free 500-layered; do
    mkdir -p "$WORK/$name"
    tar -xzf "$WORK/packs/classical-$name-inputs.tar.gz" -C "$WORK/$name"
    python3 "$STUDY/reproduce/verify_inputs.py" "$WORK/$name/datasets"
  done
)
```

Use the unpacked `datasets/` directory to plan all 110 one-worker layered fits. Set `CORE_PY` to the coordinator Python.

```sh
"$CORE_PY" benchmarking/synthetic/run.py --dry-run --data "$WORK/100-layered/datasets" \
  --config "$STUDY/design/recipes/serial-layered-n100-s0-4.json" --output "$WORK/downloaded-plan"
```

## Audit returned graphs from a new run

Use the [post-run audit](reproduce/audit_run.py) on an allocation’s output directory (the one containing `manifest.json` and `settings/`). Set `TETRAD_PY` to the runner’s pinned Tetrad Python environment, with Java 21 available to JPype and `JAVA_HOME` pointing to that JDK. From the repository root, run the following command.

```sh
"$TETRAD_PY" studies/2026-11-classical-cpu/reproduce/audit_run.py "$WORK/my-run" \
  --output "$WORK/my-run-audit.csv"
```

The CSV includes one row per planned setting. `raw_status` records what the runner reported. `captured_search_output` means the run saved a canonical graph or native output. `structural_outcome=pass` means the returned graph passed both checks for its expected class and used the input variables. A timeout, a fit error, an invalid graph from the adapter and a graph rejected by the class audit have separate outcomes. A planned setting lacking a record is labeled `not_run`. The runner records reconstruction errors against ground truth in separate metrics.

The [graph checker](reproduce/check_classes.py) and its outcome rules are copied from the final study audit. For PC and RAI it tests CPDAG legality and whether a consistent DAG extension converts back to the original CPDAG. For the other five algorithms it calls Tetrad’s two PAG legality checks. Disagreement is recorded explicitly. The checker verifies the historical JAR digest at startup. The Python packages and JAR are pinned in the [runner environment](../../benchmarking/synthetic/env/).

## Rebuild one historical input pack and inspect its fit plan

Start in the repository root with the pinned generation environment and Tetrad environment prepared. Set `CORE_PY` and `TETRAD_PY` to their Python executables and `WORK` to an external output directory. Java 21 and the pinned Tetrad JAR are required for PAG truth.

```sh
STUDY=studies/2026-11-classical-cpu
RUNNER=benchmarking/synthetic
: "${CORE_PY:?Set the generator Python}" "${TETRAD_PY:?Set the Tetrad Python}" "${WORK:?Set the output directory}"
"$CORE_PY" "$RUNNER/generate.py" --suites topology \
  --config "$STUDY/design/inputs/100-layered.json" --output "$WORK/100-layered" \
  --pag-python "$TETRAD_PY"
python3 "$STUDY/reproduce/verify_inputs.py" "$WORK/100-layered"
"$CORE_PY" "$RUNNER/run.py" --dry-run --data "$WORK/100-layered" \
  --config "$STUDY/design/recipes/serial-layered-n100-s0-4.json" --output "$WORK/serial-plan"
```

The scientific-file check compares actual bytes. Platform or numerical-library differences can change floating-point bytes during regeneration. The runner's `generate.py --output PACK --validate --portable-replay` checks bounded numerical differences against an existing pack when comparing platforms. To plan another family or the parallel pilot, substitute its matching input configuration and fit recipe. Creating and executing a new study uses the repository’s [runner](../../benchmarking/synthetic/) and a fresh output directory; the CSVs here remain the historical record.
