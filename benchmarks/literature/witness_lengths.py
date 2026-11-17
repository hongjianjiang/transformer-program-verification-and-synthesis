#!/usr/bin/env python3
"""Shortest counterexample of every refuted learned program, and what testing costs.

    python3 benchmarks/literature/witness_lengths.py

For each learned program in results/learning.jsonl that verification refuted
(NOT PROVED), evaluate it with its own evaluator on the exhaustive split
data/<language>/exhaustive.csv (every nonempty word up to length N, ground
truth from languages.py) and report the shortest misclassified word. Words are
evaluated in length-lexicographic order, so the number of words evaluated up to
and including the first error is what exhaustive testing needs to find it.
If no word in the split is misclassified, the shortest counterexample is
longer than N: those refutations are out of reach for exhaustive testing at
this size.

Writes results/witness_lengths.jsonl and a summary on stdout.
"""
from __future__ import annotations

import collections
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from cli.rasp import java  # noqa: E402


def evaluate(learner: str, program: Path, words: list[str]) -> tuple[list[bool], float]:
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
        fh.write("".join(w + "\n" for w in words))
        path = fh.name
    command = java("brasp", "brasp.synthesis.EvaluateWords", [program, path]) if learner == "brasp" else \
        java("crasp", "cli.EvaluateWords", [program, "Out", path])
    start = time.perf_counter()
    p = subprocess.run(command, cwd=ROOT / learner, capture_output=True, text=True)
    seconds = time.perf_counter() - start
    Path(path).unlink()
    answers = p.stdout.split()
    if p.returncode or len(answers) != len(words):
        raise RuntimeError(f"evaluator failed on {program}: {p.stderr[-300:]}")
    return [a == "true" for a in answers], seconds


def main() -> int:
    runs = [json.loads(l) for l in (HERE / "results/learning.jsonl").read_text().splitlines() if l.strip()]
    refuted = [r for r in runs if r.get("verify") == "NOT PROVED"]
    out = (HERE / "results/witness_lengths.jsonl").open("w")
    records = []
    for r in refuted:
        rows = [line.rstrip("\n").split(",", 1) for line in
                (HERE / "data" / r["language"] / "exhaustive.csv").read_text().splitlines() if line.strip()]
        rows.sort(key=lambda x: (len(x[1]), x[1]))
        words = [w for _, w in rows]
        labels = [s == "+" for s, _ in rows]
        predicted, seconds = evaluate(r["learner"], ROOT / r["program"], words)
        first = next((i for i, (p, y) in enumerate(zip(predicted, labels)) if p != y), None)
        rec = dict(language=r["language"], learner=r["learner"], seed=r["seed"], program=r["program"],
                   fits=r["learn_status"] == "fits", test_accuracy=r["test"]["accuracy"],
                   split_words=len(words), split_max_length=max(map(len, words)),
                   errors_in_split=sum(p != y for p, y in zip(predicted, labels)),
                   shortest_witness=None if first is None else words[first],
                   shortest_length=None if first is None else len(words[first]),
                   words_to_first_error=None if first is None else first + 1,
                   evaluator_seconds_whole_split=round(seconds, 3))
        records.append(rec)
        out.write(json.dumps(rec) + "\n")
        print(json.dumps({k: rec[k] for k in ("language", "learner", "seed", "fits", "test_accuracy",
                                              "shortest_length", "words_to_first_error")}), flush=True)
    # --- summary ----------------------------------------------------------------
    def hist(rs):
        c = collections.Counter(">N" if x["shortest_length"] is None else x["shortest_length"] for x in rs)
        return dict(sorted(c.items(), key=lambda kv: (isinstance(kv[0], str), kv[0])))
    fit = [x for x in records if x["fits"]]
    perfect = [x for x in fit if x["test_accuracy"] == 1.0]
    print(f"\nrefuted programs: {len(records)}; shortest-witness length histogram: {hist(records)}")
    print(f"fit their sample: {len(fit)}; histogram: {hist(fit)}")
    print(f"fit and 100% on test: {len(perfect)}; histogram: {hist(perfect)}")
    beyond = [x for x in records if x["shortest_length"] is None]
    print(f"no error in the exhaustive split (witness longer than N): {len(beyond)} "
          f"{[(x['language'], x['learner'], x['seed'], x['split_max_length']) for x in beyond]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
