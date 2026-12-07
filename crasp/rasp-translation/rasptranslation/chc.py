"""C-RASP verification as constrained Horn clauses (``rasp crasp verify --route chc``).

Equivalence is described below; ``subset``, ``disjoint`` and ``check`` (one
program accepts every nonempty word) change only the violation in the query.

The two programs read the same word in lockstep. A predicate ``Inv`` over the
joint state holds after every prefix, and the query asks for one more step at
which the two outputs differ. The clauses are satisfiable (an inductive
invariant exists) exactly when the programs agree on every nonempty word,
which is C-RASP equivalence: both reject the empty word by definition.

The state after reading ``w`` is

* ``len = |w|`` (the next position),
* the number of occurrences of every symbol but the first (the first is
  ``len`` minus the others),
* one counter for every other prefix count ``#P``: shared between the two
  programs when ``P`` depends on the current symbol and position only,
* for every body ``P`` of a windowed count ``#<(s,e) P``, its values at the
  last ``K`` positions (``K`` the largest offset).

Counts that the state already determines are not stored again: ``#P`` for a
``P`` that depends on the symbol only is a sum of symbol counters, and for a
``P`` that depends on the position only it has a closed form in ``len``. The
less redundant the state, the smaller the invariant a solver has to find.

A step reads one symbol and evaluates both programs at the new position. Each
rule value at that position is an auxiliary variable of the step clause,
constrained by its definition, so the clauses are linear in the size of the
programs; ``div`` and ``mod`` by constants become linear constraints on
auxiliary variables. Same-position dependency cycles are rejected, since their
equations would not determine the values. Dependencies through earlier
positions are fine: those values are part of the state.

The semantics follow the evaluator in :mod:`rasptranslation.transformer` and
``Core.scala``: 0-based positions, case-insensitive rule names, the last of
duplicate definitions wins, windows clipped to the word.
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
from dataclasses import dataclass
from itertools import product
from fractions import Fraction
from typing import Dict, FrozenSet, List, Optional, Sequence, Tuple

from rasptranslation.rasp.ast_nodes import (
    CRASP, BoolAtomBoolRule, BoolAtomComparison, BoolAtomEqual, BoolAtomInitial, BoolAtomPositionPeriod,
    BoolExprAnd, BoolExprNot, BoolExprOr, CountAtomConst, CountAtomCountRule, CountAtomCounting,
    CountExprAdd, CountExprConditional, CountExprMax, CountExprMin, CountExprSubtract)


class ChcError(ValueError):
    """The programs cannot be encoded (unknown rule, same-position cycle, ...)."""


def window(e: CountAtomCounting, i: int) -> Tuple[int, int]:
    """Positions [lo, hi] a counting atom reads at position i (before clipping)."""
    s, t = e.range_start, e.range_end
    if s is None and t is None:
        return 0, i
    if t is None:
        return i - s, i - s
    if s is None:
        return i - t, i
    return min(i - t, i - s), max(i - t, i - s)


def offsets(e: CountAtomCounting) -> Optional[List[int]]:
    """Offsets k >= 0 (position i - k) a windowed atom reads; None for a prefix count."""
    if e.range_start is None and e.range_end is None:
        return None
    lo, hi = window(e, 0)
    return sorted({-p for p in range(lo, hi + 1) if p <= 0})


def _valid_period(e: BoolAtomPositionPeriod) -> bool:
    return e.period > 0 and 0 <= e.offset < e.period


def _sym(name: str) -> str:
    return re.sub(r'[^A-Za-z0-9_]', '_', name)


Table = FrozenSet[Tuple[int, int]]   # (symbol index, position mod L) where a body holds


class _Program:
    def __init__(self, tag: str, program: CRASP, output: str):
        self.tag = tag
        self.program = program
        self.bools = {r.name.lower(): r.body for r in program.bool_rules}
        self.counts = {r.name.lower(): r.body for r in program.count_rules}
        self.output = output.lower()
        if self.output not in self.bools:
            raise ChcError(f'program {tag} has no Boolean rule {output}')


def bar(t: str) -> str:
    """Quote primed names for SMT-LIB: x' becomes |x'|."""
    return re.sub(r"(?<![|A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)'", r"|\1'|", t)


class Encoder:
    def __init__(self, a: CRASP, b: Optional[CRASP] = None, output_a: str = 'Out', output_b: str = 'Out'):
        """b is None for a property of a alone (relation 'check')."""
        self.progs = [_Program('a', a, output_a)] + ([_Program('b', b, output_b)] if b is not None else [])
        self.alphabet = sorted(set(a.alphabet) | (set(b.alphabet) if b is not None else set()))
        if not self.alphabet:
            raise ChcError('empty alphabet')
        self.index = {c: i for i, c in enumerate(self.alphabet)}
        periods = set()
        for p in self.progs:
            self._check_cycles(p)
            for e in list(p.bools.values()) + list(p.counts.values()):
                periods |= set(self._periods(e))
        self.modulus = math.lcm(*periods) if periods else 1
        self._tables: Dict[Tuple[str, str], Optional[Table]] = {}
        # State, filled by _collect.
        self.uses_letters = False
        self.uses_len = bool(periods)
        self.mixed: Dict[Table, str] = {}                 # shared counters
        self.counters: Dict[Tuple[str, str], str] = {}    # per-program counters (tag, repr(body))
        self.counter_body: Dict[str, Tuple[_Program, object]] = {}
        self.history: Dict[object, Tuple[str, int, _Program, object]] = {}  # key -> (stem, depth, prog, body)
        self.moduli = set()
        for p in self.progs:
            for e in list(p.bools.values()) + list(p.counts.values()):
                self._collect(p, e)
        # Windowed bodies whose value one position back follows from the state
        # (they read counts and the position, not the symbol): that value is
        # recomputed from the previous counts instead of stored as a bit.
        self.derived = {key for key, (_, _, p, body) in self.history.items()
                        if self._derivable(p, body, frozenset())}
        self.old_moduli = set()
        self.old_rules: Dict[str, Tuple[_Program, str, str]] = {}

    # -- analysis ---------------------------------------------------------

    def _children(self, e):
        if isinstance(e, (BoolExprAnd, BoolExprOr, BoolAtomComparison, BoolAtomEqual,
                          CountExprAdd, CountExprSubtract, CountExprMin, CountExprMax)):
            return [e.left, e.right]
        if isinstance(e, BoolExprNot):
            return [e.expr]
        if isinstance(e, CountExprConditional):
            return [e.expr_then, e.expr_else]
        if isinstance(e, CountAtomCounting):
            return [e.bool_expr]
        return []

    def _periods(self, e):
        if isinstance(e, BoolAtomPositionPeriod) and _valid_period(e):
            yield e.period
        for c in self._children(e):
            yield from self._periods(c)

    def _name(self, p: _Program, kind: str, name: str) -> str:
        table = p.bools if kind == 'b' else p.counts
        if name.lower() not in table:
            raise ChcError(f"unknown {'Boolean' if kind == 'b' else 'count'} rule {name} in program {p.tag}")
        return name.lower()

    def _deps(self, p: _Program, e):
        """Rules e reads at the same position."""
        if isinstance(e, BoolAtomBoolRule):
            yield 'b', self._name(p, 'b', e.bool_rule_name)
        elif isinstance(e, CountAtomCountRule):
            yield 'c', self._name(p, 'c', e.count_rule_name)
        elif isinstance(e, CountExprConditional):
            yield 'b', self._name(p, 'b', e.bool_rule_name)
        if isinstance(e, CountAtomCounting):
            ks = offsets(e)
            if not (ks is None or 0 in ks):
                return
        for c in self._children(e):
            yield from self._deps(p, c)

    def _check_cycles(self, p: _Program) -> None:
        graph = {('b', n): list(self._deps(p, e)) for n, e in p.bools.items()}
        graph.update({('c', n): list(self._deps(p, e)) for n, e in p.counts.items()})
        state: Dict[Tuple[str, str], int] = {}

        def visit(node):
            state[node] = 1
            for target in graph[node]:
                if state.get(target) == 1:
                    raise ChcError(f'same-position dependency cycle through {target[1]} in program {p.tag}')
                if target not in state:
                    visit(target)
            state[node] = 2

        for node in graph:
            if node not in state:
                visit(node)

    def _table(self, p: _Program, e) -> Optional[Table]:
        """Where e holds as a function of (symbol, position mod L), if it depends
        on nothing else (Boolean rules are inlined); None otherwise."""
        key = (p.tag, repr(e))
        if key not in self._tables:
            self._tables[key] = None
            if self._local(p, e, frozenset()):
                self._tables[key] = frozenset(
                    (s, r) for s, r in product(range(len(self.alphabet)), range(self.modulus))
                    if self._holds(p, e, s, r))
        return self._tables[key]

    def _local(self, p: _Program, e, seen) -> bool:
        if isinstance(e, (BoolExprAnd, BoolExprOr)):
            return self._local(p, e.left, seen) and self._local(p, e.right, seen)
        if isinstance(e, BoolExprNot):
            return self._local(p, e.expr, seen)
        if isinstance(e, BoolAtomBoolRule):
            n = self._name(p, 'b', e.bool_rule_name)
            return n not in seen and self._local(p, p.bools[n], seen | {n})
        return isinstance(e, (BoolAtomInitial, BoolAtomPositionPeriod))

    def _holds(self, p: _Program, e, s: int, r: int) -> bool:
        if isinstance(e, BoolExprAnd):
            return self._holds(p, e.left, s, r) and self._holds(p, e.right, s, r)
        if isinstance(e, BoolExprOr):
            return self._holds(p, e.left, s, r) or self._holds(p, e.right, s, r)
        if isinstance(e, BoolExprNot):
            return not self._holds(p, e.expr, s, r)
        if isinstance(e, BoolAtomBoolRule):
            return self._holds(p, p.bools[e.bool_rule_name.lower()], s, r)
        if isinstance(e, BoolAtomInitial):
            return self.index.get(e.char) == s
        if isinstance(e, BoolAtomPositionPeriod):
            return _valid_period(e) and r % e.period == e.offset
        raise AssertionError(e)

    def _kind(self, table: Table) -> str:
        symbols, phases = range(len(self.alphabet)), range(self.modulus)
        if all(((s, r) in table) == ((s, 0) in table) for s in symbols for r in phases):
            return 'letters'
        if all(((s, r) in table) == ((0, r) in table) for s in symbols for r in phases):
            return 'periodic'
        return 'mixed'

    def _derivable(self, p: _Program, e, seen) -> bool:
        """e at a position follows from the prefix counts up to it and the
        position: it reads no symbol and no windowed count."""
        if isinstance(e, BoolAtomInitial):
            return False
        if isinstance(e, CountAtomCounting):
            return offsets(e) is None
        if isinstance(e, (BoolAtomBoolRule, CountAtomCountRule, CountExprConditional)):
            kind, name = next(iter(self._deps(p, e)))
            if (kind, name) not in seen:
                body = p.bools[name] if kind == 'b' else p.counts[name]
                if not self._derivable(p, body, seen | {(kind, name)}):
                    return False
        return all(self._derivable(p, c, seen) for c in self._children(e))

    def _history_key(self, p: _Program, body):
        table = self._table(p, body)
        return ('pure', table) if table is not None else (p.tag, repr(body))

    def _collect(self, p: _Program, e) -> None:
        for c in self._children(e):
            self._collect(p, c)
        if not isinstance(e, CountAtomCounting):
            return
        ks = offsets(e)
        table = self._table(p, e.bool_expr)
        if ks is None:
            self.uses_len = True
            if table is None:
                key = (p.tag, repr(e.bool_expr))
                if key not in self.counters:
                    name = f'{p.tag}_n{len(self.counters)}'
                    self.counters[key] = name
                    self.counter_body[name] = (p, e.bool_expr)
            elif self._kind(table) == 'letters':
                self.uses_letters = True
            elif self._kind(table) == 'mixed' and table not in self.mixed:
                self.mixed[table] = f's_n{len(self.mixed)}'
        else:
            key = self._history_key(p, e.bool_expr)
            depth = max(ks + [0])
            stem, old, _, _ = self.history.get(key, (f'h{len(self.history)}', 0, p, e.bool_expr))
            self.history[key] = (stem, max(old, depth), p, e.bool_expr)

    # -- state ------------------------------------------------------------

    def state(self) -> List[Tuple[str, str]]:
        """(name, sort) of every state variable, in predicate argument order."""
        vs = []
        if self.uses_len or self.uses_letters:
            vs.append(('len', 'Int'))
        if self.uses_letters:
            vs += [(f'l{i}', 'Int') for i in range(1, len(self.alphabet))]
        vs += [(v, 'Int') for v in self.mixed.values()]
        vs += [(v, 'Int') for v in self.counters.values()]
        for key, (stem, depth, _, _) in self.history.items():
            first = 2 if key in self.derived else 1
            vs += [(f'{stem}_{k}', 'Bool') for k in range(first, depth + 1)]
        return vs or [('z', 'Int')]

    # -- terms at the new position ------------------------------------------

    def _phase(self, rs: List[int]) -> str:
        self.moduli.add(self.modulus)
        ph = [f'(= len_r{self.modulus} {r})' for r in rs]
        return ph[0] if len(ph) == 1 else f"(or {' '.join(ph)})"

    def _table_term(self, table: Table) -> str:
        """The body with this table at the new position (symbol sym, position len)."""
        cases = []
        for s in range(len(self.alphabet)):
            rs = [r for r in range(self.modulus) if (s, r) in table]
            if len(rs) == self.modulus:
                cases.append(f'(= sym {s})')
            elif rs:
                cases.append(f'(and (= sym {s}) {self._phase(rs)})')
        if not cases:
            return 'false'
        return cases[0] if len(cases) == 1 else f"(or {' '.join(cases)})"

    def _letter_count(self, i: int, old: bool = False) -> str:
        q, n = ('', 'len') if old else ("'", '(+ len 1)')
        if i > 0:
            return f"l{i}{q}"
        rest = ' '.join(f"l{j}{q}" for j in range(1, len(self.alphabet)))
        return f'(- {n} {rest})' if rest else n

    def _prefix_term(self, p: _Program, body, old: bool = False) -> str:
        """#body over positions 0..len (old: 0..len-1)."""
        q = '' if old else "'"
        table = self._table(p, body)
        if table is None:
            return self.counters[(p.tag, repr(body))] + q
        kind = self._kind(table)
        if kind == 'letters':
            terms = [self._letter_count(s, old) for s in range(len(self.alphabet)) if (s, 0) in table]
            if not terms:
                return '0'
            return terms[0] if len(terms) == 1 else f"(+ {' '.join(terms)})"
        if kind == 'periodic':
            L = self.modulus
            R = [r for r in range(L) if (0, r) in table]
            if not R:
                return '0'
            if L == 1:
                return 'len' if old else '(+ len 1)'
            self.moduli.add(L)
            n = 'len' if old else 'len1'
            parts = [f'(* {len(R)} {n}_d{L})'] + [f'(ite (< {r} {n}_r{L}) 1 0)' for r in R]
            return f"(+ {' '.join(parts)})"
        return self.mixed[table] + q

    def _rule(self, p: _Program, kind: str, name: str, old: bool) -> str:
        n = self._name(p, kind, name)
        if not old:
            return f'{p.tag}_{kind}_{_sym(n)}'
        v = f'{p.tag}_o{kind}_{_sym(n)}'
        self.old_rules.setdefault(v, (p, kind, n))
        return v

    def _back(self, p: _Program, body) -> str:
        """A derivable body at the previous position (false before the word)."""
        return f'(and (<= 1 len) {self._b(p, body, True)})'

    def _b(self, p: _Program, e, old: bool = False) -> str:
        """e at the new position len (old: at len - 1, derivable bodies only)."""
        if isinstance(e, BoolExprAnd):
            return f'(and {self._b(p, e.left, old)} {self._b(p, e.right, old)})'
        if isinstance(e, BoolExprOr):
            return f'(or {self._b(p, e.left, old)} {self._b(p, e.right, old)})'
        if isinstance(e, BoolExprNot):
            return f'(not {self._b(p, e.expr, old)})'
        if isinstance(e, BoolAtomInitial):
            assert not old
            return f'(= sym {self.index[e.char]})' if e.char in self.index else 'false'
        if isinstance(e, BoolAtomPositionPeriod):
            if not _valid_period(e):
                return 'false'
            if e.period == 1:
                return 'true'
            if old:
                self.old_moduli.add(e.period)
                return f'(= lenm1_r{e.period} {e.offset})'
            self.moduli.add(e.period)
            return f'(= len_r{e.period} {e.offset})'
        if isinstance(e, BoolAtomBoolRule):
            return self._rule(p, 'b', e.bool_rule_name, old)
        if isinstance(e, BoolAtomComparison):
            return f"({'<' if e.strict else '<='} {self._c(p, e.left, old)} {self._c(p, e.right, old)})"
        if isinstance(e, BoolAtomEqual):
            return f'(= {self._c(p, e.left, old)} {self._c(p, e.right, old)})'
        raise ChcError(f'unsupported Boolean expression {e!r}')

    def _c(self, p: _Program, e, old: bool = False) -> str:
        if isinstance(e, CountAtomConst):
            v = int(e.value)
            return str(v) if v >= 0 else f'(- {-v})'
        if isinstance(e, CountAtomCountRule):
            return self._rule(p, 'c', e.count_rule_name, old)
        if isinstance(e, CountAtomCounting):
            ks = offsets(e)
            if ks is None:
                return self._prefix_term(p, e.bool_expr, old)
            assert not old
            key = self._history_key(p, e.bool_expr)
            stem = self.history[key][0]

            def at(k):
                if k == 0:
                    return self._b(p, e.bool_expr)
                if k == 1 and key in self.derived:
                    return self._back(p, e.bool_expr)
                return f'{stem}_{k}'
            terms = [f'(ite {at(k)} 1 0)' for k in ks]
            if not terms:
                return '0'
            return terms[0] if len(terms) == 1 else f"(+ {' '.join(terms)})"
        if isinstance(e, CountExprConditional):
            guard = self._rule(p, 'b', e.bool_rule_name, old)
            return f'(ite {guard} {self._c(p, e.expr_then, old)} {self._c(p, e.expr_else, old)})'
        if isinstance(e, CountExprAdd):
            return f'(+ {self._c(p, e.left, old)} {self._c(p, e.right, old)})'
        if isinstance(e, CountExprSubtract):
            return f'(- {self._c(p, e.left, old)} {self._c(p, e.right, old)})'
        if isinstance(e, CountExprMin):
            l, r = self._c(p, e.left, old), self._c(p, e.right, old)
            return f'(ite (<= {l} {r}) {l} {r})'
        if isinstance(e, CountExprMax):
            l, r = self._c(p, e.left, old), self._c(p, e.right, old)
            return f'(ite (>= {l} {r}) {l} {r})'
        raise ChcError(f'unsupported count expression {e!r}')

    # -- clauses ------------------------------------------------------------

    def step(self) -> Tuple[List[Tuple[str, str]], List[str]]:
        """Auxiliary variables and constraints of one step (primed: after it)."""
        state = self.state()
        aux = [('sym', 'Int')]
        defs = ['(<= 0 sym)', f'(< sym {len(self.alphabet)})']
        for p in self.progs:
            for n, e in p.bools.items():
                aux.append((f'{p.tag}_b_{_sym(n)}', 'Bool'))
                defs.append(f'(= {p.tag}_b_{_sym(n)} {self._b(p, e)})')
            for n, e in p.counts.items():
                aux.append((f'{p.tag}_c_{_sym(n)}', 'Int'))
                defs.append(f'(= {p.tag}_c_{_sym(n)} {self._c(p, e)})')
        names = [v for v, _ in state]
        if 'len' in names:
            defs.append("(= len' (+ len 1))")
        if 'z' in names:
            defs.append("(= z' 0)")
        if self.uses_letters:
            for i in range(1, len(self.alphabet)):
                defs.append(f"(= l{i}' (+ l{i} (ite (= sym {i}) 1 0)))")
        for table, v in self.mixed.items():
            defs.append(f"(= {v}' (+ {v} (ite {self._table_term(table)} 1 0)))")
        for v, (p, body) in self.counter_body.items():
            defs.append(f"(= {v}' (+ {v} (ite {self._b(p, body)} 1 0)))")
        for key, (stem, depth, p, body) in self.history.items():
            if key in self.derived:
                if depth >= 2:
                    defs.append(f"(= {stem}_2' {self._back(p, body)})")
                first = 3
            else:
                if depth >= 1:
                    defs.append(f"(= {stem}_1' {self._b(p, body)})")
                first = 2
            for k in range(first, depth + 1):
                defs.append(f"(= {stem}_{k}' {stem}_{k - 1})")
        # Rule values at the previous position, for the derived windowed bodies.
        done = set()
        while len(done) < len(self.old_rules):
            v = next(x for x in self.old_rules if x not in done)
            done.add(v)
            p, kind, n = self.old_rules[v]
            aux.append((v, 'Bool' if kind == 'b' else 'Int'))
            defs.append(f'(= {v} {self._b(p, p.bools[n], True) if kind == "b" else self._c(p, p.counts[n], True)})')
        for m in sorted(self.old_moduli):
            aux += [(f'lenm1_d{m}', 'Int'), (f'lenm1_r{m}', 'Int')]
            defs += [f'(= (- len 1) (+ (* {m} lenm1_d{m}) lenm1_r{m}))', f'(<= 0 lenm1_r{m})', f'(< lenm1_r{m} {m})']
        # Division and remainder of the position by constants, as linear constraints.
        for m in sorted(x for x in self.moduli if x > 1):
            aux += [(f'len_d{m}', 'Int'), (f'len_r{m}', 'Int'), (f'len1_d{m}', 'Int'), (f'len1_r{m}', 'Int')]
            defs += [f'(= len (+ (* {m} len_d{m}) len_r{m}))', f'(<= 0 len_r{m})', f'(< len_r{m} {m})',
                     f'(= (+ len 1) (+ (* {m} len1_d{m}) len1_r{m}))', f'(<= 0 len1_r{m})', f'(< len1_r{m} {m})']
        return aux, [bar(d) for d in defs]

    def smtlib(self, relation: str = 'equivalent', lemmas: Sequence[str] = ()) -> str:
        """Clauses that are satisfiable iff the relation holds on all nonempty words:
        'equivalent' (a = b), 'subset' (a implies b), 'disjoint' (not both),
        'check' (a accepts every nonempty word; needs no b). ``lemmas`` are
        facts about the state proved inductive beforehand (:func:`linear_lemmas`);
        they are assumed of the state before each step."""
        if (relation == 'check') != (len(self.progs) == 1):
            raise ChcError(f"relation {relation} takes {'one program' if relation == 'check' else 'two programs'}")
        state = self.state()
        aux, defs = self.step()
        defs = list(lemmas) + defs

        def decl(vs):
            return ' '.join(f'(|{v}| {s})' if "'" in v else f'({v} {s})' for v, s in vs)

        old = ' '.join(v for v, _ in state)
        new = ' '.join(f"|{v}'|" for v, _ in state)
        sorts = ' '.join(s for _, s in state)
        primed = [(v + "'", s) for v, s in state]
        init = ' '.join(f'(= {v} {"false" if s == "Bool" else "0"})' for v, s in state)
        out_a = f'a_b_{_sym(self.progs[0].output)}'
        out_b = f'b_b_{_sym(self.progs[1].output)}' if len(self.progs) > 1 else None
        violation = {'equivalent': f'(not (= {out_a} {out_b}))', 'subset': f'(and {out_a} (not {out_b}))',
                     'disjoint': f'(and {out_a} {out_b})', 'check': f'(not {out_a})'}[relation]
        step = [f'           {d}' for d in defs]
        lines = [
            '(set-logic HORN)',
            '; C-RASP equivalence: Inv holds after every prefix; no step reaches different outputs.',
            f'; symbols: {" ".join(f"{i}={c}" for c, i in self.index.items())}',
            f'; relation: {relation}',
            f'(declare-fun Inv ({sorts}) Bool)',
            f'(assert (forall ({decl(state)}) (=> (and {init} true) (Inv {old}))))',
            f'(assert (forall ({decl(state + primed + aux)})',
            f'  (=> (and (Inv {old})', *step, f'      ) (Inv {new}))))',
            f'(assert (forall ({decl(state + primed + aux)})',
            f'  (=> (and (Inv {old})', *step, f'           {violation}', '      ) false)))',
            '(check-sat)',
        ]
        return '\n'.join(lines) + '\n'


# ----------------------------------------------------------------------------
# The same transition system as a Lustre node, for Kind2
# ----------------------------------------------------------------------------

def _sexp(text: str):
    tokens = re.findall(r"\(|\)|\|[^|]*\||[^\s()]+", text)
    pos = 0

    def parse():
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        if tok != '(':
            return tok
        items = []
        while tokens[pos] != ')':
            items.append(parse())
        pos += 1
        return items
    return parse()


_LUSTRE_OPS = {'and': 'and', 'or': 'or', '=': '=', '<=': '<=', '<': '<', '>=': '>=', '>': '>', '+': '+', '*': '*'}


def _lustre(e, rename) -> str:
    if isinstance(e, str):
        name = e.strip('|')
        if re.fullmatch(r'-?\d+', name) or name in ('true', 'false'):
            return name
        return rename(name)
    op, args = e[0], [_lustre(a, rename) for a in e[1:]]
    if op == 'not':
        return f'(not {args[0]})'
    if op == 'ite':
        return f'(if {args[0]} then {args[1]} else {args[2]})'
    if op == '-':
        return f'(- {args[0]})' if len(args) == 1 else '(' + ' - '.join(args) + ')'
    if op == '=' and len(args) == 2:
        return f'({args[0]} = {args[1]})'
    if op in _LUSTRE_OPS:
        return '(' + f' {_LUSTRE_OPS[op]} '.join(args) + ')'
    raise ChcError(f'no Lustre form for {op}')


def lustre(encoder: Encoder, relation: str = 'equivalent', lemmas: Sequence[str] = ()) -> str:
    """The lockstep product as one Lustre node over the symbol stream S (one
    symbol per instant, every prefix a word). Each state variable x is the pair
    x (before the step, 0/false initially) and x_n (after it); the property is
    checked after every prefix, and the lemmas are extra checks on the state."""
    if (relation == 'check') != (len(encoder.progs) == 1):
        raise ChcError(f"relation {relation} takes {'one program' if relation == 'check' else 'two programs'}")
    state = encoder.state()
    aux, defs = encoder.step()
    names = {v for v, _ in state}

    def rename(name):
        if name.endswith("'"):
            return name[:-1] + '_n'
        return 'S' if name == 'sym' else name
    sort = {'Int': 'int', 'Bool': 'bool'}
    equations, defined = [], set()
    for d in defs:
        e = _sexp(d)
        if e[0] == '=' and isinstance(e[1], str):
            target = e[1].strip('|')
            if target.endswith("'") or target in {v for v, _ in aux}:
                equations.append(f'  {rename(target)} = {_lustre(e[2], rename)};')
                defined.add(target)
    # Division and remainder by constants: Lustre has them.
    for v, _ in aux:
        m = re.fullmatch(r'(len|len1|lenm1)_([dr])(\d+)', v)
        if m:
            base = {'len': 'len', 'len1': '(len + 1)', 'lenm1': '(len - 1)'}[m.group(1)]
            equations.append(f"  {v} = {base} {'div' if m.group(2) == 'd' else 'mod'} {m.group(3)};")
            defined.add(v)
    missing = [v for v, _ in aux if v not in defined and v != 'sym'] + \
        [v for v in names if v + "'" not in defined]
    if missing:
        raise ChcError(f'undefined in the Lustre node: {missing}')
    for v, s in state:
        init = 'false' if s == 'Bool' else '0'
        equations.append(f'  {v} = {init} -> pre({v}_n);')
    out_a = f'a_b_{_sym(encoder.progs[0].output)}'
    out_b = f'b_b_{_sym(encoder.progs[1].output)}' if len(encoder.progs) > 1 else None
    good = {'equivalent': f'{out_a} = {out_b}', 'subset': f'(not {out_a}) or {out_b}',
            'disjoint': f'(not {out_a}) or (not {out_b})', 'check': out_a}[relation]
    local = [f'{v}: {sort[s]};' for v, s in state] + [f'{v}_n: {sort[s]};' for v, s in state] + \
        [f'{v}: {sort[s]};' for v, s in aux if v != 'sym']
    checks = [f'  check {_lustre(_sexp(l), rename)};' for l in lemmas] + [f'  check {good};']
    return '\n'.join([
        f'-- C-RASP {relation} as a transition system: symbols {" ".join(f"{i}={c}" for c, i in encoder.index.items())}',
        'node top (S: int) returns ();',
        f'(*@contract assume 0 <= S and S < {len(encoder.alphabet)}; *)',
        'var', *[f'  {x}' for x in local], 'let', *equations, *checks, 'tel', ''])


# ----------------------------------------------------------------------------
# Linear lemmas: equalities between counters, mined from runs and proved inductive
# ----------------------------------------------------------------------------

def state_values(encoder: Encoder, word: Sequence[str]) -> List[Dict[str, int]]:
    """The integer state variables after every prefix of word (empty first)."""
    from rasptranslation.transformer import Evaluator
    expr_b = {p.tag: Evaluator(p.program).semantics(word)[1] for p in encoder.progs}
    names = [v for v, s in encoder.state() if s == 'Int']
    holds = {}
    for table, v in encoder.mixed.items():
        holds[v] = [(encoder.index[c], j % encoder.modulus) in table for j, c in enumerate(word)]
    for v, (p, body) in encoder.counter_body.items():
        holds[v] = [expr_b[p.tag](body, j) for j in range(len(word))]
    for i in range(1, len(encoder.alphabet)):
        holds[f'l{i}'] = [encoder.index[c] == i for c in word]
    rows = []
    for t in range(len(word) + 1):
        row = {}
        for v in names:
            row[v] = t if v == 'len' else 0 if v == 'z' else sum(holds[v][:t])
        rows.append(row)
    return rows


def _affine_equalities(names: List[str], rows: List[Dict[str, int]]) -> List[Dict[str, int]]:
    """Integer coefficients c (with c['1'] the constant) of every equality
    sum c[v] * v + c['1'] = 0 that all rows satisfy: the null space of the rows."""
    cols = names + ['1']
    m = [[Fraction(r[v]) for v in names] + [Fraction(1)] for r in rows]
    pivots, rank = [], 0
    for c in range(len(cols)):
        pr = next((i for i in range(rank, len(m)) if m[i][c] != 0), None)
        if pr is None:
            continue
        m[rank], m[pr] = m[pr], m[rank]
        m[rank] = [x / m[rank][c] for x in m[rank]]
        for i in range(len(m)):
            if i != rank and m[i][c] != 0:
                m[i] = [x - m[i][c] * y for x, y in zip(m[i], m[rank])]
        pivots.append(c)
        rank += 1
    result = []
    for free in (c for c in range(len(cols)) if c not in pivots):
        vec = [Fraction(0)] * len(cols)
        vec[free] = Fraction(1)
        for i, pc in enumerate(pivots):
            vec[pc] = -m[i][free]
        scale = math.lcm(*[x.denominator for x in vec])
        ints = [int(x * scale) for x in vec]
        g = math.gcd(*ints)
        result.append({cols[k]: x // g for k, x in enumerate(ints) if x})
    return result


def _term(eq: Dict[str, int], primed: bool) -> str:
    """sum c[v] * v + c['1'] = 0, or >= 0 when eq has the key '>='."""
    op = '>=' if eq.get('>=') else '='
    eq = {v: c for v, c in eq.items() if v != '>='}
    parts = []
    for v, c in eq.items():
        atom = str(abs(c)) if v == '1' else (f"{v}'" if primed else v)
        if v != '1' and abs(c) != 1:
            atom = f'(* {abs(c)} {atom})'
        parts.append(atom if c > 0 else f'(- {atom})')
    return bar(f"({op} (+ {' '.join(parts)} 0) 0)" if len(parts) > 1 else f'({op} {parts[0]} 0)')


def linear_lemmas(encoder: Encoder, z3: Optional[str] = None, words: int = 60, length: int = 10,
                  seed: int = 0, timeout: int = 20) -> List[str]:
    """Equalities between the integer state variables (and their lower bound 0)
    that hold after every prefix and are inductive: mined from random words, then filtered with Z3
    until each follows from all of them across one step (Houdini). Returns
    SMT-LIB terms over the state before a step; [] when Z3 is not found."""
    import random
    exe = shutil.which(z3 or 'z3')
    names = [v for v, s in encoder.state() if s == 'Int']
    if not exe or len(names) < 2:
        return []
    rng = random.Random(seed)
    rows = []
    for _ in range(words):
        word = [rng.choice(encoder.alphabet) for _ in range(rng.randint(1, length))]
        rows += state_values(encoder, word)
    # Every integer state variable is a count; equalities need those bounds.
    candidates = [{v: 1, '>=': 1} for v in names] + [eq for eq in _affine_equalities(names, rows) if len(eq) > 1]
    state = encoder.state()
    aux, defs = encoder.step()
    decls = [f'(declare-const {v} {s})' for v, s in state] \
        + [f"(declare-const |{v}'| {s})" for v, s in state] + [f'(declare-const {v} {s})' for v, s in aux]
    while candidates:
        old = [_term(eq, False) for eq in candidates]
        checks = [f"(push) (assert (not {_term(eq, True)})) (check-sat) (pop)" for eq in candidates]
        text = '\n'.join(decls + [f'(assert {d})' for d in defs] + [f'(assert {t})' for t in old] + checks) + '\n'
        try:
            done = subprocess.run([exe, '-in', f'-T:{timeout}'], input=text, capture_output=True, text=True,
                                  timeout=timeout + 5)
        except (subprocess.TimeoutExpired, OSError):
            return []
        answers = [l.strip() for l in done.stdout.splitlines() if l.strip() in ('sat', 'unsat', 'unknown')]
        if len(answers) != len(candidates):
            return []
        kept = [eq for eq, a in zip(candidates, answers) if a == 'unsat']
        if len(kept) == len(candidates):
            return old
        candidates = kept
    return []


# ----------------------------------------------------------------------------
# Solving
# ----------------------------------------------------------------------------

@dataclass
class ChcResult:
    verdict: str            # 'PROVED', 'NOT PROVED' or 'UNKNOWN'
    solver: str
    output: str


SOLVERS = ('eldarica', 'z3')


def solver_command(solver: str, timeout: int, executable: Optional[str] = None) -> List[str]:
    """The command line that reads the clauses on stdin. Eldarica prints a
    counterexample derivation (-cex) after unsat, which :func:`witness` decodes."""
    default = {'eldarica': 'eld', 'z3': 'z3'}.get(solver)
    if default is None:
        raise ValueError(f'unknown CHC solver {solver}')
    exe = shutil.which(executable or default)
    if not exe:
        raise RuntimeError(f'{solver} not found: ' + (
            'pass --eldarica PATH or set ELDARICA_BIN' if solver == 'eldarica' else 'pass --z3 PATH or set Z3_BIN'))
    return [exe, '-in', '-cex', f'-t:{timeout}'] if solver == 'eldarica' else [exe, '-in', f'-T:{timeout}']


def classify(stdout: str) -> str:
    """sat (an inductive invariant exists) is PROVED, unsat is NOT PROVED."""
    answers = [l.strip() for l in stdout.splitlines() if l.strip() in ('sat', 'unsat', 'unknown')]
    return {'sat': 'PROVED', 'unsat': 'NOT PROVED'}.get(answers[0] if answers else '', 'UNKNOWN')


def solve(clauses: str, solver: str = 'eldarica', timeout: int = 120,
          executable: Optional[str] = None) -> ChcResult:
    command = solver_command(solver, timeout, executable)
    try:
        done = subprocess.run(command, input=clauses, capture_output=True, text=True, timeout=timeout + 15)
    except subprocess.TimeoutExpired:
        return ChcResult('UNKNOWN', solver, 'timeout')
    return ChcResult(classify(done.stdout), solver, done.stdout + done.stderr)


def violates(relation: str, out_a: bool, out_b: Optional[bool]) -> bool:
    return {'equivalent': lambda: out_a != out_b, 'subset': lambda: out_a and not out_b,
            'disjoint': lambda: out_a and out_b, 'check': lambda: not out_a}[relation]()


def cex_length(output: str) -> Optional[int]:
    """Length of the word behind an Eldarica counterexample (-cex): one Inv
    state per prefix, starting with the empty one, plus the final step."""
    states = re.findall(r'^\s*\d+: Inv\(', output, re.M)
    return len(states) if states else None


def cex_states(output: str) -> List[List[str]]:
    """The Inv states of an Eldarica counterexample (-cex), first prefix first.
    Eldarica numbers the derivation from the query down to the init clause."""
    found = [(int(n), args) for n, args in re.findall(r'^\s*(\d+): Inv\((.*)\)', output, re.M)]
    return [[x.strip() for x in args.split(',')] for _, args in sorted(found, reverse=True)]


def witness(encoder: Encoder, output: str, relation: str = 'equivalent',
            limit: int = 200_000) -> Optional[Tuple[str, ...]]:
    """A word that violates the relation, read off an Eldarica counterexample.

    The trace gives the state after every prefix. The symbol counters fix every
    symbol but the last (the query step reads it), and the word is confirmed
    with the reference evaluator. Without symbol counters, every symbol is a
    candidate and the candidate words are searched up to ``limit``."""
    states = cex_states(output)
    if not states:
        return None
    names = [v for v, _ in encoder.state()]
    k = len(encoder.alphabet)
    letters = encoder.alphabet
    candidates: List[List[int]] = []
    for before, after in zip(states, states[1:]):
        if encoder.uses_letters:
            diffs = [int(after[names.index(f'l{i}')]) - int(before[names.index(f'l{i}')]) for i in range(1, k)]
            candidates.append([diffs.index(1) + 1] if 1 in diffs else [0])
        else:
            candidates.append(list(range(k)))
    candidates.append(list(range(k)))
    progs = encoder.progs
    from rasptranslation.transformer import Evaluator
    ea = Evaluator(progs[0].program)
    eb = Evaluator(progs[1].program) if len(progs) > 1 else None
    for n, choice in enumerate(product(*candidates)):
        if n >= limit:
            return None
        word = tuple(letters[i] for i in choice)
        if violates(relation, ea.accepts(word, progs[0].output),
                    eb.accepts(word, progs[1].output) if eb else None):
            return word
    return None


def shortest_violation(a: CRASP, b: Optional[CRASP] = None, relation: str = 'equivalent',
                       output_a: str = 'Out', output_b: str = 'Out', min_length: int = 1,
                       max_length: int = 12, limit: int = 2_000_000) -> Optional[Tuple[str, ...]]:
    """The shortest word of length >= min_length that violates the relation,
    by breadth-first search with the reference evaluator; None if there is none
    within the bounds."""
    from rasptranslation.transformer import Evaluator
    ea = Evaluator(a)
    eb = Evaluator(b) if b is not None else None
    alphabet = sorted(set(a.alphabet) | (set(b.alphabet) if b is not None else set()))
    seen = 0
    for n in range(max(1, min_length), max_length + 1):
        for word in product(alphabet, repeat=n):
            if violates(relation, ea.accepts(word, output_a), eb.accepts(word, output_b) if eb else None):
                return word
            seen += 1
            if seen >= limit:
                return None
    return None


def shortest_disagreement(a: CRASP, b: CRASP, output_a: str = 'Out', output_b: str = 'Out',
                          max_length: int = 12, limit: int = 2_000_000) -> Optional[Tuple[str, ...]]:
    return shortest_violation(a, b, 'equivalent', output_a, output_b, 1, max_length, limit)
