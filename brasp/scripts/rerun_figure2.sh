#!/usr/bin/env bash
# Re-run the paper's Figure 2 / Table 1 route comparison in one command.
#
#   bash scripts/rerun_figure2.sh results/figure2_rerun_$(date +%Y%m%d)
#   REPS=3 TIMEOUT=900 LANES=1 bash scripts/rerun_figure2.sh OUT
#   LIMIT=2 REPS=1 TIMEOUT=60 bash scripts/rerun_figure2.sh /tmp/smoke   # quick smoke test
#
# 102 instances (results/{nusmv_figure3_20260923,alphabet_1k_3k_20260924,
# eq_family_20260924}/instances.tsv), 10 engines, REPS independent passes per
# engine (pass 1 runs every instance; later passes re-time only what that engine
# decided in pass 1 unless REPEAT_UNDECIDED=1), TIMEOUT seconds end to end per run,
# larger family members skipped after a timeout or size limit within a pass.
# LANES engines run concurrently (default 1 = no contention: use this for the
# paper on a quiet machine). Writes OUT/machine.txt (hardware, OS, tool
# versions, git commit), OUT/<engine>/rep<k>.jsonl, and OUT/summary.md.
# Run from brasp/. Needs: sbt-built jar, ../abc/abc, ../aaltaf/aaltaf, Lisa
# (scripts/ltlf_solvers/install.sh), and NuSMV (../nusmv/bin/NuSMV or PATH).
set -u
cd "$(dirname "$0")/.."
OUT=${1:?usage: rerun_figure2.sh OUT_DIR}
REPS=${REPS:-3}
TIMEOUT=${TIMEOUT:-900}
LANES=${LANES:-1}
REPEAT_UNDECIDED=${REPEAT_UNDECIDED:-0}  # 1 = also repeat pass-1 timeouts/failures
ENGINES=${ENGINES:-}  # e.g. "aalta lisa" re-runs only these engines into an existing OUT
export RASP_MEMORY_LIMIT_GB=${RASP_MEMORY_LIMIT_GB:-6}  # solver killed above this RSS -> memory_limit
HEAP=${HEAP:-4g}
JAR=${JAR:-target/scala-3.5.1/brasp-verification.jar}
NUSMV=${NUSMV:-$(command -v NuSMV || echo ../nusmv/bin/NuSMV)}
mkdir -p "$OUT"

# --- inputs and expected verdicts ------------------------------------------------
cat results/nusmv_figure3_20260923/instances.tsv results/alphabet_1k_3k_20260924/instances.tsv \
    results/eq_family_20260924/instances.tsv > "$OUT/instances.tsv"
cat results/nusmv_figure3_20260923/reference.jsonl results/alphabet_1k_3k_20260924/reference.jsonl \
    results/elim_cover_20260924/reference.jsonl > "$OUT/reference.jsonl"
if [ -n "${LIMIT:-}" ]; then head -n "$LIMIT" "$OUT/instances.tsv" > "$OUT/i.tmp" && mv "$OUT/i.tmp" "$OUT/instances.tsv"; fi
IN=$(cut -f3 "$OUT/instances.tsv" | tr "\n" " ")
echo "$(wc -l < "$OUT/instances.tsv") instances, $REPS passes, ${TIMEOUT}s, $LANES lane(s)"

# --- machine record -----------------------------------------------------------------
MACHINE=machine.txt
[ -n "$ENGINES" ] && [ -f "$OUT/machine.txt" ] && MACHINE="machine_resume_$(date +%Y%m%d%H%M).txt"
sbt -batch assembly > "$OUT/build.log" 2>&1 || { echo "build failed, see $OUT/build.log"; exit 1; }
{
  echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "git: $(git rev-parse HEAD) $(git status --porcelain | wc -l | tr -d ' ') uncommitted path(s)"
  echo "os: $(uname -srm)"
  if command -v sysctl > /dev/null && sysctl -n machdep.cpu.brand_string > /dev/null 2>&1; then
    echo "cpu: $(sysctl -n machdep.cpu.brand_string), $(sysctl -n hw.physicalcpu) physical / $(sysctl -n hw.ncpu) logical cores"
    echo "memory: $(( $(sysctl -n hw.memsize) / 1073741824 )) GiB"
    echo "os version: $(sw_vers -productVersion 2> /dev/null)"
  else
    echo "cpu: $(lscpu | sed -n 's/^Model name: *//p'), $(nproc) cores"
    echo "memory: $(free -g | awk '/Mem:/ {print $2}') GiB"
  fi
  echo "java: $(java -version 2>&1 | head -1)"
  echo "jar sha256: $(shasum -a 256 "$JAR" | cut -d' ' -f1)"
  echo "abc: $(git -C ../abc rev-parse HEAD 2> /dev/null)"
  echo "aaltaf: $(git -C ../aaltaf rev-parse HEAD 2> /dev/null)"
  echo "nusmv: $("$NUSMV" -h 2>&1 | head -1)"
  echo "settings: REPS=$REPS TIMEOUT=$TIMEOUT LANES=$LANES HEAP=$HEAP REPEAT_UNDECIDED=$REPEAT_UNDECIDED"
  echo "load at start: $(uptime | sed 's/.*load average[s]*: //')"
  echo "engines: ${ENGINES:-all}; memory limit: ${RASP_MEMORY_LIMIT_GB} GB"
} > "$OUT/$MACHINE"
cat "$OUT/$MACHINE"

# --- engines ------------------------------------------------------------------------
COMMON="--timeout $TIMEOUT --skip-after-failure --reference $OUT/reference.jsonl"
engine() {  # name, then the command for one pass writing to $REC (reads $MAN and $INS)
  local name=$1; shift
  if [ -n "$ENGINES" ] && ! echo " $ENGINES " | grep -q " $name "; then return 0; fi
  mkdir -p "$OUT/$name"
  for k in $(seq 1 "$REPS"); do
    REC="$OUT/$name/rep$k.jsonl"
    MAN="$OUT/instances.tsv"
    if [ "$k" -gt 1 ] && [ "$REPEAT_UNDECIDED" = 0 ]; then
      # Passes 2.. re-time only what pass 1 decided: repeating a 900 s timeout
      # costs the most and changes no count (a pass-1 timeout stays undecided).
      MAN="$OUT/$name/decided_rep1.tsv"
      python3 - "$OUT/instances.tsv" "$OUT/$name/rep1.jsonl" > "$MAN" <<'PY'
import json, sys
from pathlib import Path
done = {Path(json.loads(l)["input"]).name for l in open(sys.argv[2]) if l.strip()
        and json.loads(l).get("status") in ("empty", "nonempty")}
for line in open(sys.argv[1]):
    if line.split("\t")[1] in done:
        sys.stdout.write(line)
PY
      [ -s "$MAN" ] || { : > "$REC"; continue; }
    fi
    INS=$(cut -f3 "$MAN" | tr "\n" " ")
    eval "$@" > "$OUT/$name/rep$k.log" 2>&1
  done
  echo "finished $name"
}
run_engines() {
  engine direct-abc "python3 scripts/direct_circuit.py \$INS --jar $JAR --timeout $TIMEOUT --repetitions 1 --heap $HEAP \
      --reference $OUT/reference.jsonl --out $OUT/direct-abc/out\$k && cp $OUT/direct-abc/out\$k/records.jsonl \$REC" &
  wait_lanes
  engine elim-abc "python3 scripts/circuit_one_variable_baseline.py --manifest \$MAN --jar $JAR --abc ../abc/abc \
      --repetitions 1 --heap $HEAP $COMMON --out \$REC" &
  wait_lanes
  engine direct-nusmv "python3 scripts/nusmv_circuit.py \$INS --engine bdd --nusmv $NUSMV --jar $JAR --timeout $TIMEOUT --heap $HEAP \
      --reference $OUT/reference.jsonl --out $OUT/direct-nusmv/out\$k && cp $OUT/direct-nusmv/out\$k/bdd/records.jsonl \$REC" &
  wait_lanes
  engine aalta "python3 scripts/ltlf_solver_baseline.py \$INS --jar $JAR --solver aalta --repetitions 1 --witness $COMMON --out \$REC" &
  wait_lanes
  engine circuit-nusmv-kind "python3 scripts/nusmv_circuit.py \$INS --engine kind --nusmv $NUSMV --jar $JAR --timeout $TIMEOUT --heap $HEAP \
      --reference $OUT/reference.jsonl --out $OUT/circuit-nusmv-kind/out\$k && cp $OUT/circuit-nusmv-kind/out\$k/kind/records.jsonl \$REC" &
  wait_lanes
  engine elim-nusmv-bdd "python3 scripts/nusmv_baseline.py --manifest \$MAN --nusmv $NUSMV --jar $JAR --engine bdd \
      --repetitions 1 --heap $HEAP $COMMON --out \$REC" &
  wait_lanes
  engine lisa "python3 scripts/ltlf_solver_baseline.py \$INS --jar $JAR --solver lisa --lisa-args='-nap 1000' --repetitions 1 $COMMON --out \$REC" &
  wait_lanes
  engine elim-nusmv-bmc "python3 scripts/nusmv_baseline.py --manifest \$MAN --nusmv $NUSMV --jar $JAR --engine bmc \
      --repetitions 1 --heap $HEAP $COMMON --out \$REC" &
  wait_lanes
  # Added 2026-12-09: the two remaining LTLf solvers (binaries in ~/opt/ltlf-solvers/prefix/bin).
  engine lydia "python3 scripts/ltlf_solver_baseline.py \$INS --jar $JAR --solver lydia --repetitions 1 $COMMON --out \$REC" &
  wait_lanes
  engine black "python3 scripts/ltlf_solver_baseline.py \$INS --jar $JAR --solver black --repetitions 1 --witness $COMMON --out \$REC" &
  wait
}
wait_lanes() { while [ "$(jobs -rp | wc -l)" -ge "$LANES" ]; do sleep 5; done; }
run_engines

# --- summary ------------------------------------------------------------------------
python3 - "$OUT" <<'EOF'
import json, statistics, sys
from pathlib import Path
out = Path(sys.argv[1])
names = [l.split('\t')[1] for l in (out / 'instances.tsv').read_text().splitlines() if l.strip()]
lines = ['| Engine | Decided (all passes agree) | Disagreeing verdicts | Wrong vs reference |', '| --- | ---: | ---: | ---: |']
for engine in sorted(p for p in out.iterdir() if p.is_dir()):
    passes = []
    for rep in sorted(engine.glob('rep*.jsonl')):
        records = {}
        for line in rep.read_text().splitlines():
            r = json.loads(line)
            records[Path(r['input']).name] = r
        passes.append(records)
    if not passes:
        continue
    decided = disagree = wrong = 0
    for name in names:
        statuses = {p.get(name, {}).get('status') for p in passes}
        if statuses <= {'empty', 'nonempty'} and len(statuses) == 1:
            decided += 1
            if any(p.get(name, {}).get('matches_expected') is False for p in passes):
                wrong += 1
        elif len(statuses & {'empty', 'nonempty'}) == 2:
            disagree += 1
    lines.append(f'| {engine.name} | {decided} | {disagree} | {wrong} |')
(out / 'summary.md').write_text('\n'.join(lines) + '\n')
print('\n'.join(lines))
EOF
