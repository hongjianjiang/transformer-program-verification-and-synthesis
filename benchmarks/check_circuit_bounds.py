#!/usr/bin/env python3
"""Check the size bounds of Proposition 1 (direct circuit) on the recorded circuits.

For every Figure 2 instance that has a recorded direct circuit, this script parses
the 2LTL formula file or B-RASP program with its own small parser (no solver, no
JVM), computes the strict-past operators T, the supports A_t, the operator sizes
|t| and |phi_P| (the sum of the sizes of the translated operators), and compares

  latches <= 1 + sum_t 2^|A_t|
  gates   <= 4|Sigma| + |phi_P| + sum_t (2^|A_t| (2|t| + |A_t| + 2) + |Sigma|) + b|Sigma| + 4

with the latch and AND-gate counts of the AIGER files recorded in rep1.jsonl
(b = number of bit tests, each a disjunction of letter tests).  The second line is
the term-by-term count behind O(|Sigma| + 2^m |phi_P|); the |Sigma| per operator is
the letter selection of the pruned circuit that the tool builds.  It also checks
that |T|, max_t |A_t| and sum_t 2^|A_t| agree with what the generator logged.

Usage: python3 benchmarks/check_circuit_bounds.py [RUN_DIR]   (exit code 1 on a violation)
"""
import json, os, re, sys
TOK = re.compile(r"\s*(?:(sym\([^)]*\)@[ij]|bit\(\d+\)@[ij]|bos@[ij]|eos@[ij])|(true|false)(?![A-Za-z_0-9@])|([A-Za-z_][A-Za-z_0-9]*@[ij])|([HPYO])\(|(S)(?![A-Za-z_0-9@(])|([()!&|]))")

class Frame:
    __slots__ = ("kind", "size", "keys", "temp", "pending", "left")
    def __init__(self, kind):
        self.kind = kind; self.size = 0; self.keys = None; self.temp = False
        self.pending = None; self.left = None

def merge(a, b):
    if a is None: return b
    if b is None: return a
    if len(a) < len(b): a, b = b, a
    a |= b
    return a

def parse_def(text, ops, name):
    """Returns the node count of one definition; appends (name, keys, |t|) per temporal operator."""
    stack = [Frame("def")]
    def flush(f):
        if f.pending is not None:
            s, k, t = f.pending
            f.size += s; f.keys = merge(f.keys, k); f.temp = f.temp or t
            f.pending = None
    def base(f, summ):
        if f.left is not None:
            ls, lk, lt = f.left; rs, rk, rt = summ
            assert not lt and not rt, "nested temporal operator in " + name
            keys = merge(set(lk) if lk else None, rk) or set()
            tsize = ls + rs + 1
            ops.append((name, len(keys), tsize))
            f.size += tsize; f.temp = True; f.left = None
        else:
            flush(f)
            f.pending = summ
    pos = 0; n = len(text)
    while True:
        m = TOK.match(text, pos)
        if not m:
            assert text[pos:].strip() == "", "cannot tokenize %r in %s" % (text[pos:pos+40], name)
            break
        pos = m.end()
        atom, const, ref, top, since, punct = m.groups()
        f = stack[-1]
        if atom or ref:
            tok = atom or ref
            base(f, (1, {tok} if tok.endswith("@i") else None, False))
        elif const:
            base(f, (1, None, False))
        elif top:
            stack.append(Frame("T"))
        elif since:
            assert f.pending is not None, "S without left operand in " + name
            f.left = f.pending; f.pending = None
        elif punct == "(":
            stack.append(Frame("("))
        elif punct == ")":
            flush(f); stack.pop()
            if f.kind == "T":
                assert not f.temp, "nested temporal operator in " + name
                ops.append((name, len(f.keys or ()), f.size + 1))
                summ = (f.size + 1, None, True)
            else:
                summ = (f.size, f.keys, f.temp)
            base(stack[-1], summ)
        else:  # ! & |
            flush(f); f.size += 1
    assert len(stack) == 1 and stack[0].left is None
    flush(stack[0])
    return stack[0].size

def analyse_ltl(path):
    ops = []; size = 0; alphabet = None; bits = set()
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("logic") or line.startswith("evaluate"): continue
            if line.startswith("alphabet"):
                alphabet = line.split()[1:]; continue
            name, _, expr = line.partition(":=")
            assert _ == ":=", line[:60]
            size += parse_def(expr, ops, name.strip())
            if "bit(" in expr: bits.update(re.findall(r"bit\(\d+\)", expr))
    return alphabet, ops, size, len(bits)

def split_args(s):
    depth = 0
    for i, c in enumerate(s):
        if c == "(": depth += 1
        elif c == ")": depth -= 1
        elif c == "," and depth == 0: return s[:i], s[i+1:]
    raise ValueError(s)

WORD = re.compile(r"[A-Za-z_][A-Za-z_0-9]*(@[ij])?|[!&|]")
def analyse_brasp(path):
    ops = []; size = 0; alphabet = None
    for line in open(path):
        line = line.split("#")[0].strip()
        if not line or line.startswith("output"): continue
        if line.startswith("alphabet"):
            alphabet = line.split()[1:]; continue
        name, _, expr = line.partition("=")
        expr = expr.strip(); name = name.strip()
        m = re.match(r"(rightmost|leftmost)\((.*)\)$", expr)
        if m:
            assert m.group(1) == "rightmost", "leftmost needs the rewriting: " + path
            s, v = split_args(m.group(2))
            st = [w.group(0) for w in WORD.finditer(s)]; vt = [w.group(0) for w in WORD.finditer(v)]
            keys = {w for w in st + vt if w.endswith("@i")}
            tsize = 2 * len(st) + len(vt) + 3      # not s  S  (s and v)
            ops.append((name, len(keys), tsize)); size += tsize
        elif expr.startswith("symbol"):
            size += 1
        else:
            size += len([w for w in WORD.finditer(expr)])
    return alphabet, ops, size, 0

SYM = re.compile(r"sym\(([^)]*)\)")
def alphabet_size(path, declared, input_bits):
    if path.endswith(".brasp"):
        return len(declared)
    mentioned = set()
    with open(path) as fh:
        for line in fh:
            if "sym(" in line: mentioned.update(SYM.findall(line))
    letters = set(declared or ()) | mentioned
    return len(letters) if letters else 2 ** input_bits

def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    run = sys.argv[1] if len(sys.argv) > 1 else os.path.join(root, "brasp", "results", "figure2_rerun_20261117")
    where = {}
    for line in open(os.path.join(run, "instances.tsv")):
        inst, fname, rel = line.rstrip("\n").split("\t")[:3]
        where[fname] = (inst, os.path.join(root, "brasp", rel))
    rows = []; missing = []
    for line in open(os.path.join(run, "direct-abc", "rep1.jsonl")):
        rec = json.loads(line)
        if "aig" not in rec or "metrics" not in rec: continue
        inst, path = where[rec["input"]]
        if not os.path.exists(path):
            missing.append(path); continue
        g = rec["metrics"]; aig = rec["aig"]
        declared, ops, phi, nbits = (analyse_brasp if path.endswith(".brasp") else analyse_ltl)(path)
        sigma = alphabet_size(path, declared, aig["inputs"])
        m = max([k for _, k, _ in ops], default=0)
        cells = sum(2 ** k for _, k, _ in ops)
        fine = 4 * sigma + phi + sum(2 ** k * (2 * t + k + 2) + sigma for _, k, t in ops) + nbits * sigma + 4
        rows.append(dict(inst=inst, sigma=sigma, T=len(ops), m=m, phi=phi, cells=cells,
                         pruned=int(g["realizable_cells"]), L=aig["latches"], A=aig["ands"], fine=fine,
                         same=(len(ops) == int(g["rows"]) and m == int(g["max_support"]) and cells == int(g["support_cells"]))))
    if missing:
        print("missing inputs (run artifact/route_inputs.sh unpack):", len(missing)); sys.exit(1)
    bad_same = [r["inst"] for r in rows if not r["same"]]
    bad_l = [r["inst"] for r in rows if r["L"] > 1 + r["cells"]]
    bad_lp = [r["inst"] for r in rows if r["L"] > 1 + r["pruned"]]
    bad_a = [r["inst"] for r in rows if r["A"] > r["fine"]]
    unpruned = [r for r in rows if r["cells"] == r["pruned"]]
    n = len(rows)
    print("direct circuits checked: %d (%d of them unpruned, i.e. every valuation has a latch)" % (n, len(unpruned)))
    print("|T|, max |A_t|, sum 2^|A_t| equal to the generator's log: %d of %d %s" % (n - len(bad_same), n, bad_same[:5] or ""))
    print("latches <= 1 + sum_t 2^|A_t|:                              %d of %d %s" % (n - len(bad_l), n, bad_l[:5] or ""))
    print("latches <= 1 + pruned valuations:                          %d of %d %s" % (n - len(bad_lp), n, bad_lp[:5] or ""))
    print("gates <= term-by-term bound:                               %d of %d %s" % (n - len(bad_a), n, bad_a[:5] or ""))
    worst = max(rows, key=lambda r: r["A"] / r["fine"])
    print("largest gates / bound: %.3f (%s)" % (worst["A"] / worst["fine"], worst["inst"]))
    big = max(unpruned, key=lambda r: r["cells"])
    print("largest unpruned circuit: %s, m = %d, %d latches, %d gates = %.1f per latch, |Sigma| + 2^m |phi_P| = %d"
          % (big["inst"], big["m"], big["L"], big["A"], big["A"] / big["L"], big["sigma"] + 2 ** big["m"] * big["phi"]))
    sys.exit(1 if bad_same or bad_l or bad_lp or bad_a else 0)

if __name__ == "__main__":
    main()
