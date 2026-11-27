#!/usr/bin/env python3
"""Summarize run_flare.py results as a markdown table (and optionally CSV).

One row per (language, learner): number of runs, how many fit the training
sample, mean and spread of held-out accuracy, how many were verified
equivalent to the reference, mean learning time and program size. "Fits" and
"verified" are reported separately: a perfect sample fit is not a proof.

  python3 benchmarks/learning/summarize.py --data benchmarks/learning/classic \\
      benchmarks/learning/results/reduced-20261127/classic.jsonl
"""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean, pstdev
import sys

HERE = Path(__file__).resolve().parent
LEARNERS = ['brasp', 'crasp', 'rpni']


def fmt_acc(values):
    if not values:
        return '—'
    if len(values) == 1:
        return f'{values[0]:.3f}'
    return f'{mean(values):.3f} ± {pstdev(values):.3f}'


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('results', nargs='+', type=Path)
    p.add_argument('--data', type=Path, default=HERE / 'flare', help='suite folder with manifest.json')
    p.add_argument('--split', default='test', help='held-out split for the accuracy column')
    p.add_argument('--csv', type=Path)
    args = p.parse_args()
    manifest = json.loads((args.data / 'manifest.json').read_text())['languages']
    groups = {}
    for path in args.results:
        for line in path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                groups.setdefault((r['language'], r['learner']), []).append(r)
    rows = []
    for lang in sorted(manifest):
        meta = manifest[lang]
        for learner in LEARNERS:
            runs = groups.get((lang, learner))
            if not runs:
                continue
            accs = [r[args.split]['accuracy'] for r in runs
                    if isinstance(r.get(args.split), dict) and 'accuracy' in r[args.split]]
            verified = [r['verify']['verdict'] for r in runs if 'verify' in r]
            rows.append({
                'language': lang, 'class': meta.get('chomsky', ''),
                'star_free': {True: 'yes', False: 'no'}.get(meta.get('star_free'), '?'),
                'learner': learner, 'runs': len(runs),
                'fits': sum(r.get('learn_status') == 'fits' for r in runs),
                'accuracy': fmt_acc(accs),
                'verified': f"{verified.count('PROVED')}/{len(verified)}" if verified else '—',
                'unknown': verified.count('UNKNOWN') if verified else '',
                'seconds': f"{mean(r.get('learn_seconds', 0) for r in runs):.1f}",
                'size': f"{mean(r.get('program_lines', 0) for r in runs):.0f}" if any(
                    'program_lines' in r for r in runs) else '—',
            })
    head = ['Language', 'Class', 'Star-free', 'Learner', 'Runs', 'Fits sample', f'{args.split} accuracy',
            'Verified', 'Learn (s)', 'Size']
    keys = ['language', 'class', 'star_free', 'learner', 'runs', 'fits', 'accuracy', 'verified', 'seconds', 'size']
    print('| ' + ' | '.join(head) + ' |')
    print('|' + '---|' * len(head))
    for row in rows:
        print('| ' + ' | '.join(str(row[k]) for k in keys) + ' |')
    print()
    print('Size: lines for B-RASP/C-RASP programs, states for RPNI DFAs. Verified: PROVED / runs with a reference. '
          'B-RASP is verified with ABC (circuit route), C-RASP with Kind2, RPNI by exact DFA product search '
          'against the generator automaton.')
    if args.csv:
        with args.csv.open('w', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else keys)
            writer.writeheader()
            writer.writerows(rows)
    return 0


if __name__ == '__main__':
    sys.exit(main())
