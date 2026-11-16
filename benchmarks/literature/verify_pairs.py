#!/usr/bin/env python3
"""Inclusion and equivalence checks among the reference programs (paper RQ4).

    python3 benchmarks/literature/verify_pairs.py --repetitions 3

Each check has an expected verdict derived from the language definitions in
languages.py; it is run for C-RASP (Kind2) and, where both references exist,
for B-RASP (ABC, nonempty words, matching the datasets). Self-equivalence of
every reference is included as a baseline. Results go to
results/pairs.jsonl and a Markdown table on stdout.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
RASP = HERE.parents[1] / 'rasp'
VERDICTS = {0: 'PROVED', 2: 'NOT PROVED', 3: 'UNKNOWN', 1: 'ERROR'}

# (relation, left, right, expected): "left ⊆ right" for subset.
CHECKS = [
    # bounded-depth Dyck chain, and Dyck-1 vs a^n b^n (non-regular)
    ('subset', 'dyck1-depth-1', 'dyck1-depth-2', True),
    ('subset', 'dyck1-depth-2', 'dyck1-depth-3', True),
    ('subset', 'dyck1-depth-3', 'dyck1-depth-4', True),
    ('subset', 'dyck1-depth-4', 'dyck1-depth-12', True),
    ('subset', 'dyck1-depth-12', 'dyck-1', True),
    ('subset', 'dyck1-depth-2', 'dyck1-depth-1', False),
    ('subset', 'dyck1-depth-4', 'dyck1-depth-3', False),
    ('subset', 'dyck-1', 'dyck1-depth-12', False),
    ('subset', 'anbn', 'dyck-1', True),
    ('subset', 'dyck-1', 'anbn', False),
    # Tomita
    ('subset', 'tomita-1', 'tomita-4', True),
    ('subset', 'tomita-1', 'tomita-7', True),
    ('subset', 'tomita-2', 'tomita-4', True),
    ('subset', 'tomita-2', 'tomita-7', False),
    ('subset', 'tomita-7', 'tomita-4', False),
    # periodic (C-RASP only)
    ('subset', 'aaaa-star', 'aa-star', True),
    ('subset', 'aa-star', 'aaaa-star', False),
    # Dwyer patterns
    ('subset', 'dwyer-universality', 'dwyer-existence', True),
    ('subset', 'dwyer-absence', 'dwyer-bounded-existence-2', True),
    ('subset', 'dwyer-absence', 'dwyer-precedence', True),
    ('subset', 'dwyer-existence', 'dwyer-universality', False),
    ('subset', 'dwyer-precedence', 'dwyer-absence', False),
    # subsequences
    ('subset', 'subseq-abc', 'subseq-ab', True),
    ('subset', 'subseq-ab', 'subseq-abc', False),
    # factors
    ('subset', 'factor-aba', 'factor-abba', False),
    ('subset', 'factor-abba', 'factor-aba', False),
]


def run(language: str, relation: str, left: Path, right: Path, repetitions: int) -> tuple[str, float]:
    command = [str(RASP), language, 'verify', relation, str(left), str(right), '--timeout', '600']
    if language == 'brasp':
        command.append('--nonempty')
    verdicts, times = set(), []
    for _ in range(repetitions):
        start = time.monotonic()
        code = subprocess.run(command, capture_output=True, text=True).returncode
        times.append(time.monotonic() - start)
        verdicts.add(VERDICTS.get(code, f'exit {code}'))
    return '/'.join(sorted(verdicts)), statistics.median(times)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--repetitions', type=int, default=3)
    p.add_argument('--out', type=Path, default=HERE / 'results/pairs.jsonl')
    args = p.parse_args(argv)
    checks = list(CHECKS)
    for program in sorted((HERE / 'programs/crasp').glob('*.crasp')):
        checks.append(('equivalent', program.stem, program.stem, True))
    rows = []
    for relation, left, right, expected in checks:
        for language in ('crasp', 'brasp'):
            l, r = (HERE / 'programs' / language / f'{name}.{language}' for name in (left, right))
            if not (l.exists() and r.exists()):
                continue
            verdict, seconds = run(language, relation, l, r, args.repetitions)
            want = 'PROVED' if expected else 'NOT PROVED'
            rows.append({'language': language, 'relation': relation, 'left': left, 'right': right,
                         'expected': want, 'verdict': verdict, 'correct': verdict == want,
                         'median_seconds': round(seconds, 2), 'repetitions': args.repetitions})
            print(json.dumps(rows[-1]), flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(''.join(json.dumps(r) + '\n' for r in rows))
    wrong = [r for r in rows if not r['correct']]
    print(f'{len(rows)} checks, {len(wrong)} not as expected')
    return 1 if wrong else 0


if __name__ == '__main__':
    sys.exit(main())
