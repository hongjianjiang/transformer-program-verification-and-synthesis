"""Tests for the classic learning suite generator and the RPNI baseline
(benchmarks/learning/make_classic.py, benchmarks/learning/baselines/rpni.py)."""
import itertools
from pathlib import Path
import random
import re
import sys
import unittest

LEARNING = Path(__file__).resolve().parents[1] / 'benchmarks' / 'learning'
sys.path.insert(0, str(LEARNING))
sys.path.insert(0, str(LEARNING / 'baselines'))
import make_classic  # noqa: E402
import rpni  # noqa: E402


def runs(w):
    return [(k, len(list(g))) for k, g in itertools.groupby(w)]


# Independent definitions, written directly from each language's description.
DEFINITIONS = {
    'tomita-1': lambda w: re.fullmatch('b*', w),
    'tomita-2': lambda w: re.fullmatch('(ba)*', w),
    'tomita-3': lambda w: not any(x[0] == 'b' and x[1] % 2 and y[0] == 'a' and y[1] % 2
                                  for x, y in zip(runs(w), runs(w)[1:])),
    'tomita-4': lambda w: 'aaa' not in w,
    'tomita-5': lambda w: w.count('a') % 2 == 0 and w.count('b') % 2 == 0,
    'tomita-6': lambda w: (w.count('a') - w.count('b')) % 3 == 0,
    'tomita-7': lambda w: re.fullmatch('a*b*a*b*', w),
    'contains-ab': lambda w: 'ab' in w,
    'contains-aba': lambda w: 'aba' in w,
    'contains-abc': lambda w: 'abc' in w,
    'a-before-b': lambda w: re.search('a.*b', w),
    'a-star-b-star': lambda w: re.fullmatch('a*b*', w),
    'starts-ab': lambda w: w.startswith('ab'),
    'ends-ab': lambda w: w.endswith('ab'),
    'aa-star': lambda w: re.fullmatch('(aa)*', w),
    'dyck-1': lambda w: w.count('a') == w.count('b') and all(
        w[:i].count('a') >= w[:i].count('b') for i in range(len(w) + 1)),
    'count-eq': lambda w: w.count('a') == w.count('b'),
    'anbn': lambda w: any(w == 'a' * n + 'b' * n for n in range(len(w) + 1)),
    'anbncn': lambda w: any(w == 'a' * n + 'b' * n + 'c' * n for n in range(len(w) + 1)),
}


class ClassicSuiteTests(unittest.TestCase):
    def test_every_language_has_an_independent_definition(self):
        self.assertEqual(set(DEFINITIONS), set(make_classic.LANGUAGES))

    def test_automata_match_definitions_and_counts(self):
        for name, spec in make_classic.LANGUAGES.items():
            machine = spec['make']()
            for length in range(0, 9 if len(machine.alphabet) == 2 else 6):
                positives = 0
                for letters in itertools.product(machine.alphabet, repeat=length):
                    word = ''.join(letters)
                    expected = bool(DEFINITIONS[name](word))
                    self.assertEqual(machine.accepts(word), expected, (name, word))
                    positives += expected
                self.assertEqual(machine.count(length, True), positives, (name, length))
                self.assertEqual(machine.count(length, False), len(machine.alphabet) ** length - positives)

    def test_splits_are_labeled_correctly(self):
        rng = random.Random(0)
        for name, spec in make_classic.LANGUAGES.items():
            machine = spec['make']()
            for row in make_classic.make_split(machine, 200, 0, 30, rng):
                self.assertEqual(row[0] == '+', bool(DEFINITIONS[name](row[2:])), (name, row))


class RpniTests(unittest.TestCase):
    def test_consistent_with_training_data(self):
        rng = random.Random(1)
        for name in ('tomita-3', 'dyck-1', 'contains-abc'):
            machine = make_classic.LANGUAGES[name]['make']()
            rows = [(r[2:], r[0] == '+') for r in make_classic.make_split(machine, 300, 0, 20, rng)]
            dfa = rpni.learn(rows, list(machine.alphabet))
            for word, label in rows:
                self.assertEqual(dfa.accepts(word), label, (name, word))

    def test_identifies_tomita_from_a_rich_sample(self):
        machine = make_classic.LANGUAGES['tomita-4']['make']()
        rows = [(''.join(t), machine.accepts(''.join(t))) for n in range(8) for t in itertools.product('ab', repeat=n)]
        self.assertEqual(rpni.equivalent(rpni.learn(rows, ['a', 'b']), machine), ('PROVED', None))

    def test_equivalence_reports_shortest_witness(self):
        machine = make_classic.LANGUAGES['a-star-b-star']['make']()
        accept_all = rpni.DFA(['a', 'b'], {0: {'a': 0, 'b': 0}}, {0})
        self.assertEqual(rpni.equivalent(accept_all, machine), ('NOT PROVED', 'ba'))


if __name__ == '__main__':
    unittest.main()
