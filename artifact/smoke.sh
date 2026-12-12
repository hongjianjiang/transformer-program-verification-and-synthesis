#!/usr/bin/env bash
# Artifact smoke test (~5 minutes): every component answers a question with a
# known verdict. Exits nonzero on the first unexpected answer.
set -u
cd "$(dirname "$0")/.."
fail=0
expect() {  # expect VERDICT command...
  local want=$1; shift
  local got
  got=$("$@" 2> /dev/null | tail -1)
  if [ "$got" = "$want" ]; then echo "ok    $want  $*"; else echo "FAIL  want $want, got '$got'  $*"; fail=1; fi
}
E=brasp/examples/brasp
L=benchmarks/literature/programs
R=benchmarks/learning/reference

echo "== unit tests"
(cd cli && sbt -batch test) > /dev/null 2>&1 && echo "ok    CLI tests (Scala)" || { echo "FAIL  CLI tests (Scala)"; fail=1; }
python3 -m unittest discover -s tests > /dev/null 2>&1 && echo "ok    CLI tests (Python)" || { echo "FAIL  CLI tests (Python)"; fail=1; }

echo "== B-RASP routes (ABC, Aalta, NuSMV)"
for route in circuit one-variable aalta nusmv-bdd nusmv-circuit-bdd; do
  expect "NOT PROVED" ./rasp brasp verify empty $E/contains_ab.brasp --route $route
  expect "PROVED" ./rasp brasp verify subset $E/contains_aba.brasp $E/contains_ab.brasp --route $route
done
expect "NOT PROVED" ./rasp brasp verify equivalent $R/even-pairs.brasp \
  benchmarks/learning/results/brasp_balanced/programs/bal-big/even-pairs.brasp.s2.brasp

echo "== C-RASP (Kind2)"
expect "PROVED" ./rasp crasp verify subset $L/crasp/anbn.crasp $L/crasp/dyck-1.crasp
expect "PROVED" ./rasp crasp verify subset $L/crasp/dyck1-depth-2.crasp $L/crasp/dyck1-depth-3.crasp
expect "NOT PROVED" ./rasp crasp verify subset $L/crasp/dyck1-depth-3.crasp $L/crasp/dyck1-depth-2.crasp

echo "== C-RASP (Horn clauses: Eldarica, Z3)"
for route in eldarica z3; do
  expect "PROVED" ./rasp crasp verify subset $L/crasp/anbn.crasp $L/crasp/dyck-1.crasp --route $route
  expect "NOT PROVED" ./rasp crasp verify subset $L/crasp/dyck1-depth-3.crasp $L/crasp/dyck1-depth-2.crasp --route $route
done
expect "PROVED" ./rasp crasp verify subset $L/crasp/dyck1-depth-2.crasp $L/crasp/dyck1-depth-3.crasp --route chc
expect "NOT PROVED" ./rasp crasp verify subset $L/crasp/dyck1-depth-3.crasp $L/crasp/dyck1-depth-2.crasp --route kind2-ts

echo "== learning"
./rasp brasp learn --data benchmarks/literature/data/tomita-1/train.csv --alphabet a,b --out /tmp/t1.brasp \
  --seed 1 --iters 2000 --restarts 1 > /dev/null 2>&1
expect "PROVED" ./rasp brasp verify equivalent $L/brasp/tomita-1.brasp /tmp/t1.brasp --nonempty

echo "== reference programs agree with the ground truth"
python3 benchmarks/literature/check.py tomita-4 dyck1-depth-2 anbn > /dev/null && echo "ok    check.py" \
  || { echo "FAIL  check.py"; fail=1; }

echo "== paper numbers from the recorded results"
if claims=$(python3 benchmarks/paper_claims.py 2>&1); then echo "ok    paper_claims.py: $(echo "$claims" | tail -1)"
else echo "FAIL  paper_claims.py:"; echo "$claims"; fail=1; fi

[ $fail = 0 ] && echo "smoke test passed" || echo "smoke test FAILED"
exit $fail
