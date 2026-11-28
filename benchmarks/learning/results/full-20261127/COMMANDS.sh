#!/usr/bin/env bash
# Full CAV 2027 learning sweep, launched 2026-11-27 from the worktree ~/work/cav27-bench
# (branch benchmarks/classic-suite-rpni = HEAD 4f229ed + claude-benchmarks-0001.patch).
# 8 cores: 4 run_flare workers (languages split by reduced-pass runtime, LPT) + 1 C-RASP seeding process.
# Default budget: B-RASP 20,000 x 5 restarts, 300 training words, balanced; C-RASP runner defaults;
# learner timeout 7200 s (--timeout 7200), verify timeout 600 s.
# Relaunched 2026-11-27 ~10:50 after a first start with the 1800 s default timed out on hard
# languages (partial output in aborted-1800s/). run_flare.py now kills the learner's whole
# process group on timeout (orphaned B-RASP JVMs were left running before).
set -u
cd "$HOME/work/cav27-bench"
export ABC_BIN="$HOME/work/cav27/abc/abc"
export KIND2_BIN="$HOME/work/cav27/kind2/bin/kind2"
R=benchmarks/learning/results/full-20261127
mkdir -p "$R"

# worker 0
nohup caffeinate -i bash -c "python3 benchmarks/learning/run_flare.py --data benchmarks/learning/flare --languages even-pairs missing-duplicate-string dyck-2-3 bucket-sort first --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify --timeout 7200 --tag full-20261127 --results $R/flare.w0.jsonl --programs $R/programs ; python3 benchmarks/learning/run_flare.py --data benchmarks/learning/classic --languages contains-abc count-eq tomita-3 tomita-2 anbncn --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify --timeout 7200 --tag full-20261127 --results $R/classic.w0.jsonl --programs $R/programs" > $R/log-w0.txt 2>&1 &
echo "w0 $!" >> $R/PIDS
# worker 1
nohup caffeinate -i bash -c "python3 benchmarks/learning/run_flare.py --data benchmarks/learning/flare --languages marked-copy compute-sqrt unmarked-reversal repeat-01 parity --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify --timeout 7200 --tag full-20261127 --results $R/flare.w1.jsonl --programs $R/programs ; python3 benchmarks/learning/run_flare.py --data benchmarks/learning/classic --languages starts-ab tomita-6 contains-ab tomita-7 --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify --timeout 7200 --tag full-20261127 --results $R/classic.w1.jsonl --programs $R/programs" > $R/log-w1.txt 2>&1 &
echo "w1 $!" >> $R/PIDS
# worker 2
nohup caffeinate -i bash -c "python3 benchmarks/learning/run_flare.py --data benchmarks/learning/flare --languages odds-first binary-multiplication stack-manipulation majority --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify --timeout 7200 --tag full-20261127 --results $R/flare.w2.jsonl --programs $R/programs ; python3 benchmarks/learning/run_flare.py --data benchmarks/learning/classic --languages tomita-5 dyck-1 anbn aa-star tomita-1 --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify --timeout 7200 --tag full-20261127 --results $R/classic.w2.jsonl --programs $R/programs" > $R/log-w2.txt 2>&1 &
echo "w2 $!" >> $R/PIDS
# worker 3
nohup caffeinate -i bash -c "python3 benchmarks/learning/run_flare.py --data benchmarks/learning/flare --languages cycle-navigation marked-reversal binary-addition modular-arithmetic-simple --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify --timeout 7200 --tag full-20261127 --results $R/flare.w3.jsonl --programs $R/programs ; python3 benchmarks/learning/run_flare.py --data benchmarks/learning/classic --languages tomita-4 contains-aba a-star-b-star a-before-b ends-ab --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify --timeout 7200 --tag full-20261127 --results $R/classic.w3.jsonl --programs $R/programs" > $R/log-w3.txt 2>&1 &
echo "w3 $!" >> $R/PIDS
# C-RASP seeded vs unseeded (still the original process from the first launch; uncomment to rerun)
# nohup caffeinate -i python3 benchmarks/learning/run_crasp_seeding.py --timeout 300 --out $R/crasp_seeding > $R/log-crasp-seeding.txt 2>&1 &
# echo "seeding $!" >> $R/PIDS

# Afterwards: merge worker files and summarize
# for s in flare classic; do cat $R/$s.w*.jsonl > $R/$s.jsonl;
#   python3 benchmarks/learning/summarize.py --data benchmarks/learning/$s $R/$s.jsonl > $R/$s.md; done
