#!/usr/bin/env bash
# Counterexample-guided synthesis (rasp <learner> synthesize) on every language with a
# reference program; 300 training words, seeds 1-5, up to 10 rounds, default budget
# (20,000 x 5), verify limit 600 s. Launched 2026-11-28 from ~/work/cav27-bench
# (branch cav27/synthesize-eval, fast B-RASP scorer).
set -u
cd "$HOME/work/cav27-bench"
export ABC_BIN="$HOME/work/cav27/abc/abc" KIND2_BIN="$HOME/work/cav27/kind2/bin/kind2"
R=benchmarks/learning/results/synth-20261128
for suite in flare classic; do
  nohup caffeinate -i python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/$suite \
    --learners brasp --seeds 1 2 3 4 5 --rounds 10 --results $R/$suite.brasp.jsonl \
    > $R/log-$suite-brasp.txt 2>&1 &
  echo "$suite-brasp $!" >> $R/PIDS
done
# C-RASP runs start after the Kind2 soundness fix is applied:
# for suite in flare classic; do ... --learners crasp ... --results $R/$suite.crasp.jsonl; done
# C-RASP synthesis, after the soundness fix (merged 0eeb0b0), 2026-11-29:
for suite in flare classic; do
  nohup caffeinate -i python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/$suite \
    --learners crasp --seeds 1 2 3 4 5 --rounds 10 --results $R/$suite.crasp.jsonl \
    > $R/log-$suite-crasp.txt 2>&1 &
  echo "$suite-crasp $!" >> $R/PIDS
done
# Tomita 4 and 7 C-RASP synthesis rerun with a 10-minute wall-clock limit per run (2026-11-29);
# the first tomita-4 attempt without that limit is in aborted/classic.crasp.tomita4-no-limit.jsonl.
for lang in tomita-4 tomita-7; do
  nohup caffeinate -i python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/classic \
    --languages $lang --learners crasp --seeds 1 2 3 4 5 --rounds 10 --timeout 600 \
    --results $R/classic.crasp.$lang.jsonl > $R/log-classic-crasp-$lang.txt 2>&1 &
  echo "classic-crasp-$lang $!" >> $R/PIDS
done
# (rerun 2026-11-29 15:40 after run_synthesize.py kills the run's process group on timeout; the first 10-minute attempt left learner JVMs running after each timeout: aborted/*.orphans.jsonl)
