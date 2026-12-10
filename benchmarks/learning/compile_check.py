#!/usr/bin/env python3
"""Compile every learned C-RASP program into a softmax transformer and check it.

    python3 benchmarks/learning/compile_check.py --out benchmarks/learning/results/compile-check-20261209.jsonl

Runs `rasp crasp compile P --check-length 6` on the learned C-RASP programs of the
FLaRe and Classic sweep (results/nopast-20261203/programs) and of the Expressivity
sweep (benchmarks/literature/results/programs-crasp-20261203). The command builds the
transformer (Yang and Chiang's construction, with a periodic position encoding for
`%` and attention heads with a relative position bias for `#<`) and compares it with
the reference evaluator on every word up to length 6 and on 50 random words of length
up to 300. One JSON line per program: exit code (0 agree, 1 unsupported, 2 disagree),
the model summary line and the time (check_length is recorded when it is not the default 6). Recorded programs are skipped, so a run resumes;
a program whose check ran into the 600 s limit (exit -1) is tried again, so that a second
run with a smaller --check-length (for large alphabets) completes the file.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DIRS = [HERE / 'results/nopast-20261203/programs', ROOT / 'benchmarks/literature/results/programs-crasp-20261203']


def check(program, length):
    start = time.monotonic()
    try:
        done = subprocess.run([str(ROOT / 'rasp'), 'crasp', 'compile', str(program), '--check-length', str(length)],
                              capture_output=True, text=True, cwd=ROOT, timeout=600)
        code, out, err = done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired:
        code, out, err = -1, '', 'timeout'
    summary = next((l for l in err.splitlines() if l.startswith('transformer:')), '')
    return {'program': str(program.relative_to(ROOT)), 'exit': code, **({'check_length': length} if length != 6 else {}), 'summary': summary,
            'stdout': out.strip().splitlines()[-1:] , 'stderr_tail': err.strip().splitlines()[-2:],
            'seconds': round(time.monotonic() - start, 2)}


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--check-length', type=int, default=6, help='compare on every word up to this length')
    args = p.parse_args()
    programs = [f for d in DIRS for f in sorted(d.glob('*.crasp'))]
    kept = [json.loads(l) for l in args.out.read_text().splitlines() if l.strip()] if args.out.exists() else []
    kept = [r for r in kept if r['exit'] in (0, 1, 2)]  # checks that ran into the time limit are repeated
    if args.out.exists():
        args.out.write_text(''.join(json.dumps(r) + '\n' for r in kept))
    done = {r['program'] for r in kept}
    todo = [f for f in programs if str(f.relative_to(ROOT)) not in done]
    print(f'{len(programs)} programs, {len(todo)} to check', file=sys.stderr)
    with args.out.open('a') as out, ThreadPoolExecutor(args.jobs) as pool:
        for r in pool.map(lambda f: check(f, args.check_length), todo):
            out.write(json.dumps(r) + '\n')
            out.flush()
    rows = [json.loads(l) for l in args.out.read_text().splitlines() if l.strip()]
    print(f"{len(rows)} programs: {sum(r['exit'] == 0 for r in rows)} compile and agree with the evaluator, "
          f"{sum(r['exit'] == 1 for r in rows)} unsupported, {sum(r['exit'] == 2 for r in rows)} disagree, "
          f"{sum(r['exit'] not in (0, 1, 2) for r in rows)} errors")


if __name__ == '__main__':
    main()
