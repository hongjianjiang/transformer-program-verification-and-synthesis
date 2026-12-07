# C-RASP seeding experiment, rerun 2026-12-06

Learner: crasp at commit 2d0f8bd. crasp/src has no uncommitted changes. The learner forbids
recursion through `#<` by default (`LocalSearchSA.forbidPastRecursion = true`).

Build check: `rasp.classpath('crasp')` (the function cli/rasp.py and run_crasp_seeding.py use)
returned the cached classpath without rebuilding: its source stamp matched the crasp sources, so
the compiled classes were current.

Command (from the repo root, script defaults otherwise: 14 seeded targets, seed 42,
80,000 iterations, modes true and false, one JVM per target killed at timeout + 30 s):

    caffeinate -i python3 benchmarks/learning/run_crasp_seeding.py --timeout 300 \
        --out benchmarks/learning/results/crasp_seeding-20261206

The seeded mode finished at about 21:25 and the unseeded mode at 21:41 local time (about 16 min
in total). No target came near 300 s.

Outputs: `warmstart-true.csv`, `warmstart-false.csv`, `seeded_vs_unseeded.md`,
`log-warmstart-{true,false}.txt`.

Notes
- Every seeded run logs `[RunPL] Using seed ...` and fits at restart 1/5, so all 14 seeds
  were used. By inspection of RunPL.scala, none of the seeds has a dependency cycle, so none
  recurses through `#<`.
- `ok=true` with `fits_train=false` in the unseeded CSV means the search ran its 80,000
  iterations and returned its best program, which does not fit the sample.
- The learned programs were not kept. RunPL is given `--progDir` as a relative path but runs
  in a temporary directory, which is deleted afterwards. The older run behaves the same way.
- Older result, left untouched: benchmarks/learning/results/full-20261127/crasp_seeding/.
  There, 13 of the 14 unseeded runs hit the 300 s limit.
