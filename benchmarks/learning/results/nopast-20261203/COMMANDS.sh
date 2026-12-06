#!/usr/bin/env bash
# C-RASP learner with --no-past-recursion (no rule depends on itself at an earlier position
# through #<), same languages, seeds, budget and worker split as full-20261127, C-RASP only.
# Baseline: full-20261127 (the FastEvaluator learner gives byte-identical programs to the one used there).
set -u
cd "$HOME/work/cav27"
export ABC_BIN="$HOME/work/cav27/abc/abc"
export KIND2_BIN="$HOME/work/cav27/kind2/bin/kind2"
R=benchmarks/learning/results/nopast-20261203
mkdir -p "$R"
COMMON="--learners crasp --no-past-recursion --seeds 1 2 3 4 5 --verify --timeout 7200 --tag nopast-20261203 --programs $R/programs"
run() { # worker flare-languages classic-languages
  nohup caffeinate -i bash -c "python3 benchmarks/learning/run_flare.py --data benchmarks/learning/flare --languages $2 $COMMON --results $R/flare.w$1.jsonl ; python3 benchmarks/learning/run_flare.py --data benchmarks/learning/classic --languages $3 $COMMON --results $R/classic.w$1.jsonl" > $R/log-w$1.txt 2>&1 &
  echo "w$1 $!" >> $R/PIDS
}
run 0 "even-pairs missing-duplicate-string dyck-2-3 bucket-sort first" "contains-abc count-eq tomita-3 tomita-2 anbncn"
run 1 "marked-copy compute-sqrt unmarked-reversal repeat-01 parity" "starts-ab tomita-6 contains-ab tomita-7"
run 2 "odds-first binary-multiplication stack-manipulation majority" "tomita-5 dyck-1 anbn aa-star tomita-1"
run 3 "cycle-navigation marked-reversal binary-addition modular-arithmetic-simple" "tomita-4 contains-aba a-star-b-star a-before-b ends-ab"
