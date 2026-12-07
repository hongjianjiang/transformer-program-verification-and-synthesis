"""Horn-clause verification of C-RASP programs (rasptranslation.chc)."""

import itertools
import os
import shutil
import unittest

from rasptranslation.rasp.parsers import parse_crasp
from rasptranslation.chc import (ChcError, Encoder, classify, linear_lemmas, shortest_violation, solve, violates,
                                 witness)
from rasptranslation.transformer import Evaluator

COUNT_EQ = """ALPHABET: a b
    Out = CA = CB
    CA = #a
    CB = #b"""
# The same language, written with a difference count and a position parity.
COUNT_EQ_2 = """ALPHABET: a b
    Out = (%2=1) & (D = 0)
    D = #a - #b"""
AT_MOST = """ALPHABET: a b
    Out = CA <= CB
    CA = #a
    CB = #b"""
DYCK = """ALPHABET: a b
    V = CL < CR
    M = CV = C0
    B = CL = CR
    Out = M & B
    CL = #a
    CR = #b
    CV = #V
    C0 = 0"""
# Dyck-1 through the previous position: Bad holds once a prefix had more b than a.
DYCK_PAST = """ALPHABET: a b
    Under = CA < CB
    Bad = Under | (1 <= P)
    Out = !Bad & (CA = CB)
    CA = #a
    CB = #b
    P = #<(1) Bad"""
# #X counts the current position too, so X depends on itself there.
CYCLE = """ALPHABET: a b
    X = a & (C = 0)
    Out = X
    C = #X"""

# Balanced now and one position back: never, since the lengths differ by one.
TWICE_BALANCED = """ALPHABET: a b
    B = CA = CB
    Out = B & (1 <= P)
    CA = #a
    CB = #b
    P = #<(1) B"""
NEVER = """ALPHABET: a b
    Out = CA < 0
    CA = #a"""
ANBN = """ALPHABET: a b
    SeenB = 1 <= #b
    AafterB = a & SeenB
    Out = (#AafterB = 0) & (#a = #b)"""
# A learned a^n b^n program (synthesis, seed 2): K counts the leading a's.
ANBN_LEARNED = """ALPHABET: a b
    B2 = #(b) <= 0
    B3 = a
    B4 = B2
    C1 = #(B4) - #(B3)
    C2 = C1 + #(%2=0)
    B1 = #(b) <= C2 & #(a) = C2
    C3 = B1 ? 1 : 4
    Out = !#<(1,1)(B1) < C3"""

ELDARICA = shutil.which(os.environ.get('ELDARICA_BIN', 'eld'))
Z3 = shutil.which(os.environ.get('Z3_BIN', 'z3'))


def p(text):
    return parse_crasp(text)


class EncodingTests(unittest.TestCase):
    def test_clauses_are_horn_and_check_takes_one_program(self):
        text = Encoder(p(COUNT_EQ), p(AT_MOST)).smtlib()
        self.assertTrue(text.startswith('(set-logic HORN)'))
        self.assertEqual(text.count('(assert'), 3)  # init, step, query
        with self.assertRaises(ChcError):
            Encoder(p(COUNT_EQ), p(AT_MOST)).smtlib('check')
        with self.assertRaises(ChcError):
            Encoder(p(COUNT_EQ)).smtlib('equivalent')

    def test_same_position_cycles_are_rejected_and_past_recursion_is_not(self):
        with self.assertRaises(ChcError):
            Encoder(p(CYCLE), p(COUNT_EQ)).smtlib()
        Encoder(p(DYCK_PAST), p(DYCK)).smtlib()

    def test_missing_output_rule_is_an_error(self):
        with self.assertRaises(ChcError):
            Encoder(p(COUNT_EQ), p(AT_MOST), output_b='Nope')

    def test_symbol_counts_are_not_stored_twice(self):
        # Both programs count a and b; the state is the length and one letter counter.
        self.assertEqual([v for v, _ in Encoder(p(COUNT_EQ), p(AT_MOST)).state()], ['len', 'l1'])

    def test_previous_value_of_a_count_only_body_is_recomputed(self):
        # B reads counts only, so its value one position back follows from the
        # previous counts and needs no Boolean state variable.
        self.assertEqual([s for _, s in Encoder(p(TWICE_BALANCED), p(NEVER)).state()], ['Int', 'Int'])
        self.assertIn('Bool', [s for _, s in Encoder(p(DYCK_PAST), p(DYCK)).state()])

    def test_relations_and_verdicts(self):
        cases = {('equivalent', True, False): True, ('equivalent', True, True): False,
                 ('subset', True, False): True, ('subset', False, True): False,
                 ('disjoint', True, True): True, ('disjoint', True, False): False}
        for (relation, x, y), expected in cases.items():
            self.assertEqual(violates(relation, x, y), expected)
        self.assertTrue(violates('check', False, None))
        self.assertEqual([classify(t) for t in ('sat\n', 'unsat\n0: FALSE', 'unknown', '')],
                         ['PROVED', 'NOT PROVED', 'UNKNOWN', 'UNKNOWN'])

    def test_witness_is_read_off_an_eldarica_derivation(self):
        encoder = Encoder(p(AT_MOST))
        self.assertEqual([v for v, _ in encoder.state()], ['len', 'l1'])
        # Prefix states (len, #b): b then a; the query step reads the last symbol.
        trace = 'unsat\n\n0: FALSE -> 1\n1: Inv(2, 1) -> 2\n2: Inv(1, 1) -> 3\n3: Inv(0, 0)\n'
        self.assertEqual(witness(encoder, trace, 'check'), ('b', 'a', 'a'))
        self.assertIsNone(witness(encoder, 'sat\n', 'check'))

    def test_shortest_violation_uses_the_evaluator(self):
        self.assertEqual(shortest_violation(p(COUNT_EQ), p(AT_MOST)), ('b',))
        self.assertIsNone(shortest_violation(p(COUNT_EQ), p(COUNT_EQ_2), max_length=8))
        self.assertEqual(shortest_violation(p(AT_MOST), None, 'check'), ('a',))


@unittest.skipUnless(Z3 or ELDARICA, 'needs z3 or Eldarica')
class SolverTests(unittest.TestCase):
    def solvers(self):
        return [s for s, exe in (('z3', Z3), ('eldarica', ELDARICA)) if exe]

    def decide(self, a, b, relation='equivalent'):
        encoder = Encoder(p(a), p(b) if b else None)
        return encoder, {s: solve(encoder.smtlib(relation), s, timeout=60) for s in self.solvers()}

    def test_equivalent_counting_programs_are_proved(self):
        for a, b in ((COUNT_EQ, COUNT_EQ_2), (DYCK, DYCK_PAST)):
            _, results = self.decide(a, b)
            for solver, r in results.items():
                self.assertEqual(r.verdict, 'PROVED', (solver, r.output[-300:]))

    def test_refutations_come_with_a_violating_word(self):
        for a, b, relation in ((COUNT_EQ, AT_MOST, 'equivalent'), (AT_MOST, COUNT_EQ, 'subset'),
                               (AT_MOST, None, 'check'), (COUNT_EQ, DYCK, 'disjoint')):
            encoder, results = self.decide(a, b, relation)
            for solver, r in results.items():
                self.assertEqual(r.verdict, 'NOT PROVED', (solver, relation))
                if solver == 'eldarica':
                    word = witness(encoder, r.output, relation)
                    self.assertIsNotNone(word)
                    self.assertTrue(violates(relation, Evaluator(p(a)).accepts(word),
                                             Evaluator(p(b)).accepts(word) if b else None))

    def test_recomputed_previous_values_and_lemmas(self):
        self.assertIsNone(shortest_violation(p(TWICE_BALANCED), p(NEVER), max_length=10))
        for solver, r in self.decide(TWICE_BALANCED, NEVER)[1].items():
            self.assertEqual(r.verdict, 'PROVED', solver)
        encoder = Encoder(p(ANBN), p(ANBN_LEARNED))
        lemmas = linear_lemmas(encoder, Z3)
        # #(a after the first b) + #(leading a's) + #b = length
        self.assertTrue(any(l.startswith('(= ') for l in lemmas), lemmas)
        for solver in self.solvers():
            self.assertEqual(solve(encoder.smtlib('equivalent', lemmas), solver, timeout=60).verdict, 'PROVED', solver)

    @unittest.skipUnless(Z3, 'needs z3')
    def test_lemmas_are_inductive_facts_only(self):
        # A wrong candidate equality must not survive: CA = CB holds on the
        # sampled prefix of length 0 only, and the bounds always hold.
        encoder = Encoder(p(COUNT_EQ), p(AT_MOST))
        self.assertEqual(linear_lemmas(encoder, Z3), ['(>= len 0)', '(>= l1 0)'])

    def test_subset_proved(self):
        for solver, r in self.decide(DYCK, COUNT_EQ, 'subset')[1].items():
            self.assertEqual(r.verdict, 'PROVED', solver)

    def test_proofs_agree_with_exhaustive_evaluation(self):
        programs = [COUNT_EQ, COUNT_EQ_2, AT_MOST, DYCK, DYCK_PAST]
        solver = self.solvers()[0]
        for a, b in itertools.combinations(programs, 2):
            verdict = solve(Encoder(p(a), p(b)).smtlib(), solver, timeout=60).verdict
            disagreement = shortest_violation(p(a), p(b), max_length=10)
            self.assertNotEqual(verdict, 'UNKNOWN', (a, b))
            self.assertEqual(verdict == 'PROVED', disagreement is None, (a, b, disagreement))


if __name__ == '__main__':
    unittest.main()
