#!/usr/bin/env python3
"""Counterexample-guided synthesis (`rasp <learner> synthesize`) on every
language of a suite that has a reference program for the learner.

Each run starts from the same 300 training words as run_flare.py (empty word
dropped for C-RASP), learns, verifies equivalence with the reference, adds the
decoded counterexample, and repeats for up to --rounds rounds. One JSON record
per (language, learner, seed), with every round's record from --log.

  python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/classic \\
      --learners brasp crasp --seeds 1 2 3 4 5 --results results/synth/classic.jsonl
"""
import argparse
import json
import os
import signal
from pathlib import Path
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RASP = ROOT / 'rasp'
OUTCOME = {0: 'PROVED', 2: 'NOT PROVED', 3: 'UNKNOWN'}


def reference_for(manifest, lang, learner):
    ref = manifest['languages'][lang].get('reference', {}).get(learner)
    if ref is None and (HERE / 'reference' / f'{lang}.{learner}').exists():
        ref = (HERE / 'reference' / f'{lang}.{learner}').relative_to(ROOT)
    return ROOT / ref if ref else None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--data', type=Path, default=HERE / 'flare')
    p.add_argument('--languages', nargs='+')
    p.add_argument('--learners', nargs='+', default=['brasp', 'crasp'], choices=['brasp', 'crasp'])
    p.add_argument('--seeds', nargs='+', type=int, default=[1])
    p.add_argument('--train-size', type=int, default=300)
    p.add_argument('--rounds', type=int, default=10)
    p.add_argument('--iters', type=int, default=20000)
    p.add_argument('--restarts', type=int, default=5)
    p.add_argument('--verify-timeout', type=int, default=600)
    p.add_argument('--timeout', type=int, default=4 * 3600, help='seconds per synthesize run')
    p.add_argument('--results', type=Path, required=True)
    p.add_argument('--programs', type=Path)
    p.add_argument('--no-counterexamples', action='store_true',
                   help='ablation: run the same loop without adding counterexamples (every round only '
                        'changes the seed)')
    args = p.parse_args()
    manifest = json.loads((args.data / 'manifest.json').read_text())
    languages = args.languages or sorted(manifest['languages'])
    programs = args.programs or args.results.parent / 'programs'
    programs.mkdir(parents=True, exist_ok=True)
    args.results.parent.mkdir(parents=True, exist_ok=True)
    with args.results.open('a') as out, tempfile.TemporaryDirectory() as tmp:
        for lang in languages:
            alphabet = manifest['languages'][lang]['alphabet']
            for learner in args.learners:
                reference = reference_for(manifest, lang, learner)
                if reference is None:
                    continue
                for seed in args.seeds:
                    rows = [l for l in (args.data / lang / 'train.csv').read_text().splitlines() if l.strip()]
                    if learner == 'crasp':
                        rows = [r for r in rows if r.strip() not in ('+,', '-,')]
                    train = Path(tmp) / 'train.csv'
                    train.write_text('\n'.join(rows[:args.train_size]) + '\n')
                    log = Path(tmp) / 'rounds.jsonl'
                    program = programs / f'{lang}.{learner}.s{seed}.{learner}'
                    cmd = [str(RASP), learner, 'synthesize', '--data', str(train), '--alphabet', alphabet,
                           '--reference', str(reference), '--out', str(program), '--log', str(log),
                           '--seed', str(seed), '--iters', str(args.iters), '--restarts', str(args.restarts),
                           '--rounds', str(args.rounds), '--timeout', str(args.verify_timeout)]
                    if args.no_counterexamples:
                        cmd.append('--no-counterexamples')
                    start = time.monotonic()
                    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                            start_new_session=True)
                    try:
                        stdout, stderr = proc.communicate(timeout=args.timeout)
                        outcome = OUTCOME.get(proc.returncode, 'error')
                        tail = stdout.strip().splitlines()[-1:] + stderr.strip().splitlines()[-1:]
                    except subprocess.TimeoutExpired:
                        # Kill the whole group: rasp's learner JVM and Kind2 outlive the wrapper otherwise.
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.communicate()
                        outcome, tail = 'timeout', []
                    rounds = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
                    record = {'language': lang, 'learner': learner, 'seed': seed, 'outcome': outcome,
                              'rounds': len(rounds), 'counterexamples': [r['counterexample'] for r in rounds
                                                                         if 'counterexample' in r],
                              'seconds': round(time.monotonic() - start, 2),
                              'first_round': rounds[0] if rounds else None, 'log': rounds,
                              'reference': str(reference.relative_to(ROOT)), 'tail': tail,
                              'iters': args.iters, 'restarts': args.restarts, 'train_words': len(rows[:args.train_size]),
                              'no_counterexamples': args.no_counterexamples}
                    out.write(json.dumps(record) + '\n')
                    out.flush()
                    print(f"{lang:24} {learner} s{seed} {outcome:10} rounds={len(rounds)} "
                          f"cex={record['counterexamples']} {record['seconds']}s", flush=True)


if __name__ == '__main__':
    main()
