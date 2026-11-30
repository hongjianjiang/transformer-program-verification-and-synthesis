# RASPV artifact

```sh
git submodule update --init            # abc, kind2, aaltaf
docker build -f artifact/Dockerfile -t raspv .
docker run --rm -it raspv bash artifact/smoke.sh        # ~5 min, prints "smoke test passed"
```

## Pinned components

| Component | Version | Source |
| --- | --- | --- |
| ABC | submodule commit (`git -C abc rev-parse HEAD`) | github.com/berkeley-abc/abc |
| Kind2 | v3.0.0 release binary (same version as the `kind2/` submodule) | github.com/kind2-mc/kind2 |
| Z3 | Ubuntu 24.04 package | apt |
| Aalta (`aaltaf`) | submodule commit + `brasp/scripts/ltlf_solvers/aaltaf.patch` | github.com/lijwen2748/aaltaf |
| NuSMV | 2.7.1 linux64 release | nusmv.fbk.eu |
| Java / sbt / Lark | OpenJDK 21 / sbt 1.12.0 / lark 1.3.1 | apt / GitHub / PyPI |

Not in the image: BLACK, Lisa and Lydia (routes `black`, `lisa`, `lydia`). Their
build (`brasp/scripts/ltlf_solvers/install.sh`) targets macOS with Homebrew and
needs Spot, MONA, CUDD and a C++20 LLVM toolchain.

## Reproducing the paper

Run from `/rasp` inside the image. `results/...` below is short for
`benchmarks/learning/results/...`. Each committed results folder has the exact
commands in a `COMMANDS.sh`; the times below are from a thermally throttled
4-core laptop running four processes in parallel.

| Paper | Command | Time |
| --- | --- | --- |
| Fig. 2, Table 2 (B-RASP routes) | `cd brasp && bash scripts/rerun_figure2.sh results/figure2_rerun` | 1–2 days (`LIMIT=10 REPS=1` for a sample) |
| FLaRe data | `python3 benchmarks/learning/fetch_flare.py` | download |
| Classic suite data | `python3 benchmarks/learning/make_classic.py --check` (regenerates and compares checksums) | ~10 s |
| Table 3 (learning sweep), per suite | `python3 benchmarks/learning/run_flare.py --data benchmarks/learning/<flare\|classic> --learners brasp crasp rpni --seeds 1 2 3 4 5 --verify --timeout 7200 --results results/full/<suite>.jsonl --programs results/full/programs` | ~12 process-hours in total with the compiled scorer (63 with the reference scorer); split languages across processes with `--languages` as in `results/full-20261127/COMMANDS.sh` |
| Table 4 (counterexamples) | `./rasp <brasp\|crasp> verify equivalent <reference> <learned>`, e.g. on `results/full-20261127/programs/anbn.crasp.s1.crasp` | seconds each |
| Table 6 (synthesis), B-RASP | `python3 benchmarks/learning/run_synthesize.py --data benchmarks/learning/<suite> --learners brasp --seeds 1 2 3 4 5 --rounds 10 --results results/synth/<suite>.brasp.jsonl` | < 1 h per suite |
| Table 6 (synthesis), C-RASP | the same with `--learners crasp`; for Tomita 4 and 7 add `--languages tomita-4` (or `tomita-7`) `--timeout 600` (10-minute limit per run) | a few hours |
| C-RASP seeding (§6.3) | `python3 benchmarks/learning/run_crasp_seeding.py --timeout 300 --out results/crasp_seeding` | ~1.25 h |
| Paper numbers and tables | `python3 benchmarks/learning/summarize_paper.py --sweep results/full-20261127 --synth results/synth-20261128 --out paper` (writes `learning-numbers.tex`, `learning-table.tex`, `synth-table.tex`) | seconds |
| Table 5 (literature languages) | `python3 benchmarks/literature/run_learning.py --jobs 4` | ~3 h |
| §6.4 (C-RASP verification) | `python3 benchmarks/literature/verify_pairs.py` | ~10 min |
| Fig. 3 (C-RASP scaling) | `python3 benchmarks/literature/scaling.py` (`--timeout 300`) | up to 300 s per instance |
| Verification of the bundled FLaRe programs | `python3 benchmarks/learning/verify_learned.py` | ~2 min |

The Figure 2 inputs live in `brasp/results/*/inputs/`, which git ignores; they are
included in the archived image and in the Zenodo record.

## Status

Built and smoke-tested on 2026-12-01 (Docker 28.0.1 on an Intel Mac, `linux/amd64`):
`docker build -f artifact/Dockerfile -t raspv .` produces a 2.43 GB image, and
`docker run --rm raspv bash artifact/smoke.sh` passes all 17 checks in 39 s. A build
from scratch took 25–50 minutes, mostly ABC's compilation (~7 min) and sbt
downloading the Scala dependencies (4–41 min, depending on the network). Only
`linux/amd64` has been built; an `arm64` image (e.g. for Apple silicon) has not
been tested. **TODO:** deposit the image and the repository on Zenodo for a DOI.
