#!/usr/bin/env bash
# Runs of 2026-12-09 (review round 5).
#
# (1) C-RASP synthesis with one limit for every language: 20 minutes per run (--timeout 1200) and
#     120 s per check (--verify-timeout 120), with counterexamples (this directory) and with a new
#     seed only (../ablation-reseed-20261209). Everything else as in synth-20261203 and
#     ablation-reseed-20261208: 300 training words, seeds 1-5, up to 10 rounds, default budget
#     (20,000 x 5), four processes. The earlier runs used 600 s per check and 4 hours per run
#     (10 minutes for tomita-4 and tomita-7); no run took more than 31 minutes, and every Kind2
#     check either finished within 21 s or ran into the 600 s limit.
#     B-RASP synthesis is NOT rerun: in synth-20261128 and ablation-reseed-20261208 no B-RASP check
#     took more than 2.1 s and no run more than 187 s, so the new limits cannot change a record.
# (2) Horn-clause routes on the final programs (Table 1 and the UNKNOWN finals).
# (3) Every learned C-RASP program compiled to a softmax transformer (compile_check.py).
# (4) Figure 2: the LTLf solvers Lydia and BLACK on the 102 B-RASP instances, same settings as the
#     other eight routes (brasp/scripts/rerun_figure2.sh, 900 s, 3 passes, 6 GB, one lane).
#
# Stages run one after the other; a finished stage is skipped when the script is started again.
#   nohup caffeinate -is bash benchmarks/learning/results/synth-20261209/COMMANDS.sh \
#     > benchmarks/learning/results/synth-20261209/log-all.txt 2>&1 &
set -u
cd "$HOME/work/cav27"
export ABC_BIN="$HOME/work/cav27/abc/abc" KIND2_BIN="$HOME/work/cav27/kind2/bin/kind2"
L=benchmarks/learning
R=$L/results/synth-20261209
A=$L/results/ablation-reseed-20261209
mkdir -p "$R" "$A"
touch $R/STAGES
stamp() { date -u +"$1 %Y-%m-%dT%H:%M:%SZ" >> $R/STAGES; }
finished() { grep -q "^$1 " $R/STAGES; }
stamp start
CLASSIC="a-before-b a-star-b-star aa-star anbn anbncn contains-ab count-eq dyck-1 tomita-1 tomita-2"
LIMITS="--timeout 1200 --verify-timeout 120"

crasp_synthesis() {  # result directory, then extra flags for run_synthesize.py
  local D=$1; shift
  python3 $L/run_synthesize.py --data $L/flare --learners crasp --seeds 1 2 3 4 5 --rounds 10 $LIMITS "$@" \
    --results $D/flare.crasp.jsonl > $D/log-flare-crasp.txt 2>&1 &
  python3 $L/run_synthesize.py --data $L/classic --languages $CLASSIC --learners crasp --seeds 1 2 3 4 5 \
    --rounds 10 $LIMITS "$@" --results $D/classic.crasp.jsonl > $D/log-classic-crasp.txt 2>&1 &
  for lang in tomita-4 tomita-7; do
    python3 $L/run_synthesize.py --data $L/classic --languages $lang --learners crasp --seeds 1 2 3 4 5 \
      --rounds 10 $LIMITS "$@" --results $D/classic.crasp.$lang.jsonl > $D/log-classic-crasp-$lang.txt 2>&1 &
  done
  wait
}

# --- stage 1: C-RASP synthesis with counterexamples -----------------------------------------------
if ! finished crasp-ce-done; then
  crasp_synthesis $R
  stamp crasp-ce-done
fi

# --- stage 2: C-RASP synthesis with a new seed only ------------------------------------------------
if ! finished crasp-seed-done; then
  crasp_synthesis $A --no-counterexamples
  stamp crasp-seed-done
fi

# --- stage 3: Horn-clause routes on the final programs --------------------------------------------
if ! finished horn-done; then
  python3 $L/verify_chc.py --synth $R --out $L/results/chc-20261209 --routes eldarica z3 kind2-ts kind2 \
    > $L/results/chc-20261209.log 2>&1
  python3 $L/verify_chc.py --synth $A --outcomes UNKNOWN --out $A/chc > $A/log-chc.txt 2>&1
  stamp horn-done
fi

# --- stage 4: compile every learned C-RASP program to a transformer --------------------------------
if ! finished compile-done; then
  python3 $L/compile_check.py --out $L/results/compile-check-20261209.jsonl \
    > $L/results/compile-check-20261209.log 2>&1
  stamp compile-done
fi

# --- stage 5: Lydia and BLACK for Figure 2 (timed: nothing else may run) ---------------------------
if ! finished figure2-done; then
  BIN="$HOME/opt/ltlf-solvers/prefix/bin"
  if [ -x "$BIN/lydia-empty" ] && [ -x "$BIN/black" ]; then
    ( cd brasp && ENGINES="lydia black" bash scripts/rerun_figure2.sh results/figure2_rerun_20261117 \
        > results/figure2_rerun_20261117/log-lydia-black-20261209.txt 2>&1 )
    stamp figure2-done
  else
    stamp figure2-missing-solver
  fi
fi
stamp all-done
