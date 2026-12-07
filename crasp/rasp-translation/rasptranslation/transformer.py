"""Compile a C-RASP program into a softmax transformer.

The construction follows Yang and Chiang, "Counting Like Transformers:
Compiling Temporal Counting Logic Into Softmax Transformers" (arXiv:2404.04393),
Section 5, and the transformer is the one defined there: a BOS token is
prepended, every block is post-norm,

    A' = LN(SA(A) + A),    B(A) = LN(FFN(A') + A'),

attention is softmax over the positions j <= i (future masking), the FFN has
one ReLU hidden layer, and LN(x) = (x - mean(x)) / std(x) without gain or bias.

How exactness is kept at every input length
-------------------------------------------
Every quantity is stored as a coordinate pair (-x, +x), so every residual
vector has mean 0 and LN only rescales it by a positive factor that depends on
the position. All weights are bias-free and every FFN computes a positively
homogeneous function (built from ReLU and linear maps only), so that factor
never changes a sign: a Boolean is read off as the sign of its + coordinate.

  * A count #P is one uniform attention head (W_Q = W_K = 0). It averages
    the bit (P + T)/2 of every position j <= i, which gives U * C / (i+1),
    where T is a constant "true" coordinate of magnitude U. Averaging the BOS
    bit the same way gives q = U / (i+1), the unit in which counts and
    constants are compared.
  * A comparison C1 <= C2 is the FFN clamp(E + q/2, -q/2, q/2) with
    E = (C2 - C1) * q. Counts are integers, so the result is exactly +q/2 or
    -q/2 (the paper's gtz trick).
  * Boolean combinations are one FFN layer over inputs of equal magnitude a
    (the canonical DNF trick of the paper). Before each DNF layer every
    Boolean is clamped to +-q/2, so after it all live coordinates have the
    same magnitude, LN maps every position to the same scale, and the next
    uniform attention averages like-for-like values. Count coordinates are
    zeroed at that point, as in the paper.
  * +, -, constants (c * q), min, max and conditionals are FFN layers
    (min(x, y) = x - ReLU(x - y); a conditional selects with a big-M ReLU whose
    bound is computed from the expression).

Two extensions beyond the paper's C-RASP, both needed by this repository's
programs, change the architecture and are reported in the model summary:

  * `% m = r` reads a periodic position encoding (one-hot of the word position
    modulo m), the K_t[#; MOD] extension of the paper's Section 6.
  * `#<(k) P` and windows `#<(s, e) P` use attention heads with a relative
    position bias (0 at offset k, -inf elsewhere; a head with no admissible
    key outputs 0). These read P at exactly one earlier position.

Programs whose dependencies go around a cycle through `#<` (a definition at i
that needs itself at i-1) need depth that grows with the input length; they
are rejected, as are programs with same-position cycles.
"""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from rasptranslation.rasp.ast_nodes import (
    CRASP,
    BoolAtomBoolRule,
    BoolAtomComparison,
    BoolAtomEqual,
    BoolAtomInitial,
    BoolAtomPositionPeriod,
    BoolExpr,
    BoolExprAnd,
    BoolExprNot,
    BoolExprOr,
    CountAtomConst,
    CountAtomCountRule,
    CountAtomCounting,
    CountExpr,
    CountExprAdd,
    CountExprConditional,
    CountExprMax,
    CountExprMin,
    CountExprSubtract,
)

try:
    import numpy as np
except ImportError as error:  # pragma: no cover - reported by the CLI
    raise ImportError('compiling C-RASP to a transformer requires numpy: python3 -m pip install numpy') from error

BOS_TOKEN = '<bos>'
MAX_DNF_ATOMS = 14


class CompileError(ValueError):
    """The program is outside the fragment this compiler handles."""


# ----------------------------------------------------------------------------
# Reference semantics (mirrors crasp/src/main/scala/Crasp/Core.scala)
# ----------------------------------------------------------------------------

class Evaluator:
    """Evaluate a C-RASP program on a word: the output rule at the last
    position; the empty word is rejected. Positions are 0-based word positions."""

    def __init__(self, program: CRASP):
        self.bools = {r.name.lower(): r.body for r in program.bool_rules}
        self.counts = {r.name.lower(): r.body for r in program.count_rules}

    def accepts(self, word: Sequence[str], output: str = 'Out') -> bool:
        if not word:
            return False
        rule_b, _, _ = self.semantics(word)
        return rule_b(output, len(word) - 1)

    def semantics(self, word: Sequence[str]):
        """(rule_b, expr_b, expr_c) on this word: values of rules and expressions
        at a position, memoized."""
        memo_b: Dict[Tuple[str, int], bool] = {}
        memo_c: Dict[Tuple[str, int], int] = {}
        n = len(word)

        def rule_b(name: str, i: int) -> bool:
            if i < 0 or i >= n:
                return False
            key = (name.lower(), i)
            if key not in memo_b:
                memo_b[key] = expr_b(self.bools[key[0]], i)
            return memo_b[key]

        def rule_c(name: str, i: int) -> int:
            if i < 0 or i >= n:
                return 0
            key = (name.lower(), i)
            if key not in memo_c:
                memo_c[key] = expr_c(self.counts[key[0]], i)
            return memo_c[key]

        def expr_b(e: BoolExpr, i: int) -> bool:
            if isinstance(e, BoolExprAnd):
                return expr_b(e.left, i) and expr_b(e.right, i)
            if isinstance(e, BoolExprOr):
                return expr_b(e.left, i) or expr_b(e.right, i)
            if isinstance(e, BoolExprNot):
                return not expr_b(e.expr, i)
            if isinstance(e, BoolAtomInitial):
                return 0 <= i < n and word[i] == e.char
            if isinstance(e, BoolAtomPositionPeriod):
                return e.period > 0 and i % e.period == e.offset
            if isinstance(e, BoolAtomBoolRule):
                return rule_b(e.bool_rule_name, i)
            if isinstance(e, BoolAtomComparison):
                left, right = expr_c(e.left, i), expr_c(e.right, i)
                return left < right if e.strict else left <= right
            if isinstance(e, BoolAtomEqual):
                return expr_c(e.left, i) == expr_c(e.right, i)
            raise CompileError(f'unsupported Boolean expression {e!r}')

        def expr_c(e: CountExpr, i: int) -> int:
            if isinstance(e, CountAtomConst):
                return int(e.value)
            if isinstance(e, CountAtomCountRule):
                return rule_c(e.count_rule_name, i)
            if isinstance(e, CountAtomCounting):
                lo, hi = window(e, i)
                lo, hi = max(0, lo), min(i, hi, n - 1)
                return sum(1 for j in range(lo, hi + 1) if expr_b(e.bool_expr, j))
            if isinstance(e, CountExprConditional):
                return expr_c(e.expr_then, i) if rule_b(e.bool_rule_name, i) else expr_c(e.expr_else, i)
            if isinstance(e, CountExprAdd):
                return expr_c(e.left, i) + expr_c(e.right, i)
            if isinstance(e, CountExprSubtract):
                return expr_c(e.left, i) - expr_c(e.right, i)
            if isinstance(e, CountExprMin):
                return min(expr_c(e.left, i), expr_c(e.right, i))
            if isinstance(e, CountExprMax):
                return max(expr_c(e.left, i), expr_c(e.right, i))
            raise CompileError(f'unsupported count expression {e!r}')

        return rule_b, expr_b, expr_c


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
    """The fixed offsets k >= 0 (position i - k) a windowed atom reads; None for a prefix count."""
    if e.range_start is None and e.range_end is None:
        return None
    lo, hi = window(e, 0)
    return sorted({-p for p in range(lo, hi + 1) if p <= 0})


# ----------------------------------------------------------------------------
# The transformer
# ----------------------------------------------------------------------------

@dataclass
class Head:
    query: np.ndarray            # (d_head, d_model)
    key: np.ndarray              # (d_head, d_model)
    value: np.ndarray            # (d_model, d_model): writes straight into the residual stream
    offset: Optional[int] = None  # relative bias: 0 at i - j == offset, -inf elsewhere


@dataclass
class Block:
    heads: List[Head]
    w1: np.ndarray               # (hidden, d_model)
    w2: np.ndarray               # (d_model, hidden)


@dataclass
class Transformer:
    vocab: List[str]
    embedding: np.ndarray        # (len(vocab), d_model)
    periods: Dict[int, List[int]]  # m -> the + coordinates of the one-hot (word position mod m)
    blocks: List[Block]
    readout: int                 # + coordinate of the output Boolean
    slots: List[str] = field(default_factory=list)

    @property
    def d_model(self) -> int:
        return self.embedding.shape[1]

    def embed(self, word: Sequence[str]) -> np.ndarray:
        tokens = [BOS_TOKEN, *word]
        index = {t: k for k, t in enumerate(self.vocab)}
        x = np.stack([self.embedding[index[t]] for t in tokens]).astype(np.float64)
        for m, plus in self.periods.items():
            for col in range(len(tokens)):
                hot = (col - 1) % m       # word position = column - 1
                for r, p in enumerate(plus):
                    sign = 1.0 if r == hot else -1.0
                    x[col, p] += sign
                    x[col, p + 1] -= sign
        return x

    @staticmethod
    def layer_norm(x: np.ndarray) -> np.ndarray:
        centred = x - x.mean(axis=1, keepdims=True)
        return centred / np.sqrt((centred ** 2).mean(axis=1, keepdims=True))

    @staticmethod
    def attention(head: Head, x: np.ndarray) -> np.ndarray:
        n = x.shape[0]
        q, k = x @ head.query.T, x @ head.key.T
        scores = q @ k.T / np.sqrt(max(1, head.query.shape[0]))
        i, j = np.indices((n, n))
        allowed = j <= i
        if head.offset is not None:
            allowed &= (i - j) == head.offset
        scores = np.where(allowed, scores, -np.inf)
        out = np.zeros_like(x)
        rows = allowed.any(axis=1)  # a query with no admissible key attends nowhere (output 0)
        s = scores[rows]
        weights = np.exp(s - s.max(axis=1, keepdims=True))
        weights /= weights.sum(axis=1, keepdims=True)
        out[rows] = weights @ (x @ head.value.T)
        return out

    def forward(self, word: Sequence[str]) -> np.ndarray:
        x = self.embed(word)
        for block in self.blocks:
            attended = sum((self.attention(h, x) for h in block.heads), np.zeros_like(x))
            x = self.layer_norm(attended + x)
            x = self.layer_norm(np.maximum(x @ block.w1.T, 0.0) @ block.w2.T + x)
        return x

    def accepts(self, word: Sequence[str]) -> bool:
        return bool(self.forward(word)[-1, self.readout] > 0)

    def summary(self) -> Dict[str, object]:
        return {'d_model': self.d_model, 'blocks': len(self.blocks),
                'heads': [len(b.heads) for b in self.blocks],
                'relative_offset_heads': sum(h.offset is not None for b in self.blocks for h in b.heads),
                'ffn_hidden': [int(b.w1.shape[0]) for b in self.blocks],
                'periodic_encodings': sorted(self.periods),
                'parameters': int(self.embedding.size + sum(
                    h.query.size + h.key.size + h.value.size for b in self.blocks for h in b.heads)
                    + sum(b.w1.size + b.w2.size for b in self.blocks))}

    def save(self, path: Path) -> None:
        arrays = {'embedding': self.embedding}
        meta = {'vocab': self.vocab, 'readout': self.readout, 'slots': self.slots,
                'periods': {str(m): v for m, v in self.periods.items()}, 'blocks': []}
        for b, block in enumerate(self.blocks):
            arrays[f'b{b}_w1'], arrays[f'b{b}_w2'] = block.w1, block.w2
            for h, head in enumerate(block.heads):
                arrays[f'b{b}_h{h}_q'], arrays[f'b{b}_h{h}_k'], arrays[f'b{b}_h{h}_v'] = head.query, head.key, head.value
            meta['blocks'].append([head.offset for head in block.heads])
        arrays['meta'] = np.frombuffer(json.dumps(meta).encode(), dtype=np.uint8)
        with open(path, 'wb') as handle:
            np.savez_compressed(handle, **arrays)

    @classmethod
    def load(cls, path: Path) -> 'Transformer':
        data = np.load(path)
        meta = json.loads(bytes(data['meta']).decode())
        blocks = [Block([Head(data[f'b{b}_h{h}_q'], data[f'b{b}_h{h}_k'], data[f'b{b}_h{h}_v'], offset)
                         for h, offset in enumerate(heads)], data[f'b{b}_w1'], data[f'b{b}_w2'])
                  for b, heads in enumerate(meta['blocks'])]
        return cls(meta['vocab'], data['embedding'], {int(m): v for m, v in meta['periods'].items()},
                   blocks, meta['readout'], meta['slots'])


# ----------------------------------------------------------------------------
# Compiler
# ----------------------------------------------------------------------------

Lin = Dict[int, float]  # + coordinate -> coefficient


class _Ffn:
    """One FFN layer: ReLU units over the input stream, writing to + coordinates
    (the - coordinate always receives the negation)."""

    def __init__(self):
        self.units: List[Tuple[Lin, Lin]] = []  # (input weights, output weights)
        self.direct: Dict[int, Lin] = {}       # target <- linear function of the input

    def relu(self, inputs: Lin, outputs: Lin) -> None:
        self.units.append((dict(inputs), dict(outputs)))

    def add_linear(self, target: int, inputs: Lin, coef: float = 1.0) -> None:
        row = self.direct.setdefault(target, {})
        for slot, c in inputs.items():
            row[slot] = row.get(slot, 0.0) + coef * c

    def matrices(self, d: int) -> Tuple[np.ndarray, np.ndarray]:
        units = list(self.units)
        # Linear terms pass through ReLU(y) - ReLU(-y), one pair per distinct input slot.
        through: Dict[int, Lin] = {}
        for target, row in self.direct.items():
            for slot, c in row.items():
                if c:
                    through.setdefault(slot, {})[target] = through.get(slot, {}).get(target, 0.0) + c
        for slot, outs in through.items():
            units.append(({slot: 1.0}, outs))
            units.append(({slot: -1.0}, {t: -c for t, c in outs.items()}))
        w1 = np.zeros((max(1, len(units)), d))
        w2 = np.zeros((d, max(1, len(units))))
        for u, (inputs, outputs) in enumerate(units):
            for slot, c in inputs.items():
                w1[u, slot] += c          # read the + coordinate only
            for slot, c in outputs.items():
                w2[slot, u] += c
                w2[slot + 1, u] -= c
        return w1, w2


@dataclass
class _Node:
    """A count-valued quantity computed by an FFN at some depth inside a level."""
    depth: int
    slot: int
    bound: float  # |value| <= bound * T


class Compiler:
    def __init__(self, program: CRASP, output: str = 'Out'):
        self.program = program
        self.bools = {r.name: r.body for r in program.bool_rules}
        self.counts = {r.name: r.body for r in program.count_rules}
        self.bool_ci = {r.name.lower(): r.name for r in program.bool_rules}
        self.count_ci = {r.name.lower(): r.name for r in program.count_rules}
        self.output = self._bool_name(output)
        self.alphabet = sorted(program.alphabet)
        self.names: List[str] = []
        self._check_cycles()

    # -- names and dependency analysis ------------------------------------

    def _bool_name(self, name: str) -> str:
        if name in self.bools:
            return name
        if name.lower() in self.bool_ci:
            return self.bool_ci[name.lower()]
        raise CompileError(f'unknown Boolean rule {name}')

    def _count_name(self, name: str) -> str:
        if name in self.counts:
            return name
        if name.lower() in self.count_ci:
            return self.count_ci[name.lower()]
        raise CompileError(f'unknown count rule {name}')

    def _deps(self, e, past: bool = False):
        """(rule kind, name, reads-the-past) for every rule e refers to."""
        if isinstance(e, (BoolExprAnd, BoolExprOr, CountExprAdd, CountExprSubtract, CountExprMin, CountExprMax)):
            yield from self._deps(e.left, past)
            yield from self._deps(e.right, past)
        elif isinstance(e, BoolExprNot):
            yield from self._deps(e.expr, past)
        elif isinstance(e, BoolAtomBoolRule):
            yield 'b', self._bool_name(e.bool_rule_name), past
        elif isinstance(e, (BoolAtomComparison, BoolAtomEqual)):
            yield from self._deps(e.left, past)
            yield from self._deps(e.right, past)
        elif isinstance(e, CountAtomCountRule):
            yield 'c', self._count_name(e.count_rule_name), past
        elif isinstance(e, CountAtomCounting):
            ks = offsets(e)
            reads_past = past or (ks is not None and all(k > 0 for k in ks))
            yield from self._deps(e.bool_expr, reads_past)
        elif isinstance(e, CountExprConditional):
            yield 'b', self._bool_name(e.bool_rule_name), past
            yield from self._deps(e.expr_then, past)
            yield from self._deps(e.expr_else, past)

    def _check_cycles(self) -> None:
        graph = {('b', n): list(self._deps(b)) for n, b in self.bools.items()}
        graph.update({('c', n): list(self._deps(c)) for n, c in self.counts.items()})
        state: Dict[Tuple[str, str], int] = {}

        def visit(node, path_past):
            state[node] = 1
            for kind, name, past in graph[node]:
                target = (kind, name)
                if state.get(target) == 1:
                    if past or path_past:
                        raise CompileError(
                            f'{name} depends on itself at an earlier position (through #<): evaluating it needs '
                            f'a number of layers that grows with the input length, so no fixed transformer exists')
                    raise CompileError(f'same-position dependency cycle through {name}')
                if target not in state:
                    visit(target, path_past or past)
            state[node] = 2

        for node in graph:
            if node not in state:
                visit(node, False)

    # -- levels -----------------------------------------------------------

    def _level_b(self, e: BoolExpr) -> int:
        if isinstance(e, (BoolExprAnd, BoolExprOr)):
            return max(self._level_b(e.left), self._level_b(e.right))
        if isinstance(e, BoolExprNot):
            return self._level_b(e.expr)
        if isinstance(e, (BoolAtomInitial, BoolAtomPositionPeriod)):
            return 0
        if isinstance(e, BoolAtomBoolRule):
            return self.rule_level(self._bool_name(e.bool_rule_name))
        if isinstance(e, (BoolAtomComparison, BoolAtomEqual)):
            return max(self._level_c(e.left), self._level_c(e.right))
        raise CompileError(f'unsupported Boolean expression {e!r}')

    def _level_c(self, e: CountExpr) -> int:
        if isinstance(e, CountAtomConst):
            return 0
        if isinstance(e, CountAtomCountRule):
            return self._level_c(self.counts[self._count_name(e.count_rule_name)])
        if isinstance(e, CountAtomCounting):
            return self._level_b(e.bool_expr) + 1
        if isinstance(e, CountExprConditional):
            # The guard must be a finished Boolean (snapped at the end of its level).
            return max(self.rule_level(self._bool_name(e.bool_rule_name)) + 1,
                       self._level_c(e.expr_then), self._level_c(e.expr_else))
        if isinstance(e, (CountExprAdd, CountExprSubtract, CountExprMin, CountExprMax)):
            return max(self._level_c(e.left), self._level_c(e.right))
        raise CompileError(f'unsupported count expression {e!r}')

    def rule_level(self, name: str) -> int:
        if not hasattr(self, '_rule_levels'):
            self._rule_levels: Dict[str, int] = {}
        if name not in self._rule_levels:
            self._rule_levels[name] = self._level_b(self.bools[name])
        return self._rule_levels[name]

    # -- slots ------------------------------------------------------------

    # Pairs are laid out as (+x at p, -x at p+1); slot() returns p.
    def new_pair(self, name: str) -> int:
        p = len(self.names)
        self.names.extend([f'+{name}', f'-{name}'])
        return p

    # -- compilation ------------------------------------------------------

    def compile(self) -> Transformer:
        T = self.new_pair('true')
        BOS = self.new_pair('bos')
        letters = {a: self.new_pair(f'letter {a}') for a in self.alphabet}
        self.T, self.BOS = T, BOS
        self.booleans: List[int] = [T, BOS, *letters.values()]   # every live Boolean slot
        self.atom_slots: Dict[object, int] = {}   # atom key -> slot holding it (+-a)
        self.rule_slots: Dict[str, int] = {}      # Boolean rule -> slot
        self.body_slots: Dict[object, int] = {}   # masked count body (F & !BOS) -> slot
        self.periods: Dict[int, List[int]] = {}
        for a, p in letters.items():
            self.atom_slots[('letter', a)] = p
        # Periodic encodings for every % m used anywhere.
        for m in sorted(self._periods_used()):
            plus = [self.new_pair(f'pos mod {m} = {r}') for r in range(m)]
            self.periods[m] = plus
            self.booleans.extend(plus)

        needed_rules = self._reachable()
        top = max(self.rule_level(r) for r in needed_rules)
        blocks: List[Block] = []
        final = None
        for level in range(top + 1):
            rules = [r for r in self.program.bool_rules if r.name in needed_rules and self.rule_level(r.name) == level]
            bodies = [b for b in self._bodies(needed_rules) if self._level_b(b.bool_expr) == level]
            if level > 0:
                blocks.extend(self._count_stage(level, needed_rules))
            ffn = _Ffn()
            for rule in rules:
                self.rule_slots[rule.name] = self._dnf(ffn, rule.body, level, rule.name)
            for body in bodies:
                key = self._body_key(body)
                if key not in self.body_slots:
                    self.body_slots[key] = self._dnf(ffn, BoolExprAnd(body.bool_expr, BoolExprNot(_Bos())), level,
                                                     f'body {key}')
            if level == self.rule_level(self.output):
                final = self._dnf(ffn, BoolExprAnd(BoolAtomBoolRule(self.output), BoolExprNot(_Bos())), level,
                                  'accept')
            for slot in self._transient:
                ffn.add_linear(slot, {slot: 1.0}, -1.0)  # zero counts and intermediates
            self._transient = []
            blocks.append(self._block([], ffn))
        d = len(self.names)
        embedding = np.zeros((len(self.alphabet) + 1, d))
        vocab = [BOS_TOKEN, *self.alphabet]
        for t, token in enumerate(vocab):
            values = {T: 1.0, BOS: 1.0 if token == BOS_TOKEN else -1.0}
            for a, p in letters.items():
                values[p] = 1.0 if token == a else -1.0
            for p, v in values.items():
                embedding[t, p], embedding[t, p + 1] = v, -v
        # Blocks were built while slots were still being allocated; pad them to the final width.
        blocks = [self._pad(b, d) for b in blocks]
        return Transformer(vocab, embedding, self.periods, blocks, final, list(self.names))

    _transient: List[int] = []

    def _pad(self, block: Block, d: int) -> Block:
        def grow(m, rows_too):
            out = np.zeros((d if rows_too else m.shape[0], d))
            out[:m.shape[0] if rows_too else m.shape[0], :m.shape[1]] = m
            return out
        heads = [Head(grow(h.query, False), grow(h.key, False), grow(h.value, True), h.offset) for h in block.heads]
        w1 = np.zeros((block.w1.shape[0], d)); w1[:, :block.w1.shape[1]] = block.w1
        w2 = np.zeros((d, block.w2.shape[1])); w2[:block.w2.shape[0], :] = block.w2
        return Block(heads, w1, w2)

    def _block(self, heads: List[Head], ffn: _Ffn) -> Block:
        w1, w2 = ffn.matrices(len(self.names))
        return Block(heads, w1, w2)

    def _periods_used(self):
        found = set()

        def walk(e):
            if isinstance(e, BoolAtomPositionPeriod):
                if e.period <= 0:
                    raise CompileError('% 0 is not a period')
                found.add(e.period)
            for value in getattr(e, '__dict__', {}).values():
                if isinstance(value, (BoolExpr, CountExpr)):
                    walk(value)
        for body in [*self.bools.values(), *self.counts.values()]:
            walk(body)
        return found

    def _reachable(self) -> set:
        seen, stack = set(), [('b', self.output)]
        while stack:
            kind, name = stack.pop()
            if (kind, name) in seen:
                continue
            seen.add((kind, name))
            body = self.bools[name] if kind == 'b' else self.counts[name]
            stack.extend((k, n) for k, n, _ in self._deps(body))
        return {n for k, n in seen if k == 'b'}

    def _count_atoms(self, e, acc):
        if isinstance(e, CountAtomCounting):
            acc.append(e)
        elif isinstance(e, CountAtomCountRule):
            self._count_atoms(self.counts[self._count_name(e.count_rule_name)], acc)
        else:
            for value in getattr(e, '__dict__', {}).values():
                if isinstance(value, (BoolExpr, CountExpr)):
                    self._count_atoms(value, acc)
        return acc

    def _comparisons(self, e, acc):
        """Comparison atoms of a Boolean expression, without entering referenced rules."""
        if isinstance(e, (BoolAtomComparison, BoolAtomEqual)):
            acc.append(e)
        elif isinstance(e, (BoolExprAnd, BoolExprOr)):
            self._comparisons(e.left, acc)
            self._comparisons(e.right, acc)
        elif isinstance(e, BoolExprNot):
            self._comparisons(e.expr, acc)
        return acc

    def _bodies(self, rules) -> List[CountAtomCounting]:
        found = []
        for name in rules:
            for comparison in self._comparisons(self.bools[name], []):
                found.extend(self._count_atoms(comparison, []))
        return found

    @staticmethod
    def _body_key(body: CountAtomCounting):
        return repr(body.bool_expr)

    # -- one level of counting -------------------------------------------

    def _count_stage(self, level: int, rules) -> List[Block]:
        """Attention for the counts of this level, then the FFN layers that
        compute every comparison of this level and clamp all Booleans to +-q/2."""
        comparisons = []
        for name in sorted(rules):
            comparisons.extend(c for c in self._comparisons(self.bools[name], [])
                               if max(self._level_c(c.left), self._level_c(c.right)) == level)
        self._fresh_gtz: set = set()
        q = self.new_pair(f'q level {level}')
        self._transient = [q]
        uniform = Head(np.zeros((1, 1)), np.zeros((1, 1)), np.zeros((0, 0)))
        value: Dict[int, Lin] = {q: {self.BOS: 0.5, self.T: 0.5}}
        offset_values: Dict[int, Dict[int, Lin]] = {}
        self._prefix: Dict[str, int] = {}
        self._offset_raw: Dict[Tuple[str, int], int] = {}
        self._offset_units: Dict[Tuple[str, int], int] = {}  # per level: counts are recomputed at every level
        for c in comparisons:
            for atom in self._count_atoms(c, []):
                # Counts are recomputed at every level that needs them; their bodies stay in the stream.
                key = self._body_key(atom)
                body = self.body_slots[key]
                ks = offsets(atom)
                if ks is None:
                    if key not in self._prefix:
                        p = self.new_pair(f'#({key}) level {level}')
                        self._prefix[key] = p
                        self._transient.append(p)
                        value[p] = {body: 0.5, self.T: 0.5}
                else:
                    for k in ks:
                        if (key, k) not in self._offset_raw:
                            p = self.new_pair(f'{key} at i-{k}')
                            self._offset_raw[(key, k)] = p
                            self._transient.append(p)
                            offset_values.setdefault(k, {})[p] = {body: 0.5, self.T: 0.5}
        heads = [self._value_head(uniform, value)]
        for k, vals in sorted(offset_values.items()):
            heads.append(self._value_head(Head(np.zeros((1, 1)), np.zeros((1, 1)), np.zeros((0, 0)), k), vals))
        self.q = q
        # Build the count DAG: every nonlinear node gets a depth.
        self._layers: Dict[int, _Ffn] = {}
        outputs: List[Tuple[object, int]] = []
        for c in comparisons:
            key = repr(c)
            if key in self.atom_slots:
                continue
            if isinstance(c, BoolAtomEqual):
                ge = self._gtz(self._lin(c.right, level), self._lin(c.left, level), 0)
                le = self._gtz(self._lin(c.left, level), self._lin(c.right, level), 0)
                self.atom_slots[key] = ('and', ge, le)
            else:
                self.atom_slots[key] = self._gtz(self._lin(c.right, level), self._lin(c.left, level),
                                                 1 if c.strict else 0)
        depth = max([1, *self._layers])
        last = self._layers.setdefault(depth, _Ffn())
        # Clamp every live Boolean (and T) to +-q/2 in the last layer (the gtz outputs already are).
        for b in self.booleans:
            if b in self._fresh_gtz:
                continue
            # clamp(b, -q/2, q/2) = ReLU(b + q/2) - ReLU(b - q/2) - q/2, written as a replacement of b.
            last.relu({b: 1.0, q: 0.5}, {b: 1.0})
            last.relu({b: 1.0, q: -0.5}, {b: -1.0})
            last.add_linear(b, {q: 0.5, b: 1.0}, -1.0)
        blocks = []
        for d in range(1, depth + 1):
            ffn = self._layers.get(d, _Ffn())
            blocks.append(self._block(heads if d == 1 else [], ffn))
        return blocks

    def _value_head(self, head: Head, values: Dict[int, Lin]) -> Head:
        d = len(self.names)
        v = np.zeros((d, d))
        for target, inputs in values.items():
            for slot, c in inputs.items():
                v[target, slot] += c
                v[target + 1, slot] -= c
        return Head(np.zeros((1, d)), np.zeros((1, d)), v, head.offset)

    def _layer(self, depth: int) -> _Ffn:
        return self._layers.setdefault(depth, _Ffn())

    def _lin(self, e: CountExpr, level: int) -> Tuple[Lin, int, float]:
        """A count expression as (linear form over slots in units of q, depth of its inputs, bound in units of T)."""
        q = self.q
        if isinstance(e, CountAtomConst):
            v = int(e.value)
            return {q: float(v)}, 0, abs(v)
        if isinstance(e, CountAtomCountRule):
            return self._lin(self.counts[self._count_name(e.count_rule_name)], level)
        if isinstance(e, CountAtomCounting):
            key = self._body_key(e)
            ks = offsets(e)
            if ks is None:
                return {self._prefix[key]: 1.0}, 0, 1.0
            total: Lin = {}
            for k in ks:
                node = self._offset_unit(key, k)
                total[node] = total.get(node, 0.0) + 1.0
            return total, 1, float(len(ks))
        if isinstance(e, (CountExprAdd, CountExprSubtract)):
            (l, dl, bl), (r, dr, br) = self._lin(e.left, level), self._lin(e.right, level)
            sign = 1.0 if isinstance(e, CountExprAdd) else -1.0
            out = dict(l)
            for s, c in r.items():
                out[s] = out.get(s, 0.0) + sign * c
            return out, max(dl, dr), bl + br
        if isinstance(e, (CountExprMin, CountExprMax)):
            (l, dl, bl), (r, dr, br) = self._lin(e.left, level), self._lin(e.right, level)
            depth = max(dl, dr) + 1
            node = self.new_pair(f'{type(e).__name__} level {level}')
            self._transient.append(node)
            ffn = self._layer(depth)
            if isinstance(e, CountExprMin):   # min(x, y) = x - ReLU(x - y)
                ffn.add_linear(node, l)
                ffn.relu(_sub(l, r), {node: -1.0})
            else:                             # max(x, y) = x + ReLU(y - x)
                ffn.add_linear(node, l)
                ffn.relu(_sub(r, l), {node: 1.0})
            return {node: 1.0}, depth, max(bl, br)
        if isinstance(e, CountExprConditional):
            guard = self.rule_slots[self._bool_name(e.bool_rule_name)]
            (x, dx, bx), (y, dy, by) = self._lin(e.expr_then, level), self._lin(e.expr_else, level)
            depth = max(dx, dy) + 1
            node = self.new_pair(f'cond level {level}')
            self._transient.append(node)
            ffn = self._layer(depth)
            bound = max(bx, by)
            # sel(B, x) = ReLU(x + K(B - T)) - ReLU(-x + K(B - T)); B = +-T (all Booleans share T's magnitude here).
            for value_form, sign in ((x, 1.0), (y, -1.0)):
                gate = {guard: sign * bound, self.T: -bound}
                ffn.relu(_add(value_form, gate), {node: 1.0})
                ffn.relu(_add(_scale(value_form, -1.0), gate), {node: -1.0})
            return {node: 1.0}, depth, bound
        raise CompileError(f'unsupported count expression {e!r}')

    def _offset_unit(self, key: str, k: int) -> int:
        """q * P(i-k) = min(q, raw) where raw = T * P(i-k) from the offset head."""
        name = (key, k)
        if name not in self._offset_units:
            raw = self._offset_raw[(key, k)]
            node = self.new_pair(f'q*{key}(i-{k})')
            self._transient.append(node)
            ffn = self._layer(1)
            ffn.add_linear(node, {self.q: 1.0})
            ffn.relu({self.q: 1.0, raw: -1.0}, {node: -1.0})
            self._offset_units[name] = node
        return self._offset_units[name]

    def _gtz(self, big: Tuple[Lin, int, float], small: Tuple[Lin, int, float], strict: int) -> int:
        """Boolean small + strict <= big, as +-q/2: clamp(E + q/2, -q/2, q/2) = ReLU(E + q) - ReLU(E) - q/2."""
        (b, db, _), (s, ds, _) = big, small
        e = _sub(b, s)
        if strict:
            e[self.q] = e.get(self.q, 0.0) - strict
        depth = max(db, ds) + 1
        out = self.new_pair('cmp')
        self._fresh_gtz.add(out)
        ffn = self._layer(depth)
        ffn.relu(_add(e, {self.q: 1.0}), {out: 1.0})
        ffn.relu(e, {out: -1.0})
        ffn.add_linear(out, {self.q: -0.5})
        self.booleans.append(out)
        return out

    # -- Boolean formulas ----------------------------------------------------

    def _dnf(self, ffn: _Ffn, formula: BoolExpr, level: int, name: str) -> int:
        """One FFN layer computing formula as +-a, a = T, from atoms of magnitude a."""
        atoms: List[object] = []
        index: Dict[object, int] = {}

        def atom_of(e) -> object:
            if isinstance(e, BoolAtomInitial):
                if ('letter', e.char) not in self.atom_slots:
                    return ('const', False)  # a letter outside the alphabet never occurs
                return self.atom_slots[('letter', e.char)]
            if isinstance(e, _Bos):
                return self.BOS
            if isinstance(e, BoolAtomPositionPeriod):
                return self.periods[e.period][e.offset] if 0 <= e.offset < e.period else ('const', False)
            if isinstance(e, (BoolAtomComparison, BoolAtomEqual)):
                key = repr(e)
                if key not in self.atom_slots:
                    return ('const', self._constant_comparison(e))
                return self.atom_slots[key]
            raise AssertionError(e)

        def expand(e) -> object:
            """Expression tree over atom slots (ints), ('and', ...) pairs and constants."""
            if isinstance(e, BoolExprAnd):
                return ('&', expand(e.left), expand(e.right))
            if isinstance(e, BoolExprOr):
                return ('|', expand(e.left), expand(e.right))
            if isinstance(e, BoolExprNot):
                return ('!', expand(e.expr))
            if isinstance(e, BoolAtomBoolRule):
                rule = self._bool_name(e.bool_rule_name)
                if rule in self.rule_slots and self.rule_level(rule) < level:
                    return self.rule_slots[rule]
                return expand(self.bools[rule])
            a = atom_of(e)
            if isinstance(a, tuple) and a[0] == 'and':
                return ('&', a[1], a[2])
            return a

        tree = expand(formula)

        def collect(t):
            if isinstance(t, int):
                if t not in index:
                    index[t] = len(atoms)
                    atoms.append(t)
            elif isinstance(t, tuple) and t[0] in '&|!':
                for child in t[1:]:
                    collect(child)
        collect(tree)
        if len(atoms) > MAX_DNF_ATOMS:
            raise CompileError(f'{name} combines {len(atoms)} atoms; at most {MAX_DNF_ATOMS} are supported')

        def value(t, bits) -> bool:
            if isinstance(t, int):
                return bits[index[t]]
            if t[0] == 'const':
                return t[1]
            if t[0] == '!':
                return not value(t[1], bits)
            if t[0] == '&':
                return value(t[1], bits) and value(t[2], bits)
            return value(t[1], bits) or value(t[2], bits)

        out = self.new_pair(name)
        a = self.T
        # Boolean = 2 * sum(minterms) - a, minterm = ReLU(sum of literal bits - (k - 1) a), bit = (+-B + a) / 2.
        k = len(atoms)
        for bits in itertools.product((False, True), repeat=k):
            if not value(tree, bits):
                continue
            inputs: Lin = {a: -(k - 1) + 0.5 * k}
            for slot, bit in zip(atoms, bits):
                inputs[slot] = inputs.get(slot, 0.0) + (0.5 if bit else -0.5)
            ffn.relu(inputs, {out: 2.0})
        ffn.add_linear(out, {a: -1.0})
        self.booleans.append(out)
        return out

    def _constant_comparison(self, e) -> bool:
        try:
            left = _const_value(e.left, self)
            right = _const_value(e.right, self)
        except CompileError:
            raise CompileError(f'comparison {e!r} was not compiled at its level') from None
        if isinstance(e, BoolAtomEqual):
            return left == right
        return left < right if e.strict else left <= right


class _Bos(BoolExpr):
    """The BOS test, internal to the compiler."""


def _const_value(e: CountExpr, compiler: Compiler) -> int:
    if isinstance(e, CountAtomConst):
        return int(e.value)
    if isinstance(e, CountAtomCountRule):
        return _const_value(compiler.counts[compiler._count_name(e.count_rule_name)], compiler)
    if isinstance(e, (CountExprAdd, CountExprSubtract, CountExprMin, CountExprMax)):
        l, r = _const_value(e.left, compiler), _const_value(e.right, compiler)
        return {CountExprAdd: l + r, CountExprSubtract: l - r,
                CountExprMin: min(l, r), CountExprMax: max(l, r)}[type(e)]
    raise CompileError('not a constant')


def _add(x: Lin, y: Lin) -> Lin:
    out = dict(x)
    for s, c in y.items():
        out[s] = out.get(s, 0.0) + c
    return out


def _sub(x: Lin, y: Lin) -> Lin:
    return _add(x, _scale(y, -1.0))


def _scale(x: Lin, c: float) -> Lin:
    return {s: c * v for s, v in x.items()}


def compile_crasp(program: CRASP, output: str = 'Out') -> Transformer:
    return Compiler(program, output).compile()
