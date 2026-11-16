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

| Paper | Command (inside the image, from `/rasp`) | Time |
| --- | --- | --- |
| Fig. 2, Table 1 | `cd brasp && bash scripts/rerun_figure2.sh results/figure2_rerun` | 1–2 days (`LIMIT=10 REPS=1` for a sample) |
| Table 2 (FLaRe) | `python3 benchmarks/learning/fetch_flare.py && python3 benchmarks/learning/run_flare.py` | hours |
| FLaRe verification | `python3 benchmarks/learning/verify_learned.py` | ~2 min |
| RQ3 (literature) | `python3 benchmarks/literature/run_learning.py --jobs 4` | ~3 h |
| RQ4 (C-RASP) | `python3 benchmarks/literature/verify_pairs.py` | ~10 min |

The Figure 2 inputs live in `brasp/results/*/inputs/`, which git ignores; they are
included in the archived image and in the Zenodo record.

## Status

The Dockerfile has not been built yet (no Docker daemon on the authoring
machine); `artifact/smoke.sh` passes on the host. **TODO:** build the image,
run the smoke test in it, and deposit image + repository on Zenodo for a DOI.
