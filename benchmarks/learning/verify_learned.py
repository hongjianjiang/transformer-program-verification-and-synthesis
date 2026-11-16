#!/usr/bin/env python3
"""Check every learned FLaRe program that has a reference program.

    python3 benchmarks/learning/verify_learned.py

For each saved program under results/ whose language has reference/<lang>.<learner>,
runs `rasp <learner> verify equivalent reference program` --repetitions times and
records the verdict and the median wall time (including JVM start-up) in
results/verification.jsonl, then prints a Markdown table.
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
ROOT = HERE.parents[1]
VERDICTS = {0: 'PROVED', 2: 'NOT PROVED', 3: 'UNKNOWN', 1: 'ERROR'}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--repetitions', type=int, default=3)
    p.add_argument('--out', type=Path, default=HERE / 'results/verification.jsonl')
    args = p.parse_args(argv)
    rows = []
    for program in sorted((HERE / 'results').rglob('*.s[0-9]*.*rasp')):
        language, learner = program.name.split('.')[0], program.suffix.lstrip('.')
        reference = HERE / 'reference' / f'{language}.{learner}'
        if not reference.exists():
            continue
        config = program.parent.name if program.parent.name != 'programs' else 'pilot'
        verdicts, times = set(), []
        for _ in range(args.repetitions):
            start = time.monotonic()
            code = subprocess.run([str(ROOT / 'rasp'), learner, 'verify', 'equivalent', str(reference), str(program)],
                                  capture_output=True, text=True).returncode
            times.append(time.monotonic() - start)
            verdicts.add(VERDICTS.get(code, f'exit {code}'))
        rows.append({'language': language, 'learner': learner, 'config': config,
                     'program': str(program.relative_to(ROOT)), 'verdict': '/'.join(sorted(verdicts)),
                     'median_seconds': round(statistics.median(times), 2), 'repetitions': args.repetitions})
    args.out.write_text(''.join(json.dumps(r) + '\n' for r in rows))
    print('| Language | Learner | Run | Verdict | Median s |\n| --- | --- | --- | --- | ---: |')
    for r in rows:
        run = f"{r['config']} {Path(r['program']).name.split('.')[-2]}"
        print(f"| {r['language']} | {r['learner']} | {run} | {r['verdict']} | {r['median_seconds']} |")
    return 0


if __name__ == '__main__':
    sys.exit(main())
