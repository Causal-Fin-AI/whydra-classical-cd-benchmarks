# Selecting the 500-node graph family

Choose the family using all five 100-node families and five graph seeds per family. Each input has 10,000 rows. Compare the same 19 single-worker library/algorithm combinations that also support workers 8 and 32. Publish all 22 single-worker combinations in the descriptive results.

The common set includes Whydra PC, RAI, FCI, CFCI, RFCI, GFCI and FCI+; pgmpy PC; gCastle PC; Andrey PC; pcalg PC, FCI, CFCI and RFCI; Tetrad PC, FCI, RFCI and GFCI; and R bnlearn PC. The three additional single-worker settings are causal-learn PC and FCI and pcalg FCI+. All use the predeclared primary, unrestricted-depth profile.

A pass requires a returned graph on the correct variables in its declared class. PC and RAI must return a CPDAG, and the five FCI-family algorithms must return a PAG. Check CPDAG legality and exact round-trip via a consistent DAG extension. Check PAG legality using both pinned Tetrad methods. Preserve and investigate disagreement between the checks. Graph class is a structural check, distinct from agreement with the generating graph. Retain all resource and timing records independently of this check.

For each family, compute the pass fraction for each algorithm across its eligible implementations and all five seeds. Average those seven fractions, giving each algorithm equal weight. Rank by highest average pass fraction. Ties use the lowest timeout fraction with the same weighting. Further ties use the lowest mean wall time with the same weighting, counting every non-pass as 600 seconds. Use observed wall time for passes. The final tie-break is ascending family name. Only completed, verified archives containing all planned combinations can select the family. An infrastructure interruption or a missing setting is reported separately and leaves selection pending.

Report input edges, density (edges divided by n(n−1)/2), maximum neighbor count, number of connected components and DAG depth by family. Families differ in realized density. Use prospective seeds 5 through 9 for the chosen 500-node family. Results at 500 nodes describe that selected workload.

Recorded 2026-11-10T20:30:29.696195+00:00 UTC.
