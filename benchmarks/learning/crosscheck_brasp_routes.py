#!/usr/bin/env python3
"""Check every learned B-RASP program against its reference with several routes.

    python3 benchmarks/learning/crosscheck_brasp_routes.py [--out DIR] [--routes R1,R2,...]

Programs: the fitting round-1 programs of FLaRe and Classic (results/full-20261127),
the final programs of synthesis (results/synth-20261128) and the fitting programs of
the Expressivity suite (benchmarks/literature), each with its reference program.
Identical (reference, program) pairs are checked once.  For every pair and route it
runs `rasp brasp verify equivalent REFERENCE PROGRAM --route ROUTE` and records the
verdict and the wall time (including JVM start-up) in DIR/routes.jsonl; finished
(pair, route) records are kept, so an interrupted run can be resumed.  It ends with a
summary: verdicts per route, disagreements, and pairs proved by two routes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LIT = ROOT / 'benchmarks/literature'
VERDICTS = {0: 'PROVED', 2: 'NOT PROVED', 3: 'UNKNOWN'}
# circuit: direct circuit + ABC (default); one-variable: elimination + ABC;
# nusmv-circuit-bdd: direct circuit + NuSMV BDD; nusmv-bdd: elimination + NuSMV BDD.
ROUTES = ('circuit', 'one-variable', 'nusmv-circuit-bdd', 'nusmv-bdd')


def jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def pairs():
    found = {}

    def add(suite, stage, language, seed, reference, program, recorded):
        reference, program = ROOT / reference, ROOT / program
        if not (reference.is_file() and program.is_file()):
            return
        key = hashlib.sha256(reference.read_bytes() + b'\0' + program.read_bytes()).hexdigest()[:16]
        entry = found.setdefault(key, {'key': key, 'reference': str(reference.relative_to(ROOT)),
                                      'program': str(program.relative_to(ROOT)), 'uses': []})
        entry['uses'].append({'suite': suite, 'stage': stage, 'language': language, 'seed': seed,
                              'recorded': recorded})

    for suite in ('flare', 'classic'):
        for r in jsonl(HERE / f'results/full-20261127/{suite}.jsonl'):
            if r['learner'] == 'brasp' and r.get('learn_status') == 'fits' and (r.get('verify') or {}).get('reference'):
                add(suite, 'round 1', r['language'], r['seed'], r['verify']['reference'], r['program'],
                    r['verify'].get('verdict'))
        for r in jsonl(HERE / f'results/synth-20261128/{suite}.brasp.jsonl'):
            program = f"benchmarks/learning/results/synth-20261128/programs/{r['language']}.brasp.s{r['seed']}.brasp"
            add(suite, 'final', r['language'], r['seed'], r['reference'], program, r['outcome'])
    for r in jsonl(LIT / 'results/learning-20261203.jsonl'):
        if r['learner'] == 'brasp' and r.get('learn_status') == 'fits' and r.get('verify'):
            # The Expressivity suite compares nonempty words (its splits start at length 1).
            add('expressivity', 'round 1', r['language'], r['seed'],
                f"benchmarks/literature/programs/brasp/{r['language']}.brasp", r['program'], r['verify'])
    return list(found.values())


def summary(todo, done, routes):
    print(f'\n{len(todo)} distinct (reference, program) pairs')
    print('| Route | Proved | Refuted | Unknown/timeout | Median s | Max s |\n| --- | ---: | ---: | ---: | ---: | ---: |')
    for route in routes:
        rows = [done[(p['key'], route)] for p in todo if (p['key'], route) in done]
        count = lambda v: sum(r['verdict'] == v for r in rows)
        decided = [r['seconds'] for r in rows if r['verdict'] in ('PROVED', 'NOT PROVED')]
        print(f"| {route} | {count('PROVED')} | {count('NOT PROVED')} | {len(rows) - count('PROVED') - count('NOT PROVED')} "
              f"| {statistics.median(decided):.1f} | {max(decided):.1f} |" if decided else f'| {route} | 0 | 0 | {len(rows)} | | |')
    disagree, two = [], 0
    proved = [p for p in todo if any(done.get((p['key'], r), {}).get('verdict') == 'PROVED' for r in routes)]
    for p in todo:
        verdicts = {done[(p['key'], r)]['verdict'] for r in routes if (p['key'], r) in done} & {'PROVED', 'NOT PROVED'}
        if len(verdicts) > 1:
            disagree.append(p['program'])
    for p in proved:
        two += sum(done.get((p['key'], r), {}).get('verdict') == 'PROVED' for r in routes) >= 2
    recorded = sum(any(u['recorded'] not in (done.get((p['key'], routes[0]), {}).get('verdict'), None) for u in p['uses'])
                   for p in todo)
    print(f'pairs proved by some route: {len(proved)}; of these proved by at least two routes: {two}')
    print(f'pairs with contradicting verdicts between routes: {len(disagree)} {disagree[:5] or ""}')
    print(f'pairs whose {routes[0]} verdict differs from the recorded one: {recorded}')


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--out', type=Path, default=HERE / 'results/brasp-routes-20261209')
    p.add_argument('--routes', default=','.join(ROUTES))
    p.add_argument('--timeout', type=int, default=120)
    p.add_argument('--summary-only', action='store_true')
    args = p.parse_args(argv)
    routes = args.routes.split(',')
    args.out.mkdir(parents=True, exist_ok=True)
    log = args.out / 'routes.jsonl'
    done = {(r['key'], r['route']): r for r in jsonl(log)} if log.exists() else {}
    todo = pairs()
    (args.out / 'pairs.json').write_text(json.dumps(todo, indent=1) + '\n')
    if not args.summary_only:
        with log.open('a') as out:
            for i, pair in enumerate(todo, 1):
                for route in routes:
                    if (pair['key'], route) in done:
                        continue
                    cmd = [str(ROOT / 'rasp'), 'brasp', 'verify', 'equivalent', str(ROOT / pair['reference']),
                           str(ROOT / pair['program']), '--route', route, '--timeout', str(args.timeout)]
                    if all(u['suite'] == 'expressivity' for u in pair['uses']):
                        cmd.append('--nonempty')
                    start = time.monotonic()
                    try:
                        run = subprocess.run(cmd, capture_output=True, text=True, timeout=args.timeout + 60)
                        verdict = VERDICTS.get(run.returncode, f'exit {run.returncode}')
                        tail = (run.stdout + run.stderr).strip().splitlines()[-3:]
                    except subprocess.TimeoutExpired:
                        verdict, tail = 'TIMEOUT', []
                    row = {'key': pair['key'], 'route': route, 'verdict': verdict,
                           'seconds': round(time.monotonic() - start, 2), 'tail': tail}
                    done[(pair['key'], route)] = row
                    out.write(json.dumps(row) + '\n'); out.flush()
                    print(f"[{i}/{len(todo)}] {Path(pair['program']).name} {route}: {verdict} {row['seconds']}s", flush=True)
    summary(todo, done, routes)
    return 0


if __name__ == '__main__':
    sys.exit(main())
