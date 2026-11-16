"""Formal-language benchmarks collected from the transformer-expressivity and
formal-verification literature, with an executable ground truth for each.

Every language has a membership predicate (the ground truth used to generate
datasets and to validate reference programs) and, where positives are rare
among random words, a sampler of positive words. All alphabets use lowercase
letters so that C-RASP (single-character symbols) can read every dataset.
Words are strings; the empty word is out of scope (C-RASP rejects it by
definition, so datasets never contain it).

Tomita grammars use a = 0, b = 1. Bracket languages use a = '(' , b = ')'
and, for a second bracket pair, c = '[' , d = ']'.

The FLaRe languages (first, parity, majority, even-pairs, repeat-01, ...) live
in ../learning/ and are not repeated here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import itertools
import random
import re
from typing import Callable, Optional

SOURCES = {
    'tomita1982': 'M. Tomita. Dynamic construction of finite-state automata from examples using '
                  'hill-climbing. CogSci 1982.',
    'bhattamishra2020': 'S. Bhattamishra, K. Ahuja, N. Goyal. On the Ability and Limitations of '
                        'Transformers to Recognize Formal Languages. EMNLP 2020.',
    'weiss2021': 'G. Weiss, Y. Goldberg, E. Yahav. Thinking Like Transformers. ICML 2021.',
    'dwyer1999': 'M. B. Dwyer, G. S. Avrunin, J. C. Corbett. Patterns in Property Specifications '
                 'for Finite-State Verification. ICSE 1999.',
    'mlregtest2024': 'S. van der Poel et al. MLRegTest: A Benchmark for the Machine Learning of '
                     'Regular Languages. JMLR 2024 (subregular classes SL / SP / LT / PT).',
}


@dataclass
class Language:
    name: str
    alphabet: str
    accepts: Callable[[str], bool]
    sources: tuple[str, ...]
    regular: bool
    star_free: bool          # B-RASP recognizes exactly the star-free languages
    description: str
    sample_positive: Optional[Callable[[random.Random, int], Optional[str]]] = None
    notes: str = ''
    tags: tuple[str, ...] = field(default_factory=tuple)


# --- helpers ----------------------------------------------------------------

def runs(word: str) -> list[tuple[str, int]]:
    return [(symbol, len(list(group))) for symbol, group in itertools.groupby(word)]


def dyck_depth_ok(word: str, open_: str, close: str, bound: Optional[int]) -> bool:
    depth = 0
    for symbol in word:
        if symbol == open_:
            depth += 1
            if bound is not None and depth > bound:
                return False
        elif symbol == close:
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def has_subsequence(word: str, pattern: str) -> bool:
    it = iter(word)
    return all(symbol in it for symbol in pattern)


def regex(pattern: str) -> Callable[[str], bool]:
    compiled = re.compile(pattern)
    return lambda word: compiled.fullmatch(word) is not None


# --- positive samplers ------------------------------------------------------
# Each takes (rng, max_length) and returns a positive word of length
# 1..max_length, or None if the language has none that short.

def sample_dyck(rng: random.Random, max_length: int, bound: Optional[int] = None) -> Optional[str]:
    half = rng.randint(1, max(1, max_length // 2))
    if max_length < 2:
        return None
    word, depth, opens = [], 0, half
    while opens or depth:
        can_open = opens > 0 and (bound is None or depth < bound)
        if can_open and (depth == 0 or rng.random() < 0.5):
            word.append('a'); depth += 1; opens -= 1
        else:
            word.append('b'); depth -= 1
    return ''.join(word)


def sample_shuffle(rng: random.Random, max_length: int) -> Optional[str]:
    if max_length < 2:
        return None
    total = rng.randint(1, max_length // 2)
    split = rng.randint(0, total)
    left = sample_dyck(rng, 2 * split) if split else ''
    right = (sample_dyck(rng, 2 * (total - split)) or '').translate(str.maketrans('ab', 'cd')) if total - split else ''
    out, i, j = [], 0, 0
    while i < len(left) or j < len(right):
        if j >= len(right) or (i < len(left) and rng.random() < 0.5):
            out.append(left[i]); i += 1
        else:
            out.append(right[j]); j += 1
    return ''.join(out)


def sample_dyck2(rng: random.Random, max_length: int) -> Optional[str]:
    if max_length < 2:
        return None
    opens, stack, out = rng.randint(1, max_length // 2), [], []
    while opens or stack:
        if opens and (not stack or rng.random() < 0.5):
            pair = rng.choice(('ab', 'cd'))
            out.append(pair[0]); stack.append(pair[1]); opens -= 1
        else:
            out.append(stack.pop())
    return ''.join(out)


def sample_blocks(letters: str, equal: bool):
    def sample(rng: random.Random, max_length: int) -> Optional[str]:
        k = len(letters)
        if max_length < k:
            return None
        if equal:
            n = rng.randint(1, max_length // k)
            return ''.join(letter * n for letter in letters)
        sizes = [1] * k
        for _ in range(rng.randint(0, max_length - k)):
            sizes[rng.randrange(k)] += 1
        return ''.join(letter * size for letter, size in zip(letters, sizes))
    return sample


def sample_repeat(unit: str):
    def sample(rng: random.Random, max_length: int) -> Optional[str]:
        if max_length < len(unit):
            return None
        return unit * rng.randint(1, max_length // len(unit))
    return sample


def sample_tomita7(rng: random.Random, max_length: int) -> Optional[str]:
    cuts = sorted(rng.randint(0, max_length) for _ in range(3))
    sizes = [cuts[0], cuts[1] - cuts[0], cuts[2] - cuts[1], max_length - cuts[2]]
    shrink = rng.randint(1, max_length)
    word = ''.join(s * n for s, n in zip('abab', sizes))[:shrink]
    return word or 'a'


def sample_abd_bc(rng: random.Random, max_length: int) -> Optional[str]:
    left = rng.randint(0, max_length - 1)
    right = rng.randint(0, max_length - 1 - left)
    return ''.join(rng.choice('ab') for _ in range(left)) + 'd' + ''.join(rng.choice('bc') for _ in range(right))


def sample_tomita3(rng: random.Random, max_length: int) -> Optional[str]:
    # Concatenate random runs, repairing any odd-1-run followed by odd-0-run.
    word: list[tuple[str, int]] = []
    length, symbol = 0, rng.choice('ab')
    target = rng.randint(1, max_length)
    while length < target:
        n = rng.randint(1, min(4, target - length))
        if word and symbol == 'a' and word[-1][0] == 'b' and word[-1][1] % 2 == 1 and n % 2 == 1:
            n = n + 1 if length + n + 1 <= target else n - 1
            if n == 0:
                break
        word.append((symbol, n)); length += n
        symbol = 'b' if symbol == 'a' else 'a'
    text = ''.join(s * n for s, n in word)
    return text or None


# --- predicates that are not one-liners -------------------------------------

def tomita3(word: str) -> bool:
    blocks = runs(word)
    return not any(s1 == 'b' and n1 % 2 and s2 == 'a' and n2 % 2
                   for (s1, n1), (s2, n2) in zip(blocks, blocks[1:]))


def shuffle2(word: str) -> bool:
    return dyck_depth_ok(word, 'a', 'b', None) and dyck_depth_ok(word, 'c', 'd', None)


def dyck2(word: str) -> bool:
    stack = []
    for symbol in word:
        if symbol in 'ac':
            stack.append('b' if symbol == 'a' else 'd')
        elif not stack or stack.pop() != symbol:
            return False
    return not stack


def response(word: str) -> bool:      # G(p -> F q): every p is later followed by a q
    last_p = word.rfind('p')
    return last_p < 0 or 'q' in word[last_p + 1:]


def precedence(word: str) -> bool:    # !p W q: no p before the first q
    first_q = word.find('q')
    return 'p' not in (word if first_q < 0 else word[:first_q])


def absence_between(word: str) -> bool:
    # Dwyer "absence, between q and r": no p strictly inside a q ... r segment
    # that is closed by an r (G((q & !r & F r) -> (!p U r))).
    for i, symbol in enumerate(word):
        if symbol == 'q':
            close = word.find('r', i + 1)
            if close >= 0 and 'p' in word[i + 1:close]:
                return False
    return True


# --- the catalog ------------------------------------------------------------

LANGUAGES: list[Language] = []


def add(*args, **kwargs):
    LANGUAGES.append(Language(*args, **kwargs))


T = ('tomita1982', 'bhattamishra2020')
add('tomita-1', 'ab', regex('b+'), T, True, True, 'Tomita 1: 1*', sample_repeat('b'))
add('tomita-2', 'ab', regex('(ba)+'), T, True, True, 'Tomita 2: (10)*', sample_repeat('ba'))
add('tomita-3', 'ab', tomita3, T, True, False,
    'Tomita 3: no maximal odd run of 1s immediately followed by a maximal odd run of 0s', sample_tomita3)
add('tomita-4', 'ab', lambda w: 'aaa' not in w, T, True, True, 'Tomita 4: no 000 factor')
add('tomita-5', 'ab', lambda w: w.count('a') % 2 == 0 and w.count('b') % 2 == 0, T, True, False,
    'Tomita 5: even number of 0s and even number of 1s')
add('tomita-6', 'ab', lambda w: (w.count('a') - w.count('b')) % 3 == 0, T, True, False,
    'Tomita 6: #0 - #1 divisible by 3')
add('tomita-7', 'ab', regex('a*b*a*b*'), T, True, True, 'Tomita 7: 0*1*0*1*', sample_tomita7)

B = ('bhattamishra2020',)
add('aa-star', 'a', regex('(aa)+'), B, True, False, '(aa)*', sample_repeat('aa'))
add('aaaa-star', 'a', regex('(aaaa)+'), B, True, False, '(aaaa)*', sample_repeat('aaaa'))
add('abab-star', 'ab', regex('(abab)+'), B, True, False, '(abab)*', sample_repeat('abab'))
for k in (1, 2, 3, 4, 12):
    add(f'dyck1-depth-{k}', 'ab', (lambda k: lambda w: dyck_depth_ok(w, 'a', 'b', k))(k), B, True, True,
        f'D_{k} = (a D_{k - 1} b)*: Dyck-1 with nesting depth at most {k} (star-free, dot-depth {k})',
        (lambda k: lambda rng, n: sample_dyck(rng, n, k))(k))
add('abcde-plus', 'abcde', regex('a+b+c+d+e+'), B, True, True, 'aa*bb*cc*dd*ee*', sample_blocks('abcde', False))
add('abd-bc', 'abcd', regex('[ab]*d[bc]*'), B, True, True, '{a,b}* d {b,c}*', sample_abd_bc)
add('ends-ac-star', 'abc', regex('[abc]*ac*'), B, True, True, '{0,1,2}* 0 2*, with 0,1,2 = a,b,c')
add('dyck-1', 'ab', lambda w: dyck_depth_ok(w, 'a', 'b', None), B + ('weiss2021',), False, False,
    'Dyck-1: balanced brackets, one pair', sample_dyck)
add('shuffle-2', 'abcd', shuffle2, B, False, False,
    'Shuffle-2: interleaving of two Dyck-1 languages (each pair balanced on its own)', sample_shuffle)
add('anbn', 'ab', lambda w: re.fullmatch('a+b+', w) is not None and w.count('a') == w.count('b'), B, False, False,
    'a^n b^n, n >= 1', sample_blocks('ab', True))
add('anbncn', 'abc', lambda w: re.fullmatch('a+b+c+', w) is not None and w.count('a') == w.count('b') == w.count('c'),
    B, False, False, 'a^n b^n c^n, n >= 1', sample_blocks('abc', True))
add('anbncndn', 'abcd',
    lambda w: re.fullmatch('a+b+c+d+', w) is not None and len({w.count(s) for s in 'abcd'}) == 1,
    B, False, False, 'a^n b^n c^n d^n, n >= 1', sample_blocks('abcd', True))
add('dyck-2', 'abcd', dyck2, ('weiss2021',), False, False,
    'Dyck-2: balanced brackets, two pairs (not known to be C-RASP expressible)', sample_dyck2)

D = ('dwyer1999',)
add('dwyer-absence', 'npq', lambda w: 'p' not in w, D, True, True, 'Absence, global: G !p')
add('dwyer-existence', 'npq', lambda w: 'p' in w, D, True, True, 'Existence, global: F p')
add('dwyer-universality', 'npq', lambda w: set(w) <= {'p'}, D, True, True, 'Universality, global: G p',
    sample_repeat('p'))
add('dwyer-bounded-existence-2', 'npq', lambda w: w.count('p') <= 2, D, True, True,
    'Bounded existence, global: at most 2 occurrences of p')
add('dwyer-response', 'npq', response, D, True, True, 'Response, global: G(p -> F q)')
add('dwyer-precedence', 'npq', precedence, D, True, True, 'Precedence, global: q precedes p (!p W q)')
add('dwyer-absence-between', 'npqr', absence_between, D, True, True,
    'Absence, between q and r: G((q & !r & F r) -> (!p U r))')

M = ('mlregtest2024',)
for pattern in ('ab', 'abc', 'abcd'):
    alphabet = 'abcd'[:max(3, len(pattern))]
    add(f'subseq-{pattern}', alphabet, (lambda p: lambda w: has_subsequence(w, p))(pattern), M, True, True,
        f'Contains {pattern} as a subsequence (piecewise testable, SP complement / PT)')
for factor in ('aba', 'abba'):
    add(f'factor-{factor}', 'ab', (lambda f: lambda w: f in w)(factor), M, True, True,
        f'Contains {factor} as a factor (locally testable, SL complement / LT)')

BY_NAME = {language.name: language for language in LANGUAGES}
assert len(BY_NAME) == len(LANGUAGES), 'duplicate language names'
