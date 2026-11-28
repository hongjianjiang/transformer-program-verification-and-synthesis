#!/usr/bin/env python3
"""Generate the `classic` learning suite: Tomita grammars and other standard
formal languages, in the shared `+,word` / `-,word` format used by FLaRe.

The suite complements FLaRe. FLaRe has only three star-free languages, so it
says little about what B-RASP *can* learn; most languages here are star-free
(B-RASP-expressible), several have hand-written B-RASP and C-RASP reference
programs, and every regular one has an exact DFA. That makes learn-then-verify
possible for both learners and for the passive-DFA baseline (RPNI).

Sampling (deterministic for a given --seed):
  * Each word gets a label with probability 1/2, then a length drawn uniformly
    from the lengths in the split's range at which that label is possible.
  * Positives are drawn uniformly among all positive words of that length
    (exact counting over the language's automaton).
  * Half of the negatives are uniform among negative words of that length;
    the other half are near misses: a uniform positive with one random
    substitution, insertion or deletion that makes it negative. Uniform
    negatives alone are too easy for languages such as (ab)*.

Splits mirror FLaRe's names:
  train.csv              2,000 words, length 0..40
  validation-short.csv     500 words, length 0..40
  validation-long.csv      500 words, length 0..80
  test.csv               1,000 words, length 0..200 (length generalization)

Usage:
  python3 benchmarks/learning/make_classic.py            # writes classic/
  python3 benchmarks/learning/make_classic.py --check    # regenerate, compare checksums
"""
import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
DEAD = 'dead'
REFERENCES = HERE / 'reference' / 'classic'  # hand-written programs, checked by check_references.py
sys.setrecursionlimit(10000)

SPLITS = {  # name: (words, min_len, max_len)
    'train': (2000, 0, 40),
    'validation-short': (500, 0, 40),
    'validation-long': (500, 0, 80),
    'test': (1000, 0, 200),
}


class Machine:
    """A deterministic (possibly infinite-state) automaton: words are counted
    and sampled exactly by dynamic programming over (state, remaining length)."""

    def __init__(self, alphabet, start, step, accept, prune=None):
        self.alphabet, self.start, self._step, self._accept = alphabet, start, step, accept
        self.prune = prune  # optional (state, remaining) -> True if no positive is reachable
        self._count = lru_cache(maxsize=None)(self._count_raw)

    def step(self, state, ch):
        if state == DEAD:
            return DEAD
        nxt = self._step(state, ch)
        return DEAD if nxt is None else nxt

    def accepts(self, word):
        state = self.start
        for ch in word:
            state = self.step(state, ch)
        return state != DEAD and self._accept(state)

    def _count_raw(self, state, remaining, want):
        """Number of words of length `remaining` leading from state to `want`."""
        if remaining == 0:
            return int((state != DEAD and self._accept(state)) == want)
        if state == DEAD:
            return 0 if want else len(self.alphabet) ** remaining
        if want and self.prune and self.prune(state, remaining):
            return 0
        return sum(self._count(self.step(state, ch), remaining - 1, want) for ch in self.alphabet)

    def count(self, length, want):
        return self._count(self.start, length, want)

    def sample(self, length, want, rng):
        if self.count(length, want) == 0:
            return None
        state, word = self.start, []
        for remaining in range(length, 0, -1):
            nexts = [(ch, self.step(state, ch)) for ch in self.alphabet]
            weights = [self._count(s, remaining - 1, want) for _, s in nexts]
            ch, state = rng.choices(nexts, weights=weights)[0]
            word.append(ch)
        return ''.join(word)


def dfa(alphabet, delta, accepting, start=0):
    """delta: {state: {symbol: next}}; a missing transition goes to the dead state."""
    return Machine(alphabet, start, lambda q, c: delta[q].get(c), lambda q: q in accepting)


def counter(alphabet, delta, accept, prune=None):
    return Machine(alphabet, 0, delta, accept, prune)


def tomita3():
    # FLaRe-style renaming 0 -> a, 1 -> b. Reject iff an odd run of b's is
    # (immediately) followed by an odd run of a's.
    # States: 0 start/even-safe, 1 odd b-run, 2 odd b-run then even a-run,
    # 3 odd b-run then odd a-run, 4 even b-run after any.
    d = {0: {'a': 0, 'b': 1}, 1: {'a': 3, 'b': 4}, 4: {'a': 0, 'b': 1},
         3: {'a': 2, 'b': None}, 2: {'a': 3, 'b': 1}}
    return dfa('ab', d, {0, 1, 2, 4})


LANGUAGES = {}


def language(name, chomsky, star_free, describe):
    def wrap(make):
        LANGUAGES[name] = dict(make=make, chomsky=chomsky, star_free=star_free, describe=describe)
        return make
    return wrap


# Tomita grammars over {0,1}, renamed 0 -> a, 1 -> b in sorted token order
# (the same convention fetch_flare.py uses).
@language('tomita-1', 'R', True, 'b*')
def _():
    return dfa('ab', {0: {'b': 0}}, {0})


@language('tomita-2', 'R', True, '(ba)*')
def _():
    return dfa('ab', {0: {'b': 1}, 1: {'a': 0}}, {0})


@language('tomita-3', 'R', False, 'no odd run of b immediately followed by an odd run of a')
def _():
    return tomita3()


@language('tomita-4', 'R', True, 'no factor aaa')
def _():
    return dfa('ab', {0: {'a': 1, 'b': 0}, 1: {'a': 2, 'b': 0}, 2: {'b': 0}}, {0, 1, 2})


@language('tomita-5', 'R', False, 'even number of a and even number of b')
def _():
    return dfa('ab', {(x, y): {'a': (1 - x, y), 'b': (x, 1 - y)} for x in (0, 1) for y in (0, 1)},
               {(0, 0)}, start=(0, 0))


@language('tomita-6', 'R', False, '#a - #b divisible by 3')
def _():
    return dfa('ab', {q: {'a': (q + 1) % 3, 'b': (q + 2) % 3} for q in range(3)}, {0})


@language('tomita-7', 'R', True, 'a*b*a*b*')
def _():
    return dfa('ab', {0: {'a': 0, 'b': 1}, 1: {'a': 2, 'b': 1}, 2: {'a': 2, 'b': 3}, 3: {'b': 3}},
               {0, 1, 2, 3})


# Star-free tasks from brasp/examples (the UHAT extraction tasks).
@language('contains-ab', 'R', True, 'ab occurs as a factor')
def _():
    return dfa('ab', {0: {'a': 1, 'b': 0}, 1: {'a': 1, 'b': 2}, 2: {'a': 2, 'b': 2}}, {2})


@language('contains-aba', 'R', True, 'aba occurs as a factor')
def _():
    return dfa('ab', {0: {'a': 1, 'b': 0}, 1: {'a': 1, 'b': 2}, 2: {'a': 3, 'b': 0},
                      3: {'a': 3, 'b': 3}}, {3})


@language('contains-abc', 'R', True, 'abc occurs as a factor')
def _():
    return dfa('abc', {0: {'a': 1, 'b': 0, 'c': 0}, 1: {'a': 1, 'b': 2, 'c': 0},
                       2: {'a': 1, 'b': 0, 'c': 3}, 3: {'a': 3, 'b': 3, 'c': 3}}, {3})


@language('a-before-b', 'R', True, 'some a occurs before some b (piecewise testable)')
def _():
    return dfa('ab', {0: {'a': 1, 'b': 0}, 1: {'a': 1, 'b': 2}, 2: {'a': 2, 'b': 2}}, {2})


@language('a-star-b-star', 'R', True, 'a*b*')
def _():
    return dfa('ab', {0: {'a': 0, 'b': 1}, 1: {'b': 1}}, {0, 1})


@language('starts-ab', 'R', True, 'starts with ab')
def _():
    return dfa('ab', {0: {'a': 1}, 1: {'b': 2}, 2: {'a': 2, 'b': 2}}, {2})


@language('ends-ab', 'R', True, 'ends with ab')
def _():
    return dfa('ab', {0: {'a': 1, 'b': 0}, 1: {'a': 1, 'b': 2}, 2: {'a': 1, 'b': 0}}, {2})


@language('aa-star', 'R', False, '(aa)*')
def _():
    return dfa('ab', {0: {'a': 1}, 1: {'a': 0}}, {0})


# Non-regular counting languages (C-RASP territory, not expressible in B-RASP).
@language('dyck-1', 'DCF', False, 'balanced brackets, a = open, b = close')
def _():
    return counter('ab', lambda h, c: h + 1 if c == 'a' else (h - 1 if h > 0 else None),
                   lambda h: h == 0, prune=lambda h, r: h > r)


@language('count-eq', 'DCF', False, '#a = #b')
def _():
    return counter('ab', lambda d, c: d + (1 if c == 'a' else -1), lambda d: d == 0,
                   prune=lambda d, r: abs(d) > r)


@language('anbn', 'DCF', False, 'a^n b^n, n >= 0')
def _():
    # state (phase, n): phase 0 reading a's, phase 1 reading b's with n left
    def step(s, c):
        phase, n = s
        if c == 'a':
            return (0, n + 1) if phase == 0 else None
        return (1, n - 1) if n > 0 else None
    m = Machine('ab', (0, 0), step, lambda s: s[1] == 0, prune=lambda s, r: s[1] > r)
    return m


@language('anbncn', 'CS', False, 'a^n b^n c^n, n >= 0')
def _():
    # state (phase, n, k): n a's read; k = b's (phase 1) or c's (phase 2) read
    def step(s, c):
        phase, n, k = s
        if c == 'a':
            return (0, n + 1, 0) if phase == 0 else None
        if c == 'b':
            if phase == 0 and n > 0:
                return (1, n, 1)
            return (1, n, k + 1) if phase == 1 and k < n else None
        if phase == 1 and k == n:
            return (2, n, 1)
        return (2, n, k + 1) if phase == 2 and k < n else None

    def accept(s):
        return s == (0, 0, 0) or (s[0] == 2 and s[2] == s[1])

    def prune(s, r):
        phase, n, k = s
        need = {0: 2 * n, 1: (n - k) + n, 2: n - k}[phase]
        return need > r or (phase == 0 and (r - 2 * n) % 3 != 0) or (phase > 0 and need != r)
    return Machine('abc', (0, 0, 0), step, accept, prune)


def near_miss(machine, word, rng):
    alphabet = machine.alphabet
    op = rng.randrange(3)
    i = rng.randrange(len(word) + (op == 1)) if word or op == 1 else 0
    if op == 0 and word:
        word = word[:i] + rng.choice([c for c in alphabet if c != word[i]]) + word[i + 1:]
    elif op == 1:
        word = word[:i] + rng.choice(alphabet) + word[i:]
    elif word:
        word = word[:i] + word[i + 1:]
    return word


def make_split(machine, n_words, lo, hi, rng):
    lengths = {want: [n for n in range(lo, hi + 1) if machine.count(n, want)] for want in (True, False)}
    rows = []
    while len(rows) < n_words:
        want = rng.random() < 0.5
        if not lengths[want]:
            continue
        word = None
        if not want and rng.random() < 0.5 and lengths[True]:
            base = machine.sample(rng.choice(lengths[True]), True, rng)
            cand = near_miss(machine, base, rng)
            if lo <= len(cand) <= hi and not machine.accepts(cand):
                word = cand
        if word is None:
            word = machine.sample(rng.choice(lengths[want]), want, rng)
        assert machine.accepts(word) == want, (word, want)
        rows.append(('+,' if want else '-,') + word)
    return rows


def generate(out, seed):
    manifest = {'generator': 'benchmarks/learning/make_classic.py', 'seed': seed, 'languages': {}}
    for index, (name, spec) in enumerate(sorted(LANGUAGES.items())):
        machine = spec['make']()
        folder = out / name
        folder.mkdir(parents=True, exist_ok=True)
        entry = {'chomsky': spec['chomsky'], 'star_free': spec['star_free'], 'description': spec['describe'],
                 'alphabet': ','.join(machine.alphabet), 'reference': {}, 'splits': {}}
        for learner in ('brasp', 'crasp'):
            ref = REFERENCES / f'{name}.{learner}'
            if ref.exists():
                entry['reference'][learner] = str(ref.relative_to(HERE.parents[1]))
        for split_index, (split, (n_words, lo, hi)) in enumerate(SPLITS.items()):
            rng = random.Random(seed * 1000 + index * 10 + split_index)
            rows = make_split(machine, n_words, lo, hi, rng)
            text = '\n'.join(rows) + '\n'
            (folder / f'{split}.csv').write_text(text)
            words = [r[2:] for r in rows]
            entry['splits'][split] = {
                'file': f'{split}.csv', 'words': len(rows), 'positive': sum(r[0] == '+' for r in rows),
                'empty_positive': sum(r == '+,' for r in rows), 'distinct': len(set(rows)),
                'min_len': min(map(len, words)), 'max_len': max(map(len, words)),
                'sha256': hashlib.sha256(text.encode()).hexdigest()}
        manifest['languages'][name] = entry
        print(f'{name:16} {entry["alphabet"]:6} {spec["chomsky"]:4} star-free={spec["star_free"]!s:5} '
              f'train distinct={entry["splits"]["train"]["distinct"]}', flush=True)
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--out', type=Path, default=HERE / 'classic')
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--check', action='store_true', help='compare with the committed manifest checksums')
    args = p.parse_args()
    old_path = args.out / 'manifest.json'
    old = json.loads(old_path.read_text()) if old_path.exists() else None
    manifest = generate(args.out, args.seed)
    if args.check:
        if old is None:
            print('no committed manifest to compare with', file=sys.stderr)
            return 1
        bad = [(lang, split) for lang, e in manifest['languages'].items() for split, s in e['splits'].items()
               if old['languages'].get(lang, {}).get('splits', {}).get(split, {}).get('sha256') != s['sha256']]
        for lang, split in bad:
            print(f'checksum mismatch: {lang}/{split}', file=sys.stderr)
        return 1 if bad else 0
    old_path.write_text(json.dumps(manifest, indent=2) + '\n')
    print(f'wrote {old_path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
