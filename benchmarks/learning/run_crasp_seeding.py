#!/usr/bin/env python3
"""Run the C-RASP passive-learning benchmark (crasp RunPL, the source of
crasp/result.md) with and without the hand-written warm-start seeds, so the
paper can report seeded and unseeded results separately.

Thirteen of the 30 RunPL targets start from a hand-written program
(piecewise-testtable-2..10, tomita-4, tomita-7, anbncn, next_max, next_all).
This script runs those targets (or --targets) twice, with `--warmStart true`
and `--warmStart false`, and writes one CSV per mode plus a side-by-side
markdown table. RunPL's "ok" column only says the search returned a program;
the table reports `fits_train` (train accuracy 1.0) instead.

RunPL writes scratch files under ./cegis, so each target runs in a temporary
directory and never touches the committed crasp/cegis/ files. Each target gets
its own JVM, killed --timeout + 30 s after it starts.

  python3 benchmarks/learning/run_crasp_seeding.py --timeout 300 \\
      --out benchmarks/learning/results/crasp_seeding
"""
import argparse
import csv
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
EXTRA = {'next_max': ['--minLen', '2'], 'next_all': ['--minLen', '2']}  # their generators need |w| >= 2
SEEDED = ['piecewise-testtable-%d' % k for k in range(2, 11)] + ['tomita-4', 'tomita-7', 'anbncn', 'next_max',
                                                                  'next_all']


def run(mode, args, out_csv, prog_dir):
    """One JVM per target with a hard wall-clock limit: RunPL's own timeout
    cannot stop its search thread, which keeps running (and competing for
    CPU with the next target) after the timeout row is written."""
    import rasp
    header, rows = None, []
    log = (out_csv.parent / f'log-warmstart-{mode}.txt').open('w')
    for target in args.targets:
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / 'cegis').mkdir()
            part = Path(work) / 'part.csv'
            cmd = ['java', '-Xss16m', '-cp', rasp.classpath('crasp'), 'pl',
                   '--examplesDir', str(ROOT / 'crasp' / 'examples'), '--targets', target,
                   '--warmStart', mode, '--out', str(part), '--progDir', str(prog_dir),
                   '--seed', str(args.seed), '--iters', str(args.iters), '--timeoutMs', str(args.timeout * 1000)
                   ] + EXTRA.get(target, [])
            log.write(f'=== {target}\n')
            log.flush()
            seeded = str(mode == 'true' and target in SEEDED).lower()
            try:
                subprocess.run(cmd, cwd=work, stdout=log, stderr=subprocess.STDOUT, timeout=args.timeout + 30)
                lines = part.read_text().splitlines()
                header, row = lines[0], lines[1]
                if row.split(',')[4:7] == ['0', '0', 'false'] and row.split(',')[1] == 'false':
                    row = f'{target},false,0.0,0.0,0,0,error,{seeded},false'  # skipped or crashed; see log
            except subprocess.TimeoutExpired:
                row = f'{target},false,0.0,0.0,0,0,true,{seeded},false'
            except (FileNotFoundError, IndexError):
                row = f'{target},false,0.0,0.0,0,0,error,{seeded},false'  # crashed; see log
            rows.append(row)
            print(f'  warmStart={mode} {row}', flush=True)
    log.close()
    header = header or 'target,ok,train_acc,eval_acc,learn_ms,program_size,timeout,seeded,fits_train'
    out_csv.write_text('\n'.join([header] + rows) + '\n')


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--targets', nargs='+', default=SEEDED)
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--iters', type=int, default=80000)
    p.add_argument('--timeout', type=int, default=300, help='seconds per target (RunPL default 300)')
    p.add_argument('--out', type=Path, default=HERE / 'results' / 'crasp_seeding')
    p.add_argument('--modes', nargs='+', default=['true', 'false'], choices=['true', 'false'])
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for mode in args.modes:
        out_csv = args.out / f'warmstart-{mode}.csv'
        run(mode, args, out_csv, args.out / f'programs-warmstart-{mode}')
    rows = {}
    for mode in ('true', 'false'):
        path = args.out / f'warmstart-{mode}.csv'
        if path.exists():
            for r in csv.DictReader(path.open()):
                rows.setdefault(r['target'], {})[mode] = r
    lines = ['| Target | Seeded: fits | Seeded: eval acc | Seeded: time (s) | Unseeded: fits | Unseeded: eval acc | '
             'Unseeded: time (s) |', '|---|---|---|---|---|---|---|']
    for t in args.targets:
        cells = []
        for mode in ('true', 'false'):
            r = rows.get(t, {}).get(mode)
            if r is None:
                cells += ['—'] * 3
            else:
                fits = {'true': 'timeout', 'error': 'error'}.get(r['timeout']) or (
                    'yes' if r.get('fits_train') == 'true' else 'no')
                secs = {'true': f'>{args.timeout}', 'error': '—'}.get(r['timeout']) or f"{int(r['learn_ms']) / 1000:.1f}"
                cells += [fits, f"{float(r['eval_acc']):.4f}", secs]
        lines.append(f'| {t} | ' + ' | '.join(cells) + ' |')
    (args.out / 'seeded_vs_unseeded.md').write_text('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    sys.exit(main())
