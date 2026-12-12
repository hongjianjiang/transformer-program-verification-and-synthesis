#!/usr/bin/env python3
"""Reference outputs of the Python C-RASP code, for checking the Scala port.

    PYTHONHASHSEED=0 python3 cli/golden/make_golden.py cli/target/golden-py

writes one file per input and output kind under OUTDIR. The Scala side
(raspv.golden.GoldenDump in cli/src/test) writes the same files, and
`cd cli && sbt test` (GoldenSuite) compares them when cli/target/golden-py
exists (or GOLDEN_PY names the folder).
Inputs: every .crasp file in the repository and every pair of programs the
paper's C-RASP experiments verify."""
import hashlib
import itertools
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'crasp/rasp-translation'))

from rasptranslation.api import parse, crasp_to_lustre, compare_to_lustre, Comparison  # noqa: E402
from rasptranslation import chc  # noqa: E402
from rasptranslation.transformer import Evaluator, compile_crasp  # noqa: E402

SKIP = ('/target/', '/.git/', '/node_modules/')


def inputs():
    files = sorted(p for p in ROOT.rglob('*.crasp') if not any(s in str(p) for s in SKIP))
    return [str(p.relative_to(ROOT)) for p in files]


def pairs():
    found = []
    for jl in ['benchmarks/learning/results/chc-20261206b/learned.jsonl',
               'benchmarks/learning/results/chc-20261206b/synth.jsonl',
               'benchmarks/literature/results/chc-20261206.jsonl']:
        for line in (ROOT / jl).read_text().splitlines():
            r = json.loads(line)
            found.append((r['reference'], r['program'], 'equivalent'))
    for line in (ROOT / 'benchmarks/literature/results/pairs.jsonl').read_text().splitlines():
        r = json.loads(line)
        if r.get('language') != 'crasp':
            continue
        a = f"benchmarks/literature/programs/crasp/{r['left']}.crasp"
        b = f"benchmarks/literature/programs/crasp/{r['right']}.crasp"
        if (ROOT / a).exists() and (ROOT / b).exists():
            found.append((a, b, r['relation']))
    seen, out = set(), []
    for p in found:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def key(path):
    return path.replace('/', '__')


def write(out, kind, name, text):
    d = out / kind
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text)


def err(e):
    return f'ERROR {type(e).__name__}: {e}\n'


def ast_text(p):
    lines = ['alphabet: ' + ' '.join(sorted(p.alphabet))]
    lines += [f'B {r.name} = {r.body!r}' for r in p.bool_rules]
    lines += [f'C {r.name} = {r.body!r}' for r in p.count_rules]
    return '\n'.join(lines) + '\n'


def words(alphabet, budget=1500):
    out, n = [()], 1
    while True:
        layer = list(itertools.product(alphabet, repeat=n))
        if len(out) + len(layer) > budget or n > 12:
            return out
        out += layer
        n += 1


def main():
    out = Path(sys.argv[1])
    z3 = os.environ.get('Z3_BIN', 'z3')
    programs = {}
    for f in inputs():
        k = key(f)
        try:
            p = parse(ROOT / f)
        except Exception as e:  # noqa: BLE001
            write(out, 'parse', k, err(e))
            continue
        programs[f] = p
        write(out, 'parse', k, ast_text(p))
        if not any(r.name == 'Out' for r in p.bool_rules):
            continue
        try:
            write(out, 'lustre-check', k, crasp_to_lustre(p, 'Out'))
        except Exception as e:  # noqa: BLE001
            write(out, 'lustre-check', k, err(e))
        try:
            write(out, 'chc-check', k, chc.Encoder(p, None, 'Out').smtlib('check'))
        except Exception as e:  # noqa: BLE001
            write(out, 'chc-check', k, err(e))
        alphabet = sorted(p.alphabet)
        try:
            ev = Evaluator(p)
            ws = words(alphabet)
            write(out, 'eval', k, ''.join('1' if ev.accepts(w, 'Out') else '0' for w in ws) + '\n')
        except Exception as e:  # noqa: BLE001
            ws = None
            write(out, 'eval', k, err(e))
        try:
            # The slot order depends on Python's set iteration (hash seed), so
            # only order-independent facts are compared: the summary, the slot
            # names, the readout and the accepted words.
            m = compile_crasp(p, 'Out')
            lines = [json.dumps(m.summary(), sort_keys=True), 'slots: ' + json.dumps(sorted(m.slots)),
                     f'readout: {m.slots[m.readout]}',
                     'periods: ' + json.dumps({str(a): len(b) for a, b in sorted(m.periods.items())}),
                     'offsets: ' + json.dumps(sorted(h.offset for blk in m.blocks for h in blk.heads
                                                     if h.offset is not None))]
            if ws is not None:
                lines.append('accepts: ' + ''.join('1' if m.accepts(list(w)) else '0' for w in ws[:400]))
            write(out, 'compile', k, '\n'.join(lines) + '\n')
        except Exception as e:  # noqa: BLE001
            write(out, 'compile', k, err(e))
    comparisons = {'equivalent': Comparison.EQUAL, 'subset': Comparison.SUBSET, 'disjoint': Comparison.DISJOINT}
    for a, b, rel in pairs():
        k = hashlib.sha1(f'{a}|{b}|{rel}'.encode()).hexdigest()[:16]
        header = f'{a}\n{b}\n{rel}\n'
        if a not in programs or b not in programs:
            write(out, 'pair', k, header + 'unparsed\n')
            continue
        pa, pb = programs[a], programs[b]
        write(out, 'pair', k, header)
        try:
            write(out, 'lustre-pair', k, compare_to_lustre(pa, 'Out', pb, 'Out', comparisons[rel]))
        except Exception as e:  # noqa: BLE001
            write(out, 'lustre-pair', k, err(e))
        try:
            enc = chc.Encoder(pa, pb, 'Out', 'Out')
            write(out, 'chc-pair', k, enc.smtlib(rel))
            lemmas = chc.linear_lemmas(enc, z3)
            write(out, 'lemmas-pair', k, ''.join(l + '\n' for l in lemmas))
            write(out, 'chc-pair-lemmas', k, enc.smtlib(rel, lemmas))
            write(out, 'kind2ts-pair', k, chc.lustre(enc, rel, lemmas))
        except Exception as e:  # noqa: BLE001
            write(out, 'chc-pair', k, err(e))
        try:
            w = chc.shortest_violation(pa, pb, rel, 'Out', 'Out', max_length=7, limit=20000)
            write(out, 'violation-pair', k, ('none' if w is None else ' '.join(w)) + '\n')
        except Exception as e:  # noqa: BLE001
            write(out, 'violation-pair', k, err(e))


if __name__ == '__main__':
    main()
