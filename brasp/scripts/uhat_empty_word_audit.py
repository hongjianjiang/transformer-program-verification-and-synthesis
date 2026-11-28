#!/usr/bin/env python3
"""Empty-word audit of learned-vs-specification pairs.

The old `--equivalent ... --run-abc` jar path decided equivalence over
nonempty words only, so a PROVED verdict there is sound exactly when the two
programs also agree on the empty word. This script pairs every learned
program under RESULTS (task name = file name up to `__` or `.brasp`) with every
specification of that name under SPECS, evaluates both on the empty word in
one JVM (brasp.synthesis.EmptyWord), and reports each disagreeing pair.

    python3 scripts/uhat_empty_word_audit.py --results results --specs examples/brasp \\
        --out results/uhat_empty_word_audit.csv
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def task_of(path: Path) -> str:
    return path.name.split('__')[0].removesuffix('.brasp')


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--results', type=Path, required=True)
    p.add_argument('--specs', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    specs = defaultdict(list)
    for s in sorted(args.specs.rglob('*.brasp')):
        specs[s.stem].append(s)
    learned = [f for f in sorted(args.results.rglob('*.brasp')) if task_of(f) in specs]
    paths = sorted({str(f) for f in learned} | {str(s) for f in learned for s in specs[task_of(f)]})
    sys.path.insert(0, str(ROOT / 'cli'))
    import rasp
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False) as handle:
        handle.write('\n'.join(paths) + '\n')
    result = subprocess.run(['java', '-Xss16m', '-cp', rasp.classpath('brasp'), 'brasp.synthesis.EmptyWord',
                             handle.name], capture_output=True, text=True, check=True)
    answer = dict(line.split('\t', 1) for line in result.stdout.splitlines())
    rows, disagree, errors = [], 0, 0
    for f in learned:
        for s in specs[task_of(f)]:
            a, b = answer[str(f)], answer[str(s)]
            status = 'error' if a.startswith('error') or b.startswith('error') else ('agree' if a == b else 'DISAGREE')
            disagree += status == 'DISAGREE'
            errors += status == 'error'
            rows.append({'learned': str(f.relative_to(args.results)), 'spec': str(s.relative_to(args.specs)),
                         'learned_empty': a, 'spec_empty': b, 'status': status})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('w', newline='') as out:
        w = csv.DictWriter(out, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f'{len(learned)} learned programs, {len(rows)} pairs: {disagree} disagree on the empty word, '
          f'{errors} errors')
    return 0


if __name__ == '__main__':
    sys.exit(main())
