#!/usr/bin/env python3
"""Scaling C-RASP verification, Kind2 engine ablation, and a testing baseline.

    python3 benchmarks/literature/scaling.py [--timeout 300] [--ks 2,4,8,...]

Parameterized families whose answers follow from the definitions:

  dyck-refute    Dyck-1 ⊆ D_k        NOT PROVED, shortest witness a^{k+1} b^{k+1} (length 2k+2)
  dyck-chain     D_k ⊆ D_{k+1}       PROVED
  dyck-into      D_k ⊆ Dyck-1        PROVED
  thr-refute     T_k ⊆ T_{k+1}       NOT PROVED, shortest witness a^k (length k)
  thr-chain      T_{k+1} ⊆ T_k       PROVED

with D_k = Dyck-1 of nesting depth ≤ k and T_k = {w : #a(w) ≥ k} over {a, b}.
Each check runs under several Kind2 engine configurations; within a
(family, engine) series, larger k are skipped after the first timeout.

For the NOT PROVED families we also measure two testing baselines on the same
question, with the same time limit: exhaustive testing in length-lexicographic
order and uniform random testing (lengths uniform in 1..max(100, 2 x shortest
witness), which uses knowledge testing would not have). Both use Python membership
functions, which are far faster than running the programs' evaluators, so the
times are lower bounds on the cost of testing.

Writes results/scaling/{programs/*.crasp, kind2.jsonl, testing.jsonl, summary.md}.
"""
from __future__ import annotations

import argparse
import itertools
import json
import random
import statistics
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "crasp/rasp-translation"))
from rasptranslation.api import Comparison, compare_to_lustre  # noqa: E402

KIND2 = ROOT / "kind2/bin/kind2"
ENGINES = {  # name -> Kind2 --enable modules (None = Kind2 default portfolio)
    "default": None,
    "bmc+kind": ["BMC", "IND", "IND2"],
    "ic3": ["IC3"],
    "bmc": ["BMC"],
}


def dyck(k: int | None) -> str:
    depth = "" if k is None else f" | ({k} < Bal)"
    return ("ALPHABET: a b\n\nCa = #a\nCb = #b\nBal = Ca - Cb\n"
            f"Viol = (Ca < Cb){depth}\nOut = (Ca = Cb) & (#Viol = 0)\n")


def threshold(k: int) -> str:
    return f"ALPHABET: a b\n\nCa = #a\nOut = ({k - 1} < Ca)\n"


def in_dyck(w: str, k: int | None) -> bool:
    d = 0
    for c in w:
        d += 1 if c == "a" else -1
        if d < 0 or (k is not None and d > k):
            return False
    return d == 0


def in_thr(w: str, k: int) -> bool:
    return w.count("a") >= k


# family -> (left(k), right(k), expected, left membership, right membership, shortest witness length)
FAMILIES = {
    "dyck-refute": (lambda k: ("dyck-1", dyck(None)), lambda k: (f"dyck-{k}", dyck(k)), "NOT PROVED",
                    lambda k: (lambda w: in_dyck(w, None)), lambda k: (lambda w: in_dyck(w, k)), lambda k: 2 * k + 2),
    "dyck-chain": (lambda k: (f"dyck-{k}", dyck(k)), lambda k: (f"dyck-{k + 1}", dyck(k + 1)), "PROVED",
                   None, None, None),
    "dyck-into": (lambda k: (f"dyck-{k}", dyck(k)), lambda k: ("dyck-1", dyck(None)), "PROVED", None, None, None),
    "thr-refute": (lambda k: (f"thr-{k}", threshold(k)), lambda k: (f"thr-{k + 1}", threshold(k + 1)), "NOT PROVED",
                   lambda k: (lambda w: in_thr(w, k)), lambda k: (lambda w: in_thr(w, k + 1)), lambda k: k),
    "thr-chain": (lambda k: (f"thr-{k + 1}", threshold(k + 1)), lambda k: (f"thr-{k}", threshold(k)), "PROVED",
                  None, None, None),
}


def classify(code: int, text: str):
    """Same rules as `rasp crasp verify`, plus counterexample and deciding engine."""
    if code != 0:
        return "UNKNOWN", None, None, None
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return "UNKNOWN", None, None, None
    props = [p for p in root.findall(".//Property") if p.get("isCandidate") != "true"]
    answers = [(p.findtext("Answer") or "").strip().lower() for p in props]
    sources = sorted({p.find("Answer").get("source") for p in props if p.find("Answer") is not None})
    if "falsifiable" in answers:
        p = props[answers.index("falsifiable")]
        word = None
        for stream in p.iter("Stream"):
            if stream.get("name") == "__I__":
                values = [int(v.text) for v in stream.findall("Value")]
                word = "".join("ab"[v - 2] for v in itertools.takewhile(lambda v: v >= 2, values))
        return "NOT PROVED", word, sources, p.findtext("K")
    if answers and all(a == "valid" for a in answers):
        return "PROVED", None, sources, None
    return "UNKNOWN", None, sources, None


def run_kind2(lustre: str, engine: list[str] | None, timeout: float):
    with tempfile.NamedTemporaryFile("w", suffix=".lus", delete=False) as fh:
        fh.write(lustre)
        path = fh.name
    command = [str(KIND2), "-xml", "--exit_code_mode", "only_errors", "--timeout", str(timeout)]
    for module in engine or []:
        command += ["--enable", module]
    start = time.perf_counter()
    try:
        p = subprocess.run(command + [path], capture_output=True, text=True, timeout=timeout + 10)
        code, out = p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        code, out = -999, ""
    seconds = time.perf_counter() - start
    Path(path).unlink()
    verdict, word, sources, k = classify(code, out)
    if verdict == "UNKNOWN" and seconds >= timeout:
        verdict = "TIMEOUT"
    return dict(verdict=verdict, seconds=round(seconds, 3), witness=word, engines_answering=sources, k=k)


def exhaustive_test(left, right, budget: float):
    """Length-lexicographic search for a word in L(left) \\ L(right)."""
    start = time.perf_counter()
    count = 0
    for n in itertools.count(1):
        for letters in itertools.product("ab", repeat=n):
            w = "".join(letters)
            count += 1
            if left(w) and not right(w):
                return dict(found=True, witness_length=n, words=count, seconds=round(time.perf_counter() - start, 3))
            if count % 65536 == 0 and time.perf_counter() - start > budget:
                return dict(found=False, max_length=n, words=count, seconds=round(time.perf_counter() - start, 3))


def random_test(left, right, budget: float, seed: int, max_len: int = 100):
    rng = random.Random(seed)
    start = time.perf_counter()
    count = 0
    while True:
        w = "".join(rng.choice("ab") for _ in range(rng.randint(1, max_len)))
        count += 1
        if left(w) and not right(w):
            return dict(found=True, witness_length=len(w), words=count, seconds=round(time.perf_counter() - start, 3))
        if count % 4096 == 0 and time.perf_counter() - start > budget:
            return dict(found=False, words=count, seconds=round(time.perf_counter() - start, 3))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("--ks", default="2,4,8,12,16,24,32,48,64,96,128")
    ap.add_argument("--families", default=",".join(FAMILIES))
    ap.add_argument("--engines", default=",".join(ENGINES))
    ap.add_argument("--repetitions", type=int, default=1)
    ap.add_argument("--no-testing", action="store_true")
    ap.add_argument("--out", type=Path, default=HERE / "results/scaling")
    args = ap.parse_args()
    ks = [int(k) for k in args.ks.split(",")]
    out = args.out
    (out / "programs").mkdir(parents=True, exist_ok=True)
    kind2_log = (out / "kind2.jsonl").open("a")
    testing_log = (out / "testing.jsonl").open("a")

    for family in args.families.split(","):
        left_of, right_of, expected, lmem, rmem, wlen = FAMILIES[family]
        for engine in args.engines.split(","):
            if engine == "bmc" and expected == "PROVED":
                continue  # BMC alone cannot prove these
            for k in ks:
                (ln, lsrc), (rn, rsrc) = left_of(k), right_of(k)
                lp, rp = out / "programs" / f"{ln}.crasp", out / "programs" / f"{rn}.crasp"
                lp.write_text(lsrc)
                rp.write_text(rsrc)
                lustre = compare_to_lustre(lp, "Out", rp, "Out", Comparison.SUBSET)
                runs = [run_kind2(lustre, ENGINES[engine], args.timeout) for _ in range(args.repetitions)]
                rec = dict(family=family, k=k, engine=engine, expected=expected, left=ln, right=rn,
                           verdict=runs[0]["verdict"], seconds=statistics.median(r["seconds"] for r in runs),
                           seconds_all=[r["seconds"] for r in runs], witness=runs[0]["witness"],
                           witness_length=None if runs[0]["witness"] is None else len(runs[0]["witness"]),
                           shortest=wlen(k) if wlen else None, engines_answering=runs[0]["engines_answering"],
                           kind2_k=runs[0]["k"], timeout=args.timeout)
                if rec["witness"] is not None:  # replay the witness against the membership functions
                    rec["witness_valid"] = lmem(k)(rec["witness"]) and not rmem(k)(rec["witness"])
                rec["correct"] = rec["verdict"] == expected
                print(json.dumps({x: rec[x] for x in ("family", "k", "engine", "verdict", "seconds",
                                                      "witness_length", "correct")}), flush=True)
                kind2_log.write(json.dumps(rec) + "\n")
                kind2_log.flush()
                if rec["verdict"] in ("TIMEOUT", "UNKNOWN"):
                    break
        if lmem and not args.no_testing:
            for k in ks:
                l, r = lmem(k), rmem(k)
                ex = exhaustive_test(l, r, args.timeout)
                # generous to testing: lengths up to max(100, twice the shortest witness)
                rnd = random_test(l, r, args.timeout, seed=k, max_len=max(100, 2 * wlen(k)))
                rec = dict(family=family, k=k, shortest=wlen(k), exhaustive=ex, random=rnd, budget=args.timeout)
                print(json.dumps(rec), flush=True)
                testing_log.write(json.dumps(rec) + "\n")
                testing_log.flush()
                if not ex["found"] and not rnd["found"]:
                    break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
