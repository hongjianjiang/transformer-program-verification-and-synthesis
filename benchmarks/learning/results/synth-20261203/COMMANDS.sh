#!/usr/bin/env bash
# C-RASP counterexample-guided synthesis rerun with the new learner default (recursion through #<
# forbidden; see results/nopast-20261203). Same settings as synth-20261128/COMMANDS.sh, C-RASP only:
# 300 training words, seeds 1-5, up to 10 rounds, default budget (20,000 x 5), verify limit 600 s;
# tomita-4 and tomita-7 separately with a 10-minute wall-clock limit per run (--timeout 600).
# Launched 2026-12-03 from ~/work/cav27 after the literature C-RASP rerun finished.
#
# B-RASP synthesis is unchanged and NOT rerun: it stays in ../synth-20261128/{flare,classic}.brasp.jsonl.
# The paper tables combine both:
#   python3 benchmarks/learning/summarize_paper.py --sweep benchmarks/learning/results/full-20261127 \
#     --crasp-sweep benchmarks/learning/results/nopast-20261203 \
#     --synth benchmarks/learning/results/synth-20261128/flare.brasp.jsonl \
#             benchmarks/learning/results/synth-20261128/classic.brasp.jsonl \
#             benchmarks/learning/results/synth-20261203 --out paper
set -u
cd "$HOME/work/cav27"
export ABC_BIN="$HOME/work/cav27/abc/abc" KIND2_BIN="$HOME/work/cav27/kind2/bin/kind2"
R=benchmarks/learning/results/synth-20261203
mkdir -p "$R"
# synth-20261128's classic.crasp.jsonl holds the 10 classic C-RASP languages other than tomita-4/7
# (that run was stopped in tomita-4, whose records went to aborted/), so name them explicitly here.
CLASSIC="a-before-b a-star-b-star aa-star anbn anbncn contains-ab count-eq dyck-1 tomita-1 tomita-2"
nohup caffeinate -i python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/flare \
  --learners crasp --seeds 1 2 3 4 5 --rounds 10 --results $R/flare.crasp.jsonl \
  > $R/log-flare-crasp.txt 2>&1 &
echo "flare-crasp $!" >> $R/PIDS
nohup caffeinate -i python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/classic \
  --languages $CLASSIC --learners crasp --seeds 1 2 3 4 5 --rounds 10 --results $R/classic.crasp.jsonl \
  > $R/log-classic-crasp.txt 2>&1 &
echo "classic-crasp $!" >> $R/PIDS
for lang in tomita-4 tomita-7; do
  nohup caffeinate -i python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/classic \
    --languages $lang --learners crasp --seeds 1 2 3 4 5 --rounds 10 --timeout 600 \
    --results $R/classic.crasp.$lang.jsonl > $R/log-classic-crasp-$lang.txt 2>&1 &
  echo "classic-crasp-$lang $!" >> $R/PIDS
done

# --- 2026-12-03 13:40 UTC: sleep recovery ---------------------------------------------------------
# The Mac went into clamshell sleep 09:25:56-13:27:56 UTC (pmset -g log; on battery, so caffeinate -i
# did not prevent it). From the mtimes of programs/*.crasp, two runs span that window:
#   tomita-4 s5 (started 09:23:43 UTC, recorded 'timeout 600.02s' at 13:32 UTC) -> sleep-tainted
#   anbn s3     (started 09:18:10 UTC, still running in the classic process; its record will be tainted)
# Every other recorded run ended before 09:25:56 UTC. run_synthesize.py does not skip recorded runs,
# so the two runs are repeated into separate files (originals and programs/ are left untouched):
nohup caffeinate -i python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/classic \
  --languages tomita-4 --learners crasp --seeds 5 --rounds 10 --timeout 600 \
  --programs $R/programs-rerun --results $R/rerun.classic.crasp.tomita-4.s5.jsonl > $R/log-rerun-tomita-4-s5.txt 2>&1 &
nohup caffeinate -i python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/classic \
  --languages anbn --learners crasp --seeds 3 --rounds 10 \
  --programs $R/programs-rerun --results $R/rerun.classic.crasp.anbn.s3.jsonl > $R/log-rerun-anbn-s3.txt 2>&1 &
# For the paper tables, the tainted tomita-4 s5 and anbn s3 records are dropped from the originals and
# the rerun records used instead (filtered copies in paper-input/, see paper-input/README).
