#!/usr/bin/env python3
"""Learn -> score -> verify on the literature benchmarks (paper RQ3).

For every language that has a reference program for a learner, and every
seed: learn from the first --train-size words of train.csv, score the saved
program on test.csv (lengths 21-60, never seen in training), then check it
against the reference program with `rasp <learner> verify equivalent`
(ABC for B-RASP, Kind2 for C-RASP). One JSON record per run is appended to
--results; runs already recorded there are skipped, so the sweep resumes.

    python3 benchmarks/literature/run_learning.py --jobs 4
    python3 benchmarks/literature/run_learning.py --languages tomita-4 --seeds 1
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from languages import BY_NAME  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RASP = ROOT / 'rasp'
LEARN_STATUS = {0: 'fits', 2: 'exhausted', 1: 'error'}
VERDICTS = {0: 'PROVED', 2: 'NOT PROVED', 3: 'UNKNOWN', 1: 'ERROR'}


def timed(command: list[str], timeout: float) -> tuple[int | None, float, str, str]:
    start = time.monotonic()
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, time.monotonic() - start, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return None, time.monotonic() - start, '', ''


def run_one(args, name: str, learner: str, seed: int) -> dict:
    language = BY_NAME[name]
    work = args.work / f'{name}.{learner}.s{seed}'
    work.mkdir(parents=True, exist_ok=True)
    train = work / 'train.csv'
    lines = (args.data / name / 'train.csv').read_text().splitlines()
    train.write_text('\n'.join(lines[:args.train_size] if args.train_size else lines) + '\n')
    program = args.programs / f'{name}.{learner}.s{seed}.{learner}'
    program.parent.mkdir(parents=True, exist_ok=True)
    reference = HERE / 'programs' / learner / f'{name}.{learner}'
    command = [str(RASP), learner, 'learn', '--data', str(train), '--alphabet', ','.join(language.alphabet),
               '--out', str(program), '--seed', str(seed), '--iters', str(args.iters),
               '--restarts', str(args.restarts)]
    command += (['--slots', str(args.slots), '--depth', str(args.depth)] if learner == 'brasp'
                else ['--bools', str(args.bools), '--counts', str(args.counts)])
    record = {'language': name, 'learner': learner, 'seed': seed, 'train_words': min(len(lines), args.train_size or len(lines)),
              'iters': args.iters, 'restarts': args.restarts}
    code, seconds, _, stderr = timed(command, args.learn_timeout)
    record['learn_status'] = 'timeout' if code is None else LEARN_STATUS.get(code, f'exit {code}')
    record['learn_seconds'] = round(seconds, 2)
    record['learn_log'] = stderr.strip().splitlines()[-1:] if stderr.strip() else []
    if not program.exists():
        return record
    record['program'] = str(program.relative_to(ROOT)) if program.is_relative_to(ROOT) else str(program)
    code, seconds, stdout, stderr = timed([str(RASP), learner, 'score', str(program),
                                          str(args.data / name / 'test.csv'), '--json'], 600)
    record['test'] = json.loads(stdout) if code == 0 else {'error': (stderr.strip().splitlines() or ['?'])[-1]}
    verify(args, record, learner, reference, program)
    return record


def verify(args, record: dict, learner: str, reference: Path, program: Path) -> None:
    """Equivalence with the reference. The literature languages exclude the empty
    word, so B-RASP compares nonempty words (--nonempty); whether the two programs
    also agree on the empty word is recorded separately."""
    extra = ['--nonempty'] if learner == 'brasp' else []
    code, seconds, stdout, stderr = timed([str(RASP), learner, 'verify', 'equivalent', str(reference), str(program),
                                          '--timeout', str(args.verify_timeout), *extra], args.verify_timeout + 120)
    record['verify'] = 'TIMEOUT' if code is None else VERDICTS.get(code, f'exit {code}')
    record['verify_seconds'] = round(seconds, 2)
    record.pop('verify_log', None)
    if code not in (0, 2):
        record['verify_log'] = (stderr.strip().splitlines() or [''])[-3:]
    if learner == 'brasp':
        code, _, _, _ = timed([str(RASP), learner, 'verify', 'equivalent', str(reference), str(program),
                               '--timeout', str(args.verify_timeout)], args.verify_timeout + 120)
        record['verify_with_empty_word'] = 'TIMEOUT' if code is None else VERDICTS.get(code, f'exit {code}')


def reverify(args) -> int:
    """Recompute the verification fields of every recorded run (e.g. after a verifier fix)."""
    records = [json.loads(line) for line in args.results.read_text().splitlines()]
    def one(record):
        if 'program' in record:
            learner = record['learner']
            verify(args, record, learner, HERE / 'programs' / learner / f"{record['language']}.{learner}",
                   ROOT / record['program'] if not Path(record['program']).is_absolute() else Path(record['program']))
        return record
    with ThreadPoolExecutor(args.jobs) as pool:
        records = list(pool.map(one, records))
    args.results.write_text(''.join(json.dumps(r) + '\n' for r in records))
    print(f'reverified {sum("program" in r for r in records)} runs')
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--languages', nargs='+', help='default: every language with a reference program')
    p.add_argument('--learners', nargs='+', default=['brasp', 'crasp'], choices=['brasp', 'crasp'])
    p.add_argument('--seeds', nargs='+', type=int, default=[1, 2, 3])
    p.add_argument('--train-size', type=int, default=300)
    p.add_argument('--iters', type=int, default=20000)
    p.add_argument('--restarts', type=int, default=5)
    p.add_argument('--slots', type=int, default=6)
    p.add_argument('--depth', type=int, default=2)
    p.add_argument('--bools', type=int, default=4)
    p.add_argument('--counts', type=int, default=3)
    p.add_argument('--learn-timeout', type=int, default=1800)
    p.add_argument('--verify-timeout', type=int, default=300)
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--data', type=Path, default=HERE / 'data')
    p.add_argument('--results', type=Path, default=HERE / 'results/learning.jsonl')
    p.add_argument('--programs', type=Path, default=HERE / 'results/programs')
    p.add_argument('--work', type=Path, default=HERE / 'results/work')
    p.add_argument('--reverify', action='store_true', help='only recompute verification for recorded runs')
    args = p.parse_args(argv)
    if args.reverify:
        return reverify(args)
    done = set()
    if args.results.exists():
        for line in args.results.read_text().splitlines():
            r = json.loads(line)
            done.add((r['language'], r['learner'], r['seed']))
    jobs = []
    for learner in args.learners:
        for reference in sorted((HERE / 'programs' / learner).glob(f'*.{learner}')):
            name = reference.stem
            if args.languages and name not in args.languages:
                continue
            jobs += [(name, learner, s) for s in args.seeds if (name, learner, s) not in done]
    print(f'{len(jobs)} runs to do ({len(done)} already recorded)', flush=True)
    # Build once up front: parallel jobs would otherwise race to rebuild after a source change.
    for learner in args.learners:
        if subprocess.run([str(RASP), 'build', learner]).returncode:
            print(f'{learner} build failed', file=sys.stderr)
            return 1
    args.results.parent.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    with ThreadPoolExecutor(args.jobs) as pool, args.results.open('a') as out:
        futures = {pool.submit(run_one, args, *job): job for job in jobs}
        for future in as_completed(futures):
            record = future.result()
            with lock:
                out.write(json.dumps(record) + '\n')
                out.flush()
            acc = record.get('test', {}).get('accuracy')
            print(f"{record['language']:28} {record['learner']} s{record['seed']} {record['learn_status']:9} "
                  f"test {acc if acc is not None else '-'}  verify {record.get('verify', '-')}", flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
