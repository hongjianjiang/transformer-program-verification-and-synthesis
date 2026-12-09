#!/usr/bin/env python3
"""Shortest misclassified word of every refuted learned program (testing baseline).

    python3 benchmarks/learning/shortest_errors.py \\
        --brasp-sweep benchmarks/learning/results/full-20261127 \\
        --crasp-sweep benchmarks/learning/results/nopast-20261203 \\
        --out benchmarks/learning/results/shortest-errors.jsonl

For each program of the FLaRe/Classic sweeps that fits its training sample but
was refuted against its reference (verify verdict NOT PROVED), evaluate the
program and the reference on every word over the language's alphabet in
length-lexicographic order, up to the largest length whose word count stays
below --max-words, and report the first word on which they disagree. That word
is a shortest counterexample, and its position in the enumeration is the number
of words exhaustive testing must evaluate to find the error. If the two agree
on all enumerated words, the shortest counterexample is longer than the cap:
exhaustive testing at this size misses the error.

The reference program is the oracle (every reference scores 100% on its
dataset, see check_references.py). B-RASP programs are also compared on the
empty word; C-RASP is defined over nonempty words.
"""
from __future__ import annotations

import argparse
import collections
import itertools
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from cli.rasp import accepts, java  # noqa: E402


def load_sweep(directory: Path, learner: str) -> list[dict]:
    """Records of one learner; a finished sweep has flare.jsonl and classic.jsonl,
    otherwise the per-worker files *.w?.jsonl are used."""
    merged = [directory / 'flare.jsonl', directory / 'classic.jsonl']
    files = merged if all(f.exists() for f in merged) else sorted(directory.glob('*.w?.jsonl'))
    seen, rows = set(), []
    for f in files:
        for line in f.read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            key = (r['language'], r['learner'], str(r['seed']))
            if r['learner'] == learner and key not in seen:
                seen.add(key)
                rows.append(r)
    return rows


def evaluate(learner: str, program: Path, words: list[str]) -> list[bool]:
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False) as fh:
        fh.write(''.join(w + '\n' for w in words))
        path = fh.name
    command = java('brasp', 'brasp.synthesis.EvaluateWords', [program, path]) if learner == 'brasp' else \
        java('crasp', 'cli.EvaluateWords', [program, 'Out', path])
    p = subprocess.run(command, cwd=ROOT / learner, capture_output=True, text=True)
    Path(path).unlink()
    answers = p.stdout.split()
    if p.returncode or len(answers) != len(words):
        raise RuntimeError(f'evaluator failed on {program}: {p.stderr[-300:]}')
    return [a == 'true' for a in answers]


def words_up_to(alphabet: list[str], max_words: int) -> tuple[list[str], int]:
    """All nonempty words in length-lexicographic order, up to the largest length
    whose cumulative count stays within max_words."""
    words, length = [], 0
    while len(words) + len(alphabet) ** (length + 1) <= max_words:
        length += 1
        words.extend(''.join(t) for t in itertools.product(alphabet, repeat=length))
    return words, length


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--brasp-sweep', type=Path, default=HERE / 'results/full-20261127')
    p.add_argument('--crasp-sweep', type=Path, default=HERE / 'results/nopast-20261203')
    p.add_argument('--max-words', type=int, default=200_000,
                   help='cap on enumerated words per program (default 200,000: length 16 over two letters, '
                        '10 over three)')
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    alphabets = {}
    for suite in ('flare', 'classic'):
        manifest = json.loads((HERE / suite / 'manifest.json').read_text())
        for name, info in manifest['languages'].items():
            alphabets.setdefault(name, info['alphabet'].split(','))
    runs = load_sweep(args.brasp_sweep, 'brasp') + load_sweep(args.crasp_sweep, 'crasp')
    refuted = [r for r in runs if r.get('learn_status') == 'fits' and isinstance(r.get('verify'), dict)
               and r['verify'].get('verdict') == 'NOT PROVED' and r['verify'].get('reference')]
    refuted.sort(key=lambda r: (r['learner'], r['language'], int(r['seed'])))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    reference_cache: dict[tuple[str, str], list[bool]] = {}
    word_cache: dict[tuple[str, ...], tuple[list[str], int]] = {}
    records = []
    with args.out.open('w') as out:
        for r in refuted:
            learner, alphabet = r['learner'], alphabets[r['language']]
            program, reference = ROOT / r['program'], ROOT / r['verify']['reference']
            start = time.perf_counter()
            if tuple(alphabet) not in word_cache:
                word_cache[tuple(alphabet)] = words_up_to(alphabet, args.max_words)
            words, max_length = word_cache[tuple(alphabet)]
            witness = None
            if learner == 'brasp' and accepts('brasp', program, []) != accepts('brasp', reference, []):
                witness, position = '', 0
            if witness is None:
                key = (learner, str(reference))
                if key not in reference_cache:
                    reference_cache[key] = evaluate(learner, reference, words)
                expected, predicted = reference_cache[key], evaluate(learner, program, words)
                first = next((i for i, (a, b) in enumerate(zip(predicted, expected)) if a != b), None)
                errors = sum(a != b for a, b in zip(predicted, expected))
                if first is not None:
                    witness, position = words[first], first + 1
            else:
                errors = None
            rec = dict(language=r['language'], learner=learner, seed=int(r['seed']), program=r['program'],
                       reference=r['verify']['reference'], test_accuracy=r['test']['accuracy'],
                       max_length_checked=max_length, words_checked=len(words),
                       shortest_witness=witness, shortest_length=None if witness is None else len(witness),
                       words_to_first_error=None if witness is None else position,
                       errors_up_to_max_length=errors, seconds=round(time.perf_counter() - start, 2))
            records.append(rec)
            out.write(json.dumps(rec) + '\n')
            out.flush()
            print(json.dumps({k: rec[k] for k in ('language', 'learner', 'seed', 'test_accuracy',
                                                  'shortest_witness', 'shortest_length',
                                                  'words_to_first_error', 'max_length_checked')}), flush=True)
    # --- summary ----------------------------------------------------------------
    lengths = collections.Counter('>cap' if x['shortest_length'] is None else x['shortest_length'] for x in records)
    print(f'\nrefuted fitting programs: {len(records)}')
    print('shortest-counterexample length histogram:',
          dict(sorted(lengths.items(), key=lambda kv: (isinstance(kv[0], str), kv[0]))))
    for bound in (5, 10, 15):
        found = sum(x['shortest_length'] is not None and x['shortest_length'] <= bound for x in records)
        print(f'found by exhaustive testing up to length {bound}: {found} of {len(records)}')
    beyond = [(x['language'], x['learner'], x['seed'], x['max_length_checked']) for x in records
              if x['shortest_length'] is None]
    print(f'no disagreement up to the cap: {len(beyond)} {beyond}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
