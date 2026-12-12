# RASP learning and verification

Use `./rasp` to learn, evaluate, translate, and verify **B-RASP** and **C-RASP**
from this workspace. The two implementations retain their own Scala versions
and internal APIs. The shared command line is a Scala 3 project in `cli/`: it
holds the C-RASP translations (Lustre, Horn clauses, transformer weights), the
solver drivers and the command routing, and runs the brasp/crasp learners and
evaluators in JVMs of their own. `./rasp` builds `cli/target/scala-3.7.3/raspv.jar`
with sbt on first use and whenever a source under `cli/` changes.

Requirements: Java 21 and sbt. The tool needs no Python; the benchmark,
plotting and paper-check scripts under `benchmarks/` still use Python 3.11+
(with `lark>=1.3.1` and `numpy` for the scripts that import the Python C-RASP
package `crasp/rasp-translation`). The earlier Python command line stays
runnable as `python3 cli/rasp.py` with the same options.
Verification requires ABC for B-RASP, and Kind2 (with its SMT solver) or the
Horn-clause solvers Eldarica and Z3 for C-RASP.
No solver is required for learning or concrete evaluation.

```sh
./rasp --help
./rasp build all                 # optional: commands build automatically
./rasp brasp learn --help
./rasp crasp verify --help
```

Builds are cached under each project's `target/`. Changes to source or build
files trigger recompilation on the next Scala command. Build logs go to stderr;
program output and backend exit codes are not hidden by sbt. All user-supplied
input and output paths are relative to the caller's working directory. The
launcher itself can be invoked by absolute path from another directory.

## Learn from examples

Both languages accept the same dataset format: one `+,word` or `-,word` per
line, where `+,` and `-,` represent the empty word. Blank lines are ignored;
contradictory labels and unknown alphabet symbols are rejected.

```sh
./rasp brasp learn --data brasp/examples/synthesis/contains_a.csv \
  --alphabet a,b --out /tmp/contains_a.brasp --seed 42 --slots 3

./rasp crasp learn --data brasp/examples/synthesis/contains_a.csv \
  --alphabet a,b --out /tmp/contains_a.crasp --seed 42 --bools 4 --counts 3
```

Common options: `--seed`, `--iters` (per restart), `--restarts`, `--data`,
`--alphabet`, and `--out`. B-RASP also has `--slots`, `--depth`, `--tokens`
(for whitespace-separated symbols) and `--no-balanced` (count raw errors;
by default the search weights errors by class size, which avoids the
"reject everything" trap when distinct positives are rare). C-RASP uses `--bools` (auxiliary Boolean
rules excluding `Out`) and `--counts`; its dataset adapter supports
single-character alphabets and excludes the internal `rp(...)` primitive, which
is not supported by the text/Lustre front ends. Both save their best candidate on budget exhaustion.
A perfect sample fit is **not** a proof of equivalence.

## Evaluate and translate

```sh
./rasp brasp eval /tmp/contains_a.brasp ab
./rasp crasp eval /tmp/contains_a.crasp ab
./rasp brasp eval /tmp/contains_a.brasp ""
./rasp brasp translate /tmp/contains_a.brasp > /tmp/contains_a.ltl
./rasp crasp translate /tmp/contains_a.crasp > /tmp/contains_a.lus
```

To measure accuracy on a whole dataset (same `+,word` format; one JVM start),
use `score`, which reports overall and per-length accuracy (`--json` for
machine-readable output):

```sh
./rasp brasp score /tmp/contains_a.brasp brasp/examples/synthesis/contains_a.csv
```

Learning benchmarks (FLaRe) live in [`benchmarks/learning/`](benchmarks/learning/README.md).
Further languages from the literature (Tomita, Bhattamishra et al. 2020, Dyck
variants, Dwyer specification patterns, subregular classes), with datasets and
checked B-RASP/C-RASP reference programs, live in
[`benchmarks/literature/`](benchmarks/literature/README.md).

C-RASP `eval`, `score` and `translate` accept `--output-rule NAME` (default `Out`).
Evaluation uses each learner's existing semantics: B-RASP inserts BOS and can
accept the empty word; C-RASP uses `classifyWith` at the last ordinary position,
adds no EOS, and rejects the empty word. Its formal Lustre translation retains
the existing end-of-stream property semantics. B-RASP translation also keeps
its existing automatic `.ltl` copy under `brasp/ltl/`.

## Verify

B-RASP compiles the bad language to a direct summary circuit and runs ABC PDR.
For `empty`, the bad language is the input; for `subset`, it is left minus
right; for `equivalent`, it is their symmetric difference.
The empty word is decided first with the B-RASP evaluator, on every route,
because the summary circuit only samples nonempty words. A bad language that
contains the empty word is reported NOT PROVED with witness the empty word
before any backend runs. Pass `--nonempty` to compare nonempty words only.

`--route` picks how the bad language's emptiness is decided (all three
relations work with every route):

| `--route` | Pipeline | Needs |
| --- | --- | --- |
| `circuit` (default) | B-RASP → 2LTL → direct summary circuit → ABC | ABC |
| `direct-support`, `direct-realizable` | 2LTL → direct circuit variants → ABC | ABC |
| `one-variable`, `one-variable-shared`, `one-variable-realizable` | 2LTL → one-variable LTL → circuit → ABC | ABC |
| `aalta`, `lydia`, `lisa`, `black` | 2LTL → one-variable LTLf → LTLf solver | the solver (see below) |
| `nusmv-bdd`, `nusmv-bmc` | 2LTL → one-variable LTL → NuSMV | NuSMV |
| `nusmv-circuit-bdd`, `nusmv-circuit-kind` | 2LTL → direct summary circuit → NuSMV (BDD reachability / SAT k-induction) | NuSMV |

`nusmv-bmc` is bounded: it can refute but never prove, so a true property
reports UNKNOWN. On NOT PROVED, `aalta` prints a replayed witness word to
stderr. Solver routes call the drivers in `brasp/scripts/` with the
assembly jar, which the CLI rebuilds when sources change.

```sh
./rasp brasp verify equivalent A.brasp B.brasp --route aalta
./rasp brasp verify empty prog.brasp --route nusmv-bdd
./rasp brasp verify empty brasp/examples/brasp/contains_ab.brasp --abc /path/to/abc
./rasp brasp verify equivalent reference.brasp learned.brasp --abc /path/to/abc
./rasp brasp verify subset candidate.brasp specification.brasp --abc /path/to/abc

./rasp crasp verify equivalent reference.crasp learned.crasp --kind2 /path/to/kind2
./rasp crasp verify subset candidate.crasp specification.crasp --config kind2.toml
./rasp crasp verify check reference.crasp --output-rule Out --kind2 /path/to/kind2

./rasp crasp verify equivalent reference.crasp learned.crasp --route chc
./rasp crasp verify subset candidate.crasp specification.crasp --route eldarica
./rasp crasp synthesize ... --route chc
```

C-RASP has two encodings. `--route kind2` (the default) translates to Lustre
and runs Kind2. `--route chc` encodes the relation as constrained Horn
clauses (`crasp/rasp-translation/rasptranslation/chc.py`): one invariant over
the lockstep product of the two programs (length, symbol counts, the other
prefix counts, and the last values of windowed bodies), so `sat` means an
inductive invariant exists (PROVED) and `unsat` means NOT PROVED. It runs
Eldarica and Z3 (Spacer) side by side and takes the first answer;
`--route eldarica` and `--route z3` use one solver. On NOT PROVED the CLI
prints a counterexample word, read off Eldarica's derivation or found by
searching short words. Programs whose rules depend on themselves at the same
position are rejected; dependencies through earlier positions (`#<`) are fine.

C-RASP uses the existing Lustre translation API and reads explicit Kind2 XML
property answers. `check` means the chosen output is always true at end of
stream; `disjoint` is also available. Binary comparisons accept
`--output-rule` and `--other-output-rule`. The languages cannot be compared
across one another by this CLI. C-RASP comparison requires matching alphabets.

Set `ABC_BIN`, `KIND2_BIN`, `ELDARICA_BIN` or `Z3_BIN` instead of passing executable paths each time.
The CLI also automatically finds a workspace-local ABC at `abc/abc` and
Kind2 at `kind2/bin/kind2`.
ABC is included as a git submodule pinned to a tested commit. To build it:

```sh
git submodule update --init abc   # or clone with --recurse-submodules
make -C abc -j4 ABC_USE_NO_READLINE=1
```

Kind2 is likewise a git submodule pinned to release v3.0.0, and the CLI
automatically finds `kind2/bin/kind2`. Building it needs OPAM (OCaml) and the
ZeroMQ C library; at run time it needs an SMT solver, Z3 by default, on `PATH`.

```sh
git submodule update --init kind2
opam install --deps-only ./kind2   # OCaml dependencies (may prompt for zmq)
make -C kind2                      # produces kind2/bin/kind2
```

Alternatively, copy a prebuilt Kind2 v3.0.0 binary (from the GitHub release)
to `kind2/bin/kind2`; that directory is git-ignored by the submodule.

Eldarica 2.1 (Horn-clause routes) is a Java jar; the CLI finds `eldarica/eld`
(git-ignored). Z3 is the one Kind2 uses.

```sh
curl -fsSLO https://github.com/uuverifiers/eldarica/releases/download/v2.1/eldarica-bin-2.1.zip
unzip eldarica-bin-2.1.zip && chmod +x eldarica/eld   # creates eldarica/
```

### Baseline solvers (B-RASP one-variable LTL route)

The paper's baselines translate B-RASP → 2LTL → one-variable LTL and hand the
formula to an off-the-shelf solver (`brasp/scripts/aalta_baseline.py`,
`nusmv_baseline.py`, `ltlf_solver_baseline.py`). Aalta is a git submodule;
its bundled MiniSat needs a two-line patch to compile with current clang:

```sh
git submodule update --init aaltaf
git -C aaltaf apply ../brasp/scripts/ltlf_solvers/aaltaf.patch
make -C aaltaf FLAG="-I./ -I./minisat/ -D __STDC_LIMIT_MACROS -D __STDC_FORMAT_MACROS -std=gnu++98 -w"
```

NuSMV 2.7.1 is a binary download (git-ignored) into `nusmv/`, which the
NuSMV scripts use when `NuSMV` is not on `PATH`:

```sh
curl -LO https://nusmv.fbk.eu/distrib/2.7.1/NuSMV-2.7.1-macos-universal.tar.xz
tar xf NuSMV-2.7.1-macos-universal.tar.xz && mkdir -p nusmv
cp -R NuSMV-2.7.1-macosx/* nusmv/
```

The macOS binary links MacPorts libraries under `/opt/local/lib`. Without
MacPorts, relink it to the system `libxml2`/`libedit` and Homebrew `gmp`:

```sh
for b in nusmv/bin/NuSMV nusmv/bin/ltl2smv; do
  install_name_tool -change /opt/local/lib/libxml2.2.dylib /usr/lib/libxml2.2.dylib \
    -change /opt/local/lib/libedit.0.dylib /usr/lib/libedit.3.dylib \
    -change /opt/local/lib/libgmp.10.dylib "$(brew --prefix gmp)/lib/libgmp.10.dylib" "$b"
  codesign -f -s - "$b"
done
```

A Kind2 config is TOML with `kind2_executable = "/path/to/kind2"`.
`--timeout SECONDS` defaults to 120 (B-RASP compilation and solving, excluding
build; C-RASP solving). Verdicts go to stdout; solver diagnostics, including
raw counterexamples, go to stderr. Absence of a counterexample is never treated
as a proof unless the backend explicitly reports one.

| Exit | Learning | Verification |
| --- | --- | --- |
| 0 | Fits all samples | PROVED |
| 1 | Input/build/runtime error | Input/build/compiler error |
| 2 | Budget exhausted with sample errors | NOT PROVED |
| 3 | — | UNKNOWN or timeout |

## Layout and existing workflows

| Location | Purpose |
| --- | --- |
| `rasp`, `cli/` | Shared launcher and command line (Scala 3; `cli/rasp.py` is the earlier Python version) |
| `brasp/src/main/scala/synthesis/` | B-RASP learner and verification circuit adapter |
| `crasp/src/main/scala/LS/` | Existing C-RASP local search and CEGIS |
| `crasp/src/main/scala/cli/` | Dataset learning and evaluation adapters |
| `crasp/rasp-translation/` | Python C-RASP parsing and translation, used by some benchmark scripts |
| `cli/src/test/` | CLI tests and the parity check against the Python translations |
| `tests/` | Regression tests of the Python CLI and the benchmark scripts |

Existing experiment runners, constraint learning, and optimization remain
available through their original entry points. See [C-RASP documentation](crasp/README.md)
and [B-RASP documentation](brasp/README.md) for those specialized workflows.
For verification through the current sources, use the shared CLI above;
some historical B-RASP benchmark scripts target an older translator interface.

```sh
(cd cli && sbt test)                  # command line; add the parity check below
python3 -m unittest discover -s tests -v
./rasp test all
```

The Scala C-RASP translations reproduce the Python ones byte for byte. To check
this on every `.crasp` file and every program pair of the paper's experiments,
write the Python outputs first; `sbt test` then compares (about two minutes):

```sh
PYTHONHASHSEED=0 python3 cli/golden/make_golden.py cli/target/golden-py
(cd cli && sbt test)
```

## License

RASPV is released under the MIT License ([LICENSE](LICENSE)). The directory
`crasp/` is distributed under its own BSD-3-Clause license
([crasp/LICENSE](crasp/LICENSE)). Third-party solvers (the git submodules `abc/`,
`kind2/` and `aaltaf/`, and the solvers the Dockerfile downloads) keep their own
licenses; [artifact/README.md](artifact/README.md#license-and-third-party-components)
lists them.
