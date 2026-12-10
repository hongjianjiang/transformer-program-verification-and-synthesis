# RASPV artifact

Artifact for the paper *Learning and Verifying Transformer Programs with
RASPV* (`paper/main-10p.tex`). It contains the source code of
RASPV, a Dockerfile with the pinned solvers, all benchmarks and reference
programs, the inputs of the route comparison, and the raw results of every
experiment in the paper together with the commands that produced them.

```sh
git submodule update --init                     # abc, kind2, aaltaf (not needed for the Zenodo archive)
bash artifact/route_inputs.sh unpack            # inputs of Fig. 2 (only needed to rerun it)
docker build -f artifact/Dockerfile -t raspv .  # 20-50 minutes
docker run --rm -it raspv bash artifact/smoke.sh
```

The smoke test (about one minute) runs the CLI tests, asks every included solver
a question with a known answer, learns and verifies a small program, and finally
runs `benchmarks/paper_claims.py`, which recomputes every number of the paper's
evaluation from the recorded results (see below). It prints `smoke test passed`.

## Checking the paper's numbers (minutes)

```sh
python3 benchmarks/paper_claims.py --verbose
```

recomputes, from the raw results in this repository and without running a
solver, every number that Section 4 states (and the abstract, introduction,
Example 3 and conclusions repeat): the benchmark counts, the decided counts,
times and per-family claims of Fig. 2, the C-RASP reference results, every cell
of Tables 1 and 2, the accuracy, testing-baseline and ablation claims of
"Results of Synthesis", and the macros in `paper/learning-numbers.tex`. Each
claim also names the phrase of `paper/main-10p.tex` that states it, so the check
fails if the paper and the results drift apart. It also regenerates
`paper/routes-cactus.tex` (Fig. 2) and `paper/learning-numbers.tex` and compares
them with the files the paper includes. It needs only Python 3.10 and runs
outside the image too.

## Where each result comes from

In the second column, `results/` is short for `benchmarks/learning/results/`;
commands run from the repository root. Every results folder
holds the exact commands of its run (`COMMANDS.sh` or `COMMANDS-*.md`); they
start with `cd $HOME/work/cav27`, the authors' checkout, so run their commands
from the repository root instead (`/rasp` in the image). Times
are from the paper's machine (4-core Intel laptop, four processes in parallel,
thermally throttled), so they are indicative.

| Paper | Recorded results | Command to rerun | Time |
| --- | --- | --- | --- |
| Sect. 4, Benchmarks | `brasp/results/figure2_rerun_20261117/instances.tsv`, `benchmarks/learning/{flare,classic}/manifest.json`, `benchmarks/learning/reference/`, `benchmarks/literature/{programs,data}/` | FLaRe: `python3 benchmarks/learning/fetch_flare.py`; Classic: `python3 benchmarks/learning/make_classic.py --check`; Expressivity: `python3 benchmarks/literature/generate.py` (done in the image) | seconds |
| Fig. 2 (B-RASP routes, 102 instances) | `brasp/results/figure2_rerun_20261117/<route>/rep{1,2,3}.jsonl`, `summary.md`, `machine*.txt` | `bash artifact/route_inputs.sh unpack`, then `cd brasp && bash scripts/rerun_figure2.sh results/figure2_rerun` and `python3 paper/make-routes-cactus.py brasp/results/figure2_rerun /tmp/routes-cactus.tex`. `LIMIT=10 REPS=1` gives a sample. The `lisa` route needs Lisa (not in the image; use `ENGINES="direct-abc elim-abc direct-nusmv circuit-nusmv-kind aalta elim-nusmv-bdd elim-nusmv-bmc"`) | 1-2 days |
| Sect. 4, C-RASP reference programs (26 inclusions, 29 self-equivalences) | `benchmarks/literature/results/pairs.jsonl` | `python3 benchmarks/literature/verify_pairs.py` | ~10 min |
| Sect. 4, $D_k\subseteq D_{k+1}$ and Dyck-1 $\subseteq D_k$ | `benchmarks/literature/results/scaling/kind2.jsonl` | `python3 benchmarks/literature/scaling.py --timeout 300` | up to 300 s per instance |
| Table 1 (C-RASP routes, 61 checks) | `results/chc-20261209/{learned,synth}.jsonl` (see its `README`) | `python3 benchmarks/learning/verify_chc.py --sweep benchmarks/learning/results/nopast-20261203 --synth benchmarks/learning/results/synth-20261209 --out benchmarks/learning/results/chc-20261209 --routes eldarica z3 kind2-ts kind2`, then `python3 benchmarks/learning/crasp_routes_table.py` | ~1 h |
| Table 2, round 1, FLaRe and Classic | B-RASP `results/full-20261127/`, C-RASP `results/nopast-20261203/`; Kind2 UNKNOWNs decided by `results/chc-20261209/learned.jsonl` | `run_flare.py` as in each folder's `COMMANDS.sh` | B: ~12 process-hours; C: a few hours |
| Table 2, round 1, Expressivity | `benchmarks/literature/results/learning-20261203.jsonl` without the 11 languages that Classic also contains (Tomita 1-7, `aa-star`, `anbn`, `anbncn`, `dyck-1`; the paper counts them once, in Classic, see `duplicates()` in `benchmarks/paper_claims.py`); Kind2 UNKNOWNs: `benchmarks/literature/results/chc-20261206.jsonl` | `benchmarks/literature/results/COMMANDS-20261203.md` and `COMMANDS-chc-20261206.md` | ~3 h |
| Table 2, Final, CE (with counterexamples) | B-RASP `results/synth-20261128/{flare,classic}.brasp.jsonl`; C-RASP `results/synth-20261209/` (20 minutes per run, 120 s per check); UNKNOWN finals decided by `results/chc-20261209/synth.jsonl` | `run_synthesize.py` as in `benchmarks/learning/results/synth-20261128/COMMANDS.sh` (B-RASP; its larger limits were never reached: longest run 187 s) and stage 1 of `benchmarks/learning/results/synth-20261209/COMMANDS.sh` (C-RASP) | B: < 1 h per suite; C: ~1.5 h |
| Table 2, Final, Seed (reseed-only ablation) | B-RASP `results/ablation-reseed-20261208/*.brasp.jsonl`; C-RASP `results/ablation-reseed-20261209/*.jsonl` (20 minutes per run, 120 s per check); UNKNOWN finals decided by `results/ablation-reseed-20261209/chc/synth.jsonl` | stage 1 of `benchmarks/learning/results/ablation-reseed-20261208/COMMANDS.sh` (B-RASP) and stages 2 and 3 of `benchmarks/learning/results/synth-20261209/COMMANDS.sh` (C-RASP) | B: ~30 min; C: ~1.5 h |
| Results of Synthesis: testing baseline (48 of 51 found up to length 10) | `results/shortest-errors-20261208.jsonl` (FLaRe, Classic), `benchmarks/literature/results/witness_lengths-20261203.jsonl` (Expressivity) | `python3 benchmarks/learning/shortest_errors.py --out benchmarks/learning/results/shortest-errors.jsonl` (stage 2 of the ablation's `COMMANDS.sh`), `python3 benchmarks/literature/witness_lengths.py` | minutes |
| Results of Synthesis: bugs found by cross-checking | `brasp/results/uhat_empty_word_audit.{md,csv}` (the B-RASP circuit route ignored the empty word: 25 wrong PROVED verdicts in 9,448 pairs). The second bug was in the C-RASP checker, which read a Kind2 run without an answer (timeout, unknown) as a proof; both were fixed in commit eb64d2a, with regression tests (`VerificationModelSuite`, `VerifyVerdictTest`, `test_kind2_verdicts.py`). The five wrong reference programs are described in `benchmarks/learning/reference/classic/README.md` | none: the audited programs came from earlier experiments that the artifact no longer contains (`brasp/scripts/uhat_empty_word_audit.py` is kept for reference) | - |
| Example 3 (`even-pairs`) | `results/full-20261127/` (seed 2), `results/shortest-errors-20261208.jsonl` | the session in Example 3, with `ep/` = `benchmarks/learning/flare/even-pairs/` and the reference `benchmarks/learning/reference/even-pairs.brasp` (the learner uses the first 300 training words) | ~20 min |
| Macros `\LearnFitRefuted`, `\LearnFitWithRef`, `\LearnVerifyMedian`, `\SynthRuns` | `paper/learning-numbers.tex` | `python3 benchmarks/learning/summarize_paper.py --sweep benchmarks/learning/results/full-20261127 --crasp-sweep benchmarks/learning/results/nopast-20261203 --synth benchmarks/learning/results/synth-20261128/flare.brasp.jsonl benchmarks/learning/results/synth-20261128/classic.brasp.jsonl benchmarks/learning/results/synth-20261209 --chc benchmarks/learning/results/chc-20261209 --out paper` | seconds |

A rerun gives the same verdicts but not the same times, and the learners'
results depend on the machine only through timeouts.

## Pinned components

| Component | Version | Source |
| --- | --- | --- |
| ABC | submodule commit (`git -C abc rev-parse HEAD`) | github.com/berkeley-abc/abc |
| Kind2 | v3.0.0 release binary (same version as the `kind2/` submodule) | github.com/kind2-mc/kind2 |
| Eldarica | 2.1 release (`eldarica/eld`) | github.com/uuverifiers/eldarica |
| Z3 | 4.15.4.0 (`z3-solver` wheel, binary on `PATH`; used by Kind2 and the Horn-clause routes) | PyPI |
| Aalta (`aaltaf`) | submodule commit + `brasp/scripts/ltlf_solvers/aaltaf.patch` | github.com/lijwen2748/aaltaf |
| NuSMV | 2.7.1 linux64 release | nusmv.fbk.eu |
| Java / sbt / Lark / NumPy | OpenJDK 21 / sbt 1.12.0 / lark 1.3.1 / numpy 1.26.4 | apt / GitHub / PyPI |

The paper's Horn-clause and Kind2 numbers were measured with Z3 4.17.0 on a Mac,
while the image pins `z3-solver` 4.15.4.0 because PyPI has no 4.17.0 wheel; the
verdicts should match, but times may differ.

Not in the image: Lisa, BLACK and Lydia (three of the ten routes of Fig. 2;
routes `lisa`, `black`, `lydia`). Their build
(`brasp/scripts/ltlf_solvers/install.sh`) targets macOS with Homebrew and needs
Spot, MONA, CUDD and a C++20 LLVM toolchain. Their recorded results are in
`brasp/results/figure2_rerun_20261117/{lisa,black,lydia}/`.

## Route inputs

The 102 inputs of Fig. 2 are generated B-RASP files of 194 MB, 100 of which
live in git-ignored `brasp/results/*/inputs/` folders. They ship as
`artifact/route-inputs.tar.gz` (19 MB) with SHA-256 sums in
`artifact/route-inputs.sha256`; `bash artifact/route_inputs.sh unpack` extracts
and checks them, `check` only checks them.

## Status

Built and smoke-tested on 2026-12-07 (Docker 28.0.1 on an Intel Mac, `linux/amd64`):
`docker build -f artifact/Dockerfile -t raspv .` produces a 3.14 GB image, and
`docker run --rm raspv bash artifact/smoke.sh` passes all 23 checks in 55 s. That
build took 17.5 minutes with the apt and sbt layers already cached (ABC's
compilation ~9 min, the sbt build ~3 min). A build from scratch took 25-50
minutes, mostly ABC's compilation and sbt downloading the Scala dependencies
(4-41 min, depending on the network). Only `linux/amd64` has been built; an
`arm64` image (e.g. for Apple silicon) has not been tested. **TODO:** deposit
the repository and the image (`docker save raspv | gzip`) on Zenodo for a DOI.

## License and third-party components

RASPV is released under the MIT License (`LICENSE` at the repository root); the
directory `crasp/` is under BSD-3-Clause (`crasp/LICENSE`). The image built
before `LICENSE` was added does not contain that file; the license applies all
the same. Third-party components keep their own licenses:

| Component | How it is obtained | License |
|---|---|---|
| ABC | git submodule `abc/` | UC Berkeley permissive license (`abc/copyright.txt`) |
| Kind2 | git submodule `kind2/` | Apache License 2.0 (`kind2/LICENSE.rst`) |
| Aalta | git submodule `aaltaf/` | GNU GPL v3 or later (`aaltaf/LICENCE`) |
| Eldarica 2.1 | downloaded by the Dockerfile | BSD-3-Clause (`eldarica/LICENSE`) |
| Z3 | `z3-solver` wheel, installed by the Dockerfile | MIT License (wheel metadata) |
| NuSMV 2.7.1 | downloaded by the Dockerfile | see upstream |
| Lisa, BLACK, Lydia | built separately, not in the image | see upstream |
