# CRASP Learning Experiment Results

**Rerun 2026-11-29** after the verifier soundness fix (merged `origin/cav27-paper-and-benchmarks` 0eeb0b0), with the
corrected `examples/anbncn.crasp` and the tomita-3/5/6 stubs marked as such. The original configuration was not
recorded, so this uses RunPL defaults: 500 words per class (80/20 train/test), lengths 1-30, 80,000 iterations,
seed 42, warm start on, 300 s per target, one JVM per target (`../benchmarks/learning/run_crasp_seeding.py`; exact
commands in `rerun-20261129/COMMANDS.sh`). Times are from a shared, thermally throttled laptop.

## Summary

- **Total targets**: 30
- **Solved**: 24 / 30
- **Timed out**: 6

Changes from the previous table: `tomita-3/5/6` now time out (their example files are alphabet-only stubs, which
can no longer label data; the earlier rows were not learned from a real oracle); `anbncn` uses the corrected
reference; `dyck`, `asbs` and `parity` timed out at 300 s in this run.

## Results Table

| Target | OK | Train Acc | Eval Acc | Learn Time (ms) | Program Size | Previous |
|---|---|---|---|---|---|---|
| dyck | timeout | — | — | >300,000 | — | ✓ 0.9950 |
| asbs | timeout | — | — | >300,000 | — | ✓ 1.0000 |
| anbncn | ✓ | 1.0000 | 1.0000 | 493 | 207 | ✓ 1.0000 |
| aastar | ✓ | 1.0000 | 1.0000 | 3,392 | 119 | ✓ 1.0000 |
| majority | ✓ | 1.0000 | 1.0000 | 261,138 | 172 | ✓ 1.0000 |
| exist | ✓ | 0.9930 | 0.9844 | 67,456 | 155 | ✓ 0.9609 |
| parity | timeout | — | — | >300,000 | — | ✓ 0.8250 |
| next_max | ✓ | 1.0000 | 1.0000 | 611 | 189 | ✓ 1.0000 |
| next_all | ✓ | 1.0000 | 1.0000 | 569 | 287 | ✓ 1.0000 |
| D2 | ✓ | 0.9925 | 1.0000 | 242,072 | 212 | ✓ 1.0000 |
| D3 | ✓ | 0.9975 | 1.0000 | 157,647 | 228 | ✓ 0.9802 |
| D4 | ✓ | 1.0000 | 1.0000 | 106,281 | 208 | ✓ 0.9802 |
| D12 | ✓ | 0.9975 | 1.0000 | 109,736 | 218 | ✓ 0.9802 |
| tomita-1 | ✓ | 0.9895 | 0.9839 | 75,771 | 132 | ✓ 1.0000 |
| tomita-2 | ✓ | 1.0000 | 1.0000 | 39,859 | 131 | ✓ 1.0000 |
| tomita-3 | timeout | — | — | >300,000 | — | ✓ 0.7800 |
| tomita-4 | ✓ | 1.0000 | 1.0000 | 258 | 81 | ✓ 1.0000 |
| tomita-5 | timeout | — | — | >300,000 | — | ✓ 0.9171 |
| tomita-6 | timeout | — | — | >300,000 | — | ✓ 0.8148 |
| tomita-7 | ✓ | 1.0000 | 1.0000 | 253 | 63 | ✓ 1.0000 |
| starabstar | ✓ | 1.0000 | 1.0000 | 71,857 | 198 | ✓ 1.0000 |
| piecewise-testtable-2 | ✓ | 1.0000 | 1.0000 | 289 | 99 | ✓ 1.0000 |
| piecewise-testtable-3 | ✓ | 1.0000 | 1.0000 | 284 | 145 | ✓ 1.0000 |
| piecewise-testtable-4 | ✓ | 1.0000 | 1.0000 | 301 | 195 | ✓ 1.0000 |
| piecewise-testtable-5 | ✓ | 1.0000 | 1.0000 | 290 | 247 | ✓ 1.0000 |
| piecewise-testtable-6 | ✓ | 1.0000 | 1.0000 | 300 | 299 | ✓ 1.0000 |
| piecewise-testtable-7 | ✓ | 1.0000 | 1.0000 | 698 | 351 | ✓ 1.0000 |
| piecewise-testtable-8 | ✓ | 1.0000 | 1.0000 | 311 | 403 | ✓ 1.0000 |
| piecewise-testtable-9 | ✓ | 1.0000 | 1.0000 | 282 | 455 | ✓ 1.0000 |
| piecewise-testtable-10 | ✓ | 1.0000 | 1.0000 | 321 | 509 | ✓ 1.0000 |
