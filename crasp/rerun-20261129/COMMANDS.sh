#!/usr/bin/env bash
# Rerun of the crasp/ result tables after the verifier soundness fix (merged
# origin/cav27-paper-and-benchmarks 0eeb0b0). The original configurations were
# not recorded beyond the README examples, so every run uses RunPL defaults
# (500 words per class, 80/20 split, lengths 1-30, 80,000 iterations, seed 42,
# 300 s per target, one JVM per target via run_crasp_seeding.py).
set -u
cd "$HOME/work/cav27-bench"
export KIND2_BIN="$HOME/work/cav27/kind2/bin/kind2"
O=crasp/rerun-20261129
ALL="dyck asbs anbncn aastar majority exist parity next_max next_all D2 D3 D4 D12 tomita-1 tomita-2 tomita-3 tomita-4 tomita-5 tomita-6 tomita-7 starabstar piecewise-testtable-2 piecewise-testtable-3 piecewise-testtable-4 piecewise-testtable-5 piecewise-testtable-6 piecewise-testtable-7 piecewise-testtable-8 piecewise-testtable-9 piecewise-testtable-10"
# all_results.csv / result.md / seeds_test.csv: all 30 targets, warm start on (as originally)
nohup caffeinate -i python3 benchmarks/learning/run_crasp_seeding.py --targets $ALL --modes true \
  --iters 80000 --timeout 300 --out $O/all > $O/log-all.txt 2>&1 &
echo "all $!" >> $O/PIDS
# piecewise_results / piecewise_pl_results / passive_results / dyck_pl_results: their targets, no warm start
nohup caffeinate -i python3 benchmarks/learning/run_crasp_seeding.py \
  --targets piecewise-testtable-2 piecewise-testtable-3 piecewise-testtable-4 piecewise-testtable-8 piecewise-testtable-10 \
  --modes false --iters 80000 --timeout 300 --out $O/piecewise > $O/log-piecewise.txt 2>&1 &
echo "piecewise $!" >> $O/PIDS
