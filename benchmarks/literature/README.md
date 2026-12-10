# Literature benchmarks for B-RASP and C-RASP

36 formal languages from the transformer-expressivity and verification
literature, each with an executable ground truth (`languages.py`), generated
learning datasets, and — where we have one — reference programs in B-RASP
and/or C-RASP that are checked against the ground truth. The FLaRe languages
(`first`, `parity`, `majority`, `even-pairs`, ...) are in
[`../learning/`](../learning/README.md) and are not repeated here.

Eleven of the 36 languages (Tomita 1-7, `aa-star`, `anbn`, `anbncn`, `dyck-1`) are also in the
Classic set of `../learning/`, with other data and reference files. The paper counts them once,
in Classic: its "Expressivity" set is the other 25 languages, while all 29 C-RASP reference
programs here serve as verification inputs.

```sh
python3 benchmarks/literature/generate.py        # datasets -> data/ (~15 MB, ~1.5 min)
python3 benchmarks/literature/make_programs.py   # (re)write programs/{brasp,crasp}/
python3 benchmarks/literature/check.py           # every program must score 100%
```

## Datasets

`generate.py` writes `data/<language>/{train,test,exhaustive}.csv` in the
shared `+,word` / `-,word` format, deterministically from `--seed`
(`data/manifest.json` records SHA-256 checksums):

| Split | Contents |
| --- | --- |
| `train` | balanced, lengths 1–20 (2,000 words when the language has enough) |
| `test` | balanced, lengths 21–60 (1,000 words): length generalization, disjoint from `train` |
| `exhaustive` | every word of length 1..N (N ≤ 20, ≤ 40,000 words) |

Half the negatives are single-edit perturbations of positives, so length or
letter-set cues alone do not separate the classes. The empty word is never
included (C-RASP rejects it by definition). Languages with at most one or two
members per length (`tomita-1`, `tomita-2`, `aa-star`, `anbn`, ...) have
correspondingly small balanced splits.

Symbol conventions: Tomita grammars use a = 0, b = 1; bracket languages use
a = `(`, b = `)`, c = `[`, d = `]`; Dwyer patterns use propositions p, q, r
plus n for "none of them" (one proposition per position).

```sh
./rasp brasp learn --data benchmarks/literature/data/tomita-4/train.csv --alphabet a,b --out /tmp/t4.brasp
./rasp brasp score /tmp/t4.brasp benchmarks/literature/data/tomita-4/test.csv
./rasp brasp verify equivalent benchmarks/literature/programs/brasp/tomita-4.brasp /tmp/t4.brasp
```

## Reference programs

`programs/brasp/` (21) and `programs/crasp/` (29) are written by
`make_programs.py`; `dyck1-depth-2.brasp` is copied from
`brasp/examples/brasp/dyck/`. `check.py` scores each one on the union of all
three splits and requires 100% accuracy — strong sample evidence, not a
proof. They are also ready-made verification inputs, e.g.

```sh
./rasp brasp verify subset benchmarks/literature/programs/brasp/subseq-abc.brasp benchmarks/literature/programs/brasp/subseq-ab.brasp   # PROVED
./rasp crasp verify subset benchmarks/literature/programs/crasp/anbn.crasp benchmarks/literature/programs/crasp/dyck-1.crasp             # PROVED
./rasp crasp verify subset benchmarks/literature/programs/crasp/dyck1-depth-3.crasp benchmarks/literature/programs/crasp/dyck1-depth-2.crasp  # NOT PROVED
```

In the table, ✓ = reference program checked; — = none yet (an open
benchmark, **not** a claim of inexpressibility); n/a = B-RASP cannot express
it, since B-RASP recognizes exactly the star-free languages (Yang, Chiang &
Angluin, NeurIPS 2024). C-RASP files carry no comment line because the Scala
evaluator accepts only `//` comments and the Kind2 front end only `/* */`.

C-RASP notes learned while writing these: `#<(k) P` is 1 iff `P` holds at
position i − k (exactly k back), and `% m = r` holds at 0-based position
index ≡ r (mod m), so `Out = %2 = 1` is "even length".

## Catalog

| Language | Σ | Definition | Class | Sources | B-RASP ref | C-RASP ref |
| --- | --- | --- | --- | --- | --- | --- |
| `tomita-1` | ab | Tomita 1: 1\* | star-free | [1], [2] | ✓ | ✓ |
| `tomita-2` | ab | Tomita 2: (10)\* | star-free | [1], [2] | ✓ | ✓ |
| `tomita-3` | ab | Tomita 3: no maximal odd run of 1s immediately followed by a maximal odd run of 0s | regular, not star-free | [1], [2] | n/a | — |
| `tomita-4` | ab | Tomita 4: no 000 factor | star-free | [1], [2] | ✓ | ✓ |
| `tomita-5` | ab | Tomita 5: even number of 0s and even number of 1s | regular, not star-free | [1], [2] | n/a | — |
| `tomita-6` | ab | Tomita 6: #0 - #1 divisible by 3 | regular, not star-free | [1], [2] | n/a | — |
| `tomita-7` | ab | Tomita 7: 0\*1\*0\*1\* | star-free | [1], [2] | ✓ | ✓ |
| `aa-star` | a | (aa)\* | regular, not star-free | [2] | n/a | ✓ |
| `aaaa-star` | a | (aaaa)\* | regular, not star-free | [2] | n/a | ✓ |
| `abab-star` | ab | (abab)\* | regular, not star-free | [2] | n/a | ✓ |
| `dyck1-depth-1` | ab | D_1 = (a D_0 b)\*: Dyck-1 with nesting depth at most 1 (star-free, dot-depth 1) | star-free | [2] | ✓ | ✓ |
| `dyck1-depth-2` | ab | D_2 = (a D_1 b)\*: Dyck-1 with nesting depth at most 2 (star-free, dot-depth 2) | star-free | [2] | ✓ | ✓ |
| `dyck1-depth-3` | ab | D_3 = (a D_2 b)\*: Dyck-1 with nesting depth at most 3 (star-free, dot-depth 3) | star-free | [2] | — | ✓ |
| `dyck1-depth-4` | ab | D_4 = (a D_3 b)\*: Dyck-1 with nesting depth at most 4 (star-free, dot-depth 4) | star-free | [2] | — | ✓ |
| `dyck1-depth-12` | ab | D_12 = (a D_11 b)\*: Dyck-1 with nesting depth at most 12 (star-free, dot-depth 12) | star-free | [2] | — | ✓ |
| `abcde-plus` | abcde | aa\*bb\*cc\*dd\*ee\* | star-free | [2] | ✓ | ✓ |
| `abd-bc` | abcd | {a,b}\* d {b,c}\* | star-free | [2] | ✓ | ✓ |
| `ends-ac-star` | abc | {0,1,2}\* 0 2\*, with 0,1,2 = a,b,c | star-free | [2] | ✓ | — |
| `dyck-1` | ab | Dyck-1: balanced brackets, one pair | non-regular | [2], [3] | n/a | ✓ |
| `shuffle-2` | abcd | Shuffle-2: interleaving of two Dyck-1 languages (each pair balanced on its own) | non-regular | [2] | n/a | ✓ |
| `anbn` | ab | a^n b^n, n >= 1 | non-regular | [2] | n/a | ✓ |
| `anbncn` | abc | a^n b^n c^n, n >= 1 | non-regular | [2] | n/a | ✓ |
| `anbncndn` | abcd | a^n b^n c^n d^n, n >= 1 | non-regular | [2] | n/a | ✓ |
| `dyck-2` | abcd | Dyck-2: balanced brackets, two pairs (not known to be C-RASP expressible) | non-regular | [3] | n/a | — |
| `dwyer-absence` | npq | Absence, global: G !p | star-free | [4] | ✓ | ✓ |
| `dwyer-existence` | npq | Existence, global: F p | star-free | [4] | ✓ | ✓ |
| `dwyer-universality` | npq | Universality, global: G p | star-free | [4] | ✓ | ✓ |
| `dwyer-bounded-existence-2` | npq | Bounded existence, global: at most 2 occurrences of p | star-free | [4] | ✓ | ✓ |
| `dwyer-response` | npq | Response, global: G(p -> F q) | star-free | [4] | ✓ | — |
| `dwyer-precedence` | npq | Precedence, global: q precedes p (!p W q) | star-free | [4] | ✓ | ✓ |
| `dwyer-absence-between` | npqr | Absence, between q and r: G((q & !r & F r) -> (!p U r)) | star-free | [4] | ✓ | — |
| `subseq-ab` | abc | Contains ab as a subsequence (piecewise testable, SP complement / PT) | star-free | [5] | ✓ | ✓ |
| `subseq-abc` | abc | Contains abc as a subsequence (piecewise testable, SP complement / PT) | star-free | [5] | ✓ | ✓ |
| `subseq-abcd` | abcd | Contains abcd as a subsequence (piecewise testable, SP complement / PT) | star-free | [5] | ✓ | ✓ |
| `factor-aba` | ab | Contains aba as a factor (locally testable, SL complement / LT) | star-free | [5] | ✓ | ✓ |
| `factor-abba` | ab | Contains abba as a factor (locally testable, SL complement / LT) | star-free | [5] | ✓ | ✓ |

1. M. Tomita. Dynamic construction of finite-state automata from examples using hill-climbing. CogSci 1982.
2. S. Bhattamishra, K. Ahuja, N. Goyal. On the Ability and Limitations of Transformers to Recognize Formal Languages. EMNLP 2020.
3. G. Weiss, Y. Goldberg, E. Yahav. Thinking Like Transformers. ICML 2021.
4. M. B. Dwyer, G. S. Avrunin, J. C. Corbett. Patterns in Property Specifications for Finite-State Verification. ICSE 1999.
5. S. van der Poel et al. MLRegTest: A Benchmark for the Machine Learning of Regular Languages. JMLR 2024 (subregular classes SL / SP / LT / PT).
