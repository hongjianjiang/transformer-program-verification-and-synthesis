# crasp/ table rerun, 2026-11-29

Rerun after the verifier soundness fix (Kind2 UNKNOWN no longer read as "holds"; stub
oracles refused) and the corrected `examples/anbncn.crasp`. The original commands were
not recorded beyond the README examples, so every run uses RunPL defaults (see
`COMMANDS.sh`). Raw outputs: `all/` (30 targets, warm start, -> `../all_results.csv`,
`../result.md`, `../seeds_test.csv`) and `piecewise/` (no warm start, ->
`../piecewise_results.csv`, `../piecewise_pl_results.csv`, `../passive_results.csv`,
`../dyck_pl_results.csv`, each keeping its original target rows).

`optimize_results1.csv` (header only), `parity_results.csv` and `parity_cl_results.csv`
(empty) contain no results, so there is nothing to rerun; they are left unchanged.
