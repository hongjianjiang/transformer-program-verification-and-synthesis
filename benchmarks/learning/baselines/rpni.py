#!/usr/bin/env python3
"""RPNI (Oncina & Garcia 1992): passive DFA learning by red-blue state merging.

A synthesis baseline for the B-RASP / C-RASP learners. RPNI is the classic
grammatical-inference algorithm for regular languages: it identifies any
regular language in the limit from a characteristic sample, runs in polynomial
time, and returns a DFA consistent with every training word. It has no search
budget and no seed, so it gives one deterministic answer per sample.

Words that leave the learned DFA (missing transition) or end in a state no
training word labeled are rejected.

As a library:   dfa = learn(rows); dfa.accepts(word)
As a script:    rpni.py train.csv [eval.csv ...] [--json]
"""
import argparse
from collections import deque
import json
from pathlib import Path
import sys
import time


class DFA:
    def __init__(self, alphabet, delta, accepting, start=0):
        self.alphabet, self.delta, self.accepting, self.start = alphabet, delta, accepting, start

    def accepts(self, word):
        q = self.start
        for ch in word:
            q = self.delta.get(q, {}).get(ch)
            if q is None:
                return False
        return q in self.accepting

    @property
    def states(self):
        return len(self.delta)

    def to_json(self):
        return {'alphabet': self.alphabet, 'start': self.start, 'accepting': sorted(self.accepting),
                'delta': {str(q): t for q, t in self.delta.items()}}


class _Automaton:
    """Mutable automaton with an undo log, so a failed merge can be rolled back."""

    def __init__(self):
        self.trans = [{}]
        self.label = [None]
        self.log = []

    def add_word(self, word, positive):
        q = 0
        for ch in word:
            nxt = self.trans[q].get(ch)
            if nxt is None:
                nxt = len(self.trans)
                self.trans.append({})
                self.label.append(None)
                self.trans[q][ch] = nxt
            q = nxt
        if self.label[q] is not None and self.label[q] != positive:
            raise ValueError(f'contradictory labels for {word!r}')
        self.label[q] = positive

    def set_trans(self, q, ch, target):
        self.log.append(('t', q, ch, self.trans[q].get(ch)))
        self.trans[q][ch] = target

    def set_label(self, q, value):
        self.log.append(('l', q, None, self.label[q]))
        self.label[q] = value

    def undo(self, mark):
        while len(self.log) > mark:
            kind, q, ch, old = self.log.pop()
            if kind == 'l':
                self.label[q] = old
            elif old is None:
                del self.trans[q][ch]
            else:
                self.trans[q][ch] = old

    def fold(self, r, b):
        """Fold the tree rooted at blue state b into r; False on a label conflict."""
        stack = [(r, b)]
        while stack:
            r, b = stack.pop()
            if self.label[b] is not None:
                if self.label[r] is None:
                    self.set_label(r, self.label[b])
                elif self.label[r] != self.label[b]:
                    return False
            for ch, bc in self.trans[b].items():
                rc = self.trans[r].get(ch)
                if rc is None:
                    self.set_trans(r, ch, bc)
                else:
                    stack.append((rc, bc))
        return True


def learn(rows, alphabet=None):
    """rows: iterable of (word, label). Returns a DFA consistent with all rows."""
    rows = list(rows)
    alphabet = alphabet or sorted({ch for w, _ in rows for ch in w})
    a = _Automaton()
    for word, positive in sorted(rows, key=lambda r: (len(r[0]), r[0])):
        a.add_word(word, positive)
    red = [0]
    red_set = {0}

    def blues():
        # Children of red states that are not red, in canonical (shortlex) order
        # of their access words, which red-blue RPNI requires.
        out = []
        for q in red:
            for ch in alphabet:
                c = a.trans[q].get(ch)
                if c is not None and c not in red_set:
                    out.append((q, ch, c))
        return out

    while True:
        candidates = blues()
        if not candidates:
            break
        parent, ch, b = candidates[0]
        merged = False
        for r in red:
            mark = len(a.log)
            a.set_trans(parent, ch, r)
            if a.fold(r, b):
                a.log.clear()  # commit
                merged = True
                break
            a.undo(mark)
        if not merged:
            red.append(b)
            red_set.add(b)
        # keep red in shortlex order of access words: BFS order suffices here
    # Renumber the reachable part.
    index, order, queue = {0: 0}, [0], deque([0])
    while queue:
        q = queue.popleft()
        for ch in alphabet:
            c = a.trans[q].get(ch)
            if c is not None and c not in index:
                index[c] = len(order)
                order.append(c)
                queue.append(c)
    delta = {index[q]: {ch: index[c] for ch, c in a.trans[q].items()} for q in order}
    accepting = {index[q] for q in order if a.label[q]}
    return DFA(alphabet, delta, accepting)


def equivalent(dfa, machine, max_len=200):
    """Breadth-first search of the product of a learned DFA and a reference
    automaton (make_classic.Machine). Returns ('PROVED', None) when the product
    is exhausted with no disagreement, ('NOT PROVED', witness) for a shortest
    distinguishing word, or ('UNKNOWN', None) if max_len is reached first (only
    possible for infinite-state references)."""
    from make_classic import DEAD
    start = (dfa.start, machine.start)
    seen, queue = {start}, deque([(start, '')])
    alphabet = sorted(set(dfa.alphabet) | set(machine.alphabet))
    while queue:
        (q, m), word = queue.popleft()
        mine = q is not None and q in dfa.accepting
        ref = m != DEAD and machine._accept(m)
        if mine != ref:
            return 'NOT PROVED', word
        if len(word) >= max_len:
            return 'UNKNOWN', None
        for ch in alphabet:
            nq = dfa.delta.get(q, {}).get(ch) if q is not None else None
            nm = machine.step(m, ch) if ch in machine.alphabet else DEAD
            if (nq, nm) not in seen:
                seen.add((nq, nm))
                queue.append(((nq, nm), word + ch))
    return 'PROVED', None


def read_rows(path):
    rows = []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line:
            rows.append((line[2:], line[0] == '+'))
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('train')
    p.add_argument('eval', nargs='*')
    p.add_argument('--json', action='store_true')
    args = p.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'cli'))
    from rasp import summarize_scores
    start = time.monotonic()
    dfa = learn(read_rows(args.train))
    out = {'states': dfa.states, 'seconds': round(time.monotonic() - start, 3), 'splits': {}}
    for path in args.eval:
        rows = read_rows(path)
        out['splits'][path] = summarize_scores(rows, [dfa.accepts(w) for w, _ in rows])
    if args.json:
        print(json.dumps(out))
    else:
        print(f"{dfa.states} states, {out['seconds']}s")
        for path, s in out['splits'].items():
            print(f"  {path}: accuracy {s['accuracy']:.4f}")


if __name__ == '__main__':
    sys.exit(main())
