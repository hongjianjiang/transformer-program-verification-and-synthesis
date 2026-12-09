#!/usr/bin/env bash
# Two additional experiments for the paper's evaluation (2026-12-08).
#
# (1) Reseed-only ablation of the synthesis loop. Same settings as synth-20261128 (B-RASP) and
#     synth-20261203 (C-RASP): 300 training words, seeds 1-5, up to 10 rounds, default budget
#     (20,000 x 5), verify limit 600 s, tomita-4/7 C-RASP with a 10-minute limit per run. The only
#     difference is --no-counterexamples: the counterexample of a refuted round is logged but not
#     added to the samples, so every round only changes the seed. Comparing "PROVED within 10
#     rounds" with the original runs separates the effect of counterexamples from that of reseeding.
# (2) Testing baseline: shortest misclassified word of every fitting but refuted program of the
#     FLaRe/Classic sweeps (shortest_errors.py), by exhaustive enumeration against the reference.
#
# Stages run one after the other so that the timings are not disturbed more than in the original
# runs (B-RASP: two processes; C-RASP: four processes, as in synth-20261203).
#   nohup caffeinate -i bash benchmarks/learning/results/ablation-reseed-20261208/COMMANDS.sh \
#     > benchmarks/learning/results/ablation-reseed-20261208/log-all.txt 2>&1 &
set -u
cd "$HOME/work/cav27"
export ABC_BIN="$HOME/work/cav27/abc/abc" KIND2_BIN="$HOME/work/cav27/kind2/bin/kind2"
R=benchmarks/learning/results/ablation-reseed-20261208
mkdir -p "$R"
date -u +"start %Y-%m-%dT%H:%M:%SZ" > $R/STAGES

# --- stage 1: B-RASP reseed-only ablation ---------------------------------------------------------
for suite in flare classic; do
  python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/$suite \
    --learners brasp --seeds 1 2 3 4 5 --rounds 10 --no-counterexamples \
    --results $R/$suite.brasp.jsonl > $R/log-$suite-brasp.txt 2>&1 &
done
wait
date -u +"brasp-ablation-done %Y-%m-%dT%H:%M:%SZ" >> $R/STAGES

# --- stage 2: testing baseline ---------------------------------------------------------------------
python3 benchmarks/learning/shortest_errors.py \
  --brasp-sweep benchmarks/learning/results/full-20261127 \
  --crasp-sweep benchmarks/learning/results/nopast-20261203 \
  --out benchmarks/learning/results/shortest-errors-20261208.jsonl \
  > benchmarks/learning/results/shortest-errors-20261208.log 2>&1
date -u +"shortest-errors-done %Y-%m-%dT%H:%M:%SZ (exit $?)" >> $R/STAGES

# --- stage 3: C-RASP reseed-only ablation (several hours) ------------------------------------------
CLASSIC="a-before-b a-star-b-star aa-star anbn anbncn contains-ab count-eq dyck-1 tomita-1 tomita-2"
python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/flare \
  --learners crasp --seeds 1 2 3 4 5 --rounds 10 --no-counterexamples \
  --results $R/flare.crasp.jsonl > $R/log-flare-crasp.txt 2>&1 &
python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/classic \
  --languages $CLASSIC --learners crasp --seeds 1 2 3 4 5 --rounds 10 --no-counterexamples \
  --results $R/classic.crasp.jsonl > $R/log-classic-crasp.txt 2>&1 &
for lang in tomita-4 tomita-7; do
  python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/classic \
    --languages $lang --learners crasp --seeds 1 2 3 4 5 --rounds 10 --timeout 600 --no-counterexamples \
    --results $R/classic.crasp.$lang.jsonl > $R/log-classic-crasp-$lang.txt 2>&1 &
done
wait
date -u +"crasp-ablation-done %Y-%m-%dT%H:%M:%SZ" >> $R/STAGES
