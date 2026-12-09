# Learning benchmarks

Two suites share one format and one runner: **FLaRe** (18 languages, below)
and **classic** (19 Tomita and other standard languages, with reference
programs for learn-then-verify). The RPNI passive DFA learner is the
synthesis baseline. See [Classic suite](#classic-suite), [Baseline:
RPNI](#baseline-rpni) and [Reproducing the paper tables](#reproducing-the-paper-tables).

## FLaRe

[FLaRe](https://github.com/rycolab/flare) (Butoi et al., ICLR 2025; MIT
license) is a formal-language *recognition* benchmark: 18 languages, each with
a 10,000-word training set (length ≤ 40) and fixed held-out splits:
`validation-short` (≤ 40), `validation-long` (≤ 80) and `test` (≤ 500, a
length-generalization split).

```sh
python3 benchmarks/learning/fetch_flare.py      # clone pinned commit, convert (~28 MB)
python3 benchmarks/learning/run_flare.py --languages first majority parity
```

`fetch_flare.py` writes `flare/<language>/{train,validation-short,...}.csv`
in the shared `+,word` / `-,word` format. Tokens are renamed to single letters
`a, b, c, ...` so both learners see the same alphabet (C-RASP requires
single-character symbols); `flare/<language>/symbols.json` maps them back. The
committed `flare/manifest.json` pins the source commit and records SHA-256
checksums of every generated file.

`run_flare.py` learns from the first `--train-size` training words and scores
each saved program on the held-out splits with `rasp <learner> score`,
appending one JSON record per run to `results/flare.jsonl`.

C-RASP rejects the empty word by definition. Four languages (`dyck-2-3`,
`even-pairs`, `repeat-01`, `unmarked-reversal`) contain it as a positive
example, so the runner drops empty words from C-RASP training and scoring
and records how many it dropped.

Expected outcomes from theory (B-RASP recognizes exactly the star-free
languages):

| Language | Class | Star-free | B-RASP expected |
| --- | --- | --- | --- |
| `first`, `repeat-01`, `even-pairs` | regular | yes | learnable |
| `parity`, `cycle-navigation`, `modular-arithmetic-simple` | regular | no | not expressible |
| all others | non-regular | no | not expressible |

A perfect held-out score is evidence, not proof; use `rasp ... verify
equivalent` against a reference program to establish equivalence.

`reference/` holds hand-written B-RASP programs for `even-pairs` and
`repeat-01`. Both score 100% on every FLaRe split and fit the learner's
default search space (6 slots, depth 2), so a learner failure on these
languages is a search failure, not an expressivity limit.

### B-RASP search configuration

The runner defaults (300 training words, 20,000 iterations × 5 restarts,
`--balanced`) come from a budget study on `repeat-01` and `even-pairs`
(`results/brasp_budget/`, `results/brasp_balanced/`, 3 seeds each):

| Configuration | even-pairs fits | repeat-01 fits |
| --- | --- | --- |
| 5,000 × 2, raw error count (pilot, 1,000 words) | 0/1 | 0/1 |
| 20,000 × 5, raw error count (also with 8 slots or depth 3) | 6/9 | 0/9 |
| 5,000 × 2, balanced | 0/3 | 0/3 |
| 20,000 × 5, balanced | 3/3 | 2/3 |

With raw error counts, `repeat-01` is stuck at exactly the 20 non-empty
positives: its 300 training words contain only 21 distinct positives against
147 distinct negatives, so "accept only the empty word" is a deep local
minimum. Weighting errors by class size removes it.

Fitting the samples is not the same as being correct. Of the five balanced
runs that fit (`bal-big`), four score 100% on the length-500 test split and
are proved equivalent to the reference program. The fifth, `even-pairs` seed
2, scores 99.98% (one error in 5,010 words), and `rasp brasp verify
equivalent` refutes it in under a second with the counterexample `aa`: the
learned program rejects it, and `aa` never occurs in its 300 training words.

## Classic suite

`make_classic.py` generates 19 languages in the same format and split names
as FLaRe (deterministic; `--check` regenerates and compares the SHA-256
checksums in the committed `classic/manifest.json`):

```sh
python3 benchmarks/learning/make_classic.py           # writes classic/<language>/*.csv (3.6 MB, ~7 s)
python3 benchmarks/learning/check_references.py       # every reference scores 100% on every split
python3 benchmarks/learning/run_flare.py --data benchmarks/learning/classic \
    --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify
```

| Language | Class | Star-free | B-RASP ref | C-RASP ref |
| --- | --- | --- | --- | --- |
| `tomita-1` b\*, `tomita-2` (ba)\*, `tomita-4` no aaa, `tomita-7` a\*b\*a\*b\* | R | yes | yes | yes |
| `tomita-3`, `tomita-5`, `tomita-6` | R | no | — | — |
| `contains-ab`, `a-before-b`, `a-star-b-star` | R | yes | yes | yes |
| `contains-aba`, `contains-abc`, `starts-ab`, `ends-ab` | R | yes | yes | — |
| `aa-star` (aa)\* | R | no | — | yes |
| `dyck-1`, `count-eq` (#a = #b), `anbn` | DCF | no | — | yes |
| `anbncn` | CS | no | — | yes |

Tomita grammars use FLaRe's renaming (0 → a, 1 → b). Splits: `train` 2,000
words of length ≤ 40, `validation-short` 500 (≤ 40), `validation-long` 500
(≤ 80), `test` 1,000 (≤ 200). Each word's label is a fair coin, its length is
uniform over the lengths where that label occurs, and positives are uniform
among positive words of that length (exact counting over the generator's
automaton). Half the negatives are uniform; the other half are near misses,
one edit away from a positive, because uniform negatives make languages such
as (ab)\* trivial. Every generator automaton was checked against a
brute-force definition on all words up to length 10 (length 7 for {a, b, c}).

Reference programs and their provenance are in
[`reference/classic/`](reference/classic/README.md), which also lists four
problems found in the existing example programs (a wrong empty-word answer in
`tomita_2.brasp`, a wrong `anbncn.crasp`, placeholder Tomita 3/5/6 C-RASP
oracles, and D2–D12 datasets with a single positive word).

## Baseline: RPNI

`baselines/rpni.py` is red-blue RPNI (Oncina & García 1992), the standard
passive DFA learner: deterministic, polynomial time, consistent with every
training word, and identifies any regular language in the limit. `run_flare.py
--learners rpni` trains it on the same first `--train-size` words as the
other learners and scores it with the same per-length summary. With
`--verify`, its DFA is checked against the generator's automaton by a
breadth-first product search (exact for the regular languages; for the
counting languages it returns the shortest word where they disagree).

Expect RPNI to be strong on small regular languages. The B-RASP/C-RASP case
rests on what a DFA learner cannot do: the counting languages (dyck-1,
count-eq, anbn, anbncn, majority), programs that are transformer-shaped and
verifiable, and length generalization on FLaRe's long test split.

## Learn-then-verify

`run_flare.py --verify` checks each learned program against its language's
reference with `rasp <learner> verify equivalent` (B-RASP: ABC; C-RASP:
Kind2, so set `KIND2_BIN` and have `z3` on `PATH`), and stores `PROVED`,
`NOT PROVED` or `UNKNOWN` in the record (`--verify-timeout`, default 600 s).
FLaRe references are looked up as `reference/<language>.<learner>`. Until
the empty-word fix to the B-RASP circuit route is merged, the runner also
compares the two programs on the empty word and overrides a PROVED verdict
when they differ.

`summarize.py` turns result files into a table with runs, sample fits,
held-out accuracy (mean ± population s.d. over seeds), verified count, time
and program size:

```sh
python3 benchmarks/learning/summarize.py --data benchmarks/learning/classic results/<run>/classic.jsonl
```

## C-RASP: seeded and unseeded

The C-RASP passive-learning benchmark `RunPL` starts 14 of its 30 targets
from a hand-written seed program. `RunPL` now
takes `--warmStart false` and writes `seeded` and `fits_train` columns (its
`ok` column only says a program was returned). `run_crasp_seeding.py` runs
the seeded targets both ways, one JVM per target with a hard time limit
(RunPL's own timeout cannot stop its search thread), and writes
`seeded_vs_unseeded.md`:

```sh
python3 benchmarks/learning/run_crasp_seeding.py --timeout 300 --out benchmarks/learning/results/crasp_seeding
```

The paper's numbers are in `results/crasp_seeding-20261206/`.

## Reproducing the paper tables

Full configuration (both suites, 5 seeds, the default 20,000 × 5 B-RASP
budget). This is many CPU-hours; run it on a machine that can stay on.

```sh
export KIND2_BIN=/path/to/kind2         # and z3 on PATH; ABC is found at abc/abc
for suite in flare classic; do
  python3 benchmarks/learning/run_flare.py --data benchmarks/learning/$suite \
      --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify \
      --results benchmarks/learning/results/full/$suite.jsonl \
      --programs benchmarks/learning/results/full/programs
  python3 benchmarks/learning/summarize.py --data benchmarks/learning/$suite \
      benchmarks/learning/results/full/$suite.jsonl > benchmarks/learning/results/full/$suite.md
done
python3 benchmarks/learning/run_crasp_seeding.py --timeout 300
```

`results/reduced-20261127/` holds a first pass at a reduced budget (one seed,
5,000 × 2) to check the pipeline end to end; it is not the paper
configuration.
