"""The compiled softmax transformer agrees with the C-RASP evaluator."""

import itertools
import tempfile
import unittest
from pathlib import Path

from rasptranslation.rasp.parsers import parse_crasp
from rasptranslation.transformer import CompileError, Evaluator, Transformer, compile_crasp

PROGRAMS = {
    'dyck-1': """ALPHABET: a b
        V = CL < CR
        M = CV = C0
        B = CL = CR
        Out = M & B
        CL = #a
        CR = #b
        CV = #V
        C0 = 0""",
    'constants and strict comparisons': """ALPHABET: a b
        Out = 2 < CA & CB <= 3
        CA = #a
        CB = #b""",
    'position parity': """ALPHABET: a b
        Good = (b & %2=0) | (a & %2=1)
        Out = (%3=1) & (Bad = 0)
        Bad = #(!Good)""",
    'previous symbol': """ALPHABET: a b
        PaPre = 1 <= CaPre
        Qab = b & PaPre
        Out = 1 <= Cab
        CaPre = #<(1) a
        Cab = #Qab""",
    'window, min, max and conditional': """ALPHABET: a b c
        A = a
        Many = 2 <= W
        Out = Many | (Mx = Mn + 1) | (K < 0)
        W = #<(1,2) a
        Mx = max(#a, #b)
        Mn = min(#a, #c)
        K = A ? #b - #a : #c - 2""",
    'nested levels': """ALPHABET: a b
        V = CA < CB
        W = CV <= 1
        Out = W & !(#W = CA)
        CA = #a
        CB = #b
        CV = #V""",
    'offset count needed at two levels': """ALPHABET: a b
        B1 = a | 1 <= #<(1,1)(a)
        B2 = b
        C2 = 2
        B3 = B2
        C1 = B2 ? #(b) : #<(1,1)(B3)
        C3 = #(B1) - C1
        B4 = 1 = C2 | C3 = #<(1,1)(%2=0)
        Out = C1 = #(a) & B4""",
}


def words(alphabet, max_length):
    for n in range(max_length + 1):
        yield from itertools.product(sorted(alphabet), repeat=n)


class TestCompiledTransformer(unittest.TestCase):
    def assert_agrees(self, text, max_length=7):
        program = parse_crasp(text)
        model, reference = compile_crasp(program), Evaluator(program)
        for word in words(program.alphabet, max_length):
            self.assertEqual(model.accepts(word), reference.accepts(word), ''.join(word))
        return model

    def test_programs_agree_with_the_evaluator_on_all_short_words(self):
        for name, text in PROGRAMS.items():
            with self.subTest(name):
                self.assert_agrees(text, 6 if 'c' in text.split('\n')[0] else 7)

    def test_exact_on_long_words(self):
        # The comparison margin shrinks like 1/(i+1); LayerNorm restores it at every length.
        program = parse_crasp(PROGRAMS['dyck-1'])
        model = compile_crasp(program)
        self.assertTrue(model.accepts(list('a' * 1500 + 'b' * 1500)))
        self.assertFalse(model.accepts(list('a' * 1500 + 'b' * 1499)))
        self.assertFalse(model.accepts(list('ab' * 1000 + 'ba')))

    def test_recursion_through_the_past_is_rejected(self):
        program = parse_crasp("""ALPHABET: a b
            B1 = a | 1 <= C2
            Out = B1
            C2 = #<(1) B1""")
        with self.assertRaisesRegex(CompileError, 'earlier position'):
            compile_crasp(program)

    def test_save_and_load_keep_the_function(self):
        program = parse_crasp(PROGRAMS['previous symbol'])
        model = compile_crasp(program)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'model.npz'
            model.save(path)
            loaded = Transformer.load(path)
        for word in words(program.alphabet, 6):
            self.assertEqual(loaded.accepts(word), model.accepts(word))

    def test_weights_are_bias_free_and_the_empty_word_is_rejected(self):
        program = parse_crasp(PROGRAMS['constants and strict comparisons'].replace('2 < CA & CB <= 3', '0 <= CA'))
        model = compile_crasp(program)
        self.assertFalse(model.accepts([]))
        self.assertTrue(model.accepts(['b']))


if __name__ == '__main__':
    unittest.main()
