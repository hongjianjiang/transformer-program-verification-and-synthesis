#!/usr/bin/env python3
"""Generate +,word / -,word datasets for the literature benchmarks.

    python3 benchmarks/literature/generate.py                 # all languages
    python3 benchmarks/literature/generate.py tomita-3 anbn   # a subset

For each language this writes data/<language>/{train,test,exhaustive}.csv:

  train       balanced, lengths 1..--train-max (default 20)
  test        balanced, lengths --train-max+1..--test-max (default 60):
              a length-generalization split, disjoint from train by length
  exhaustive  every word of length 1..N, with N the largest length (at most
              --exhaustive-max) whose word count stays under --exhaustive-cap

Half of the negatives in train/test are single-edit perturbations of
positives (near misses), so a classifier cannot succeed on trivial cues such
as length or letter set alone. Output is deterministic in --seed;
data/manifest.json records SHA-256 checksums of every file.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from languages import BY_NAME, LANGUAGES, Language  # noqa: E402

HERE = Path(__file__).resolve().parent


def random_word(rng: random.Random, alphabet: str, low: int, high: int) -> str:
    """Uniform letters half the time; otherwise skewed letter frequencies with
    some letters dropped, so languages defined by absence or rarity of a letter
    (G !p, at most 2 p's, no subsequence ab, ...) get members at every length."""
    length = rng.randint(low, high)
    if len(alphabet) == 1 or rng.random() < 0.5:
        return ''.join(rng.choice(alphabet) for _ in range(length))
    weights = [0.0 if rng.random() < 0.3 else rng.random() ** 3 for _ in alphabet]
    if not any(weights):
        weights[rng.randrange(len(alphabet))] = 1.0
    return ''.join(rng.choices(alphabet, weights, k=length))


def perturb(rng: random.Random, word: str, alphabet: str) -> str:
    position = rng.randrange(len(word) + 1)
    operation = rng.choice(('substitute', 'insert', 'delete', 'swap'))
    if operation == 'substitute' and position < len(word):
        return word[:position] + rng.choice(alphabet) + word[position + 1:]
    if operation == 'delete' and position < len(word):
        return word[:position] + word[position + 1:]
    if operation == 'swap' and position + 1 < len(word):
        return word[:position] + word[position + 1] + word[position] + word[position + 2:]
    return word[:position] + rng.choice(alphabet) + word[position:]


def positives(language: Language, rng: random.Random, low: int, high: int, count: int) -> set[str]:
    found: set[str] = set()
    for _ in range(count * 200):
        if len(found) >= count:
            break
        if language.sample_positive is not None and rng.random() < 0.8:
            word = language.sample_positive(rng, high)
        else:
            word = random_word(rng, language.alphabet, low, high)
        if word and low <= len(word) <= high and language.accepts(word):
            found.add(word)
    return found


def negatives(language: Language, rng: random.Random, low: int, high: int, count: int,
              seeds: list[str]) -> set[str]:
    found: set[str] = set()
    for attempt in range(count * 200):
        if len(found) >= count:
            break
        if seeds and attempt % 2 == 0:
            word = perturb(rng, rng.choice(seeds), language.alphabet)
        else:
            word = random_word(rng, language.alphabet, low, high)
        if word and low <= len(word) <= high and not language.accepts(word):
            found.add(word)
    return found


def balanced_split(language: Language, rng: random.Random, low: int, high: int, size: int) -> list[tuple[bool, str]]:
    pos = positives(language, rng, low, high, size // 2)
    neg = negatives(language, rng, low, high, len(pos) or size // 2, sorted(pos))
    rows = [(True, w) for w in sorted(pos)] + [(False, w) for w in sorted(neg)]
    rng.shuffle(rows)
    return rows


def exhaustive_split(language: Language, cap: int, max_length: int) -> list[tuple[bool, str]]:
    rows, length, total = [], 0, 0
    while length < max_length:
        length += 1
        total += len(language.alphabet) ** length
        if total > cap:
            break
        rows.extend((language.accepts(w), w)
                    for w in map(''.join, itertools.product(language.alphabet, repeat=length)))
    return rows


def write(path: Path, rows: list[tuple[bool, str]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = ''.join(f"{'+' if label else '-'},{word}\n" for label, word in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('languages', nargs='*', help='default: all')
    parser.add_argument('--out', type=Path, default=HERE / 'data')
    parser.add_argument('--seed', type=int, default=2027)
    parser.add_argument('--train-size', type=int, default=2000)
    parser.add_argument('--test-size', type=int, default=1000)
    parser.add_argument('--train-max', type=int, default=20)
    parser.add_argument('--test-max', type=int, default=60)
    parser.add_argument('--exhaustive-cap', type=int, default=40000)
    parser.add_argument('--exhaustive-max', type=int, default=20, help='longest exhaustive word')
    args = parser.parse_args(argv)
    unknown = [name for name in args.languages if name not in BY_NAME]
    if unknown:
        parser.error(f"unknown language(s): {', '.join(unknown)}")
    chosen = [BY_NAME[name] for name in args.languages] if args.languages else LANGUAGES
    manifest_path = args.out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    manifest['settings'] = {k: v for k, v in vars(args).items() if k not in ('languages', 'out')}
    manifest.setdefault('languages', {})
    for language in chosen:
        rng = random.Random(f'{args.seed}:{language.name}')
        splits = {
            'train': balanced_split(language, rng, 1, args.train_max, args.train_size),
            'test': balanced_split(language, rng, args.train_max + 1, args.test_max, args.test_size),
            'exhaustive': exhaustive_split(language, args.exhaustive_cap, args.exhaustive_max),
        }
        entry = {'alphabet': ','.join(language.alphabet)}
        for split, rows in splits.items():
            digest = write(args.out / language.name / f'{split}.csv', rows)
            entry[split] = {'words': len(rows), 'positive': sum(label for label, _ in rows), 'sha256': digest}
        manifest['languages'][language.name] = entry
        warn = '  (unbalanced!)' if any(2 * entry[s]['positive'] != entry[s]['words'] for s in ('train', 'test')) else ''
        print(f"{language.name:28} train {entry['train']['positive']:>5}/{entry['train']['words']:<5} "
              f"test {entry['test']['positive']:>5}/{entry['test']['words']:<5} "
              f"exhaustive {entry['exhaustive']['positive']:>5}/{entry['exhaustive']['words']}{warn}")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
