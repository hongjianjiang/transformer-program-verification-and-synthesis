# Reference programs for the classic suite

Hand-written B-RASP and C-RASP programs used as oracles for learn-then-verify
(`run_flare.py --verify`). Every file scores 100% on every split of its
language; `check_references.py` re-checks this (C-RASP without the empty word).
The Python C-RASP front end does not accept comments, so provenance is here.

| File | Source |
| --- | --- |
| `tomita-{1,2,4,7}.brasp` | `brasp/examples/brasp/tomita_{1,2,4,7}.brasp`, tokens renamed 0 → a, 1 → b |
| `contains-ab`, `contains-aba`, `contains-abc`, `a-before-b`, `a-star-b-star`, `starts-ab`, `ends-ab` (`.brasp`) | `brasp/examples/brasp/` (UHAT tasks), unchanged |
| `tomita-4.crasp`, `tomita-7.crasp` | `crasp/examples/`, unchanged |
| `tomita-1.crasp`, `tomita-2.crasp` | `crasp/examples/tomita-{1,2}.crasp` with a and b swapped (the suite renames 0 → a, 1 → b) |
| `contains-ab.crasp` | `crasp/examples/starabstar.crasp` |
| `a-before-b.crasp` | `crasp/examples/piecewise-testtable-2.crasp` |
| `a-star-b-star.crasp` | `crasp/examples/asbs.crasp` (this file is a\*b\*, not bⁿaⁿ) |
| `aa-star.crasp` | `crasp/examples/aastar.crasp`, alphabet widened to {a, b} |
| `dyck-1.crasp` | `crasp/examples/dyck.crasp`, l → a, r → b |
| `count-eq.crasp`, `anbn.crasp`, `anbncn.crasp` | new |

Problems found in the existing examples while building these (status as of the
reference-fix commit):

* `brasp/examples/brasp/tomita_2.brasp` rejects the empty word, which is in
  Tomita 2. The copy here also accepts at BOS. On the current main branch,
  `rasp brasp verify equivalent` reported PROVED for the two versions (the
  circuit route's empty-word bug). **Fixed:** the example now accepts at BOS
  (checked on every word up to length 10), and the verifier decides the empty
  word itself.
* `crasp/examples/anbncn.crasp` accepts words outside aⁿbⁿcⁿ under the
  evaluator (for example `abcb` and `aabbacc`), so `anbncn.crasp` here is new.
  **Fixed:** the example is now this reference (checked on every word up to
  length 8; the old one had 148 false positives there).
* `crasp/examples/tomita-3.crasp`, `tomita-5.crasp` and `tomita-6.crasp` are
  placeholders (`Out = a`), so there is no C-RASP reference for those
  languages. Any verification of learned tomita-3/5/6 programs against them is
  meaningless. **Guarded:** `utils.Verify` now returns UNKNOWN for any check
  that involves a file marked `STUB, not a reference program`, and refuses to
  label words with it, so the CEGIS runners can no longer report them verified.
* For the RunPL targets D2 … D12, the oracle files describe bounded-depth
  Dyck, but the dataset generator (`Dataset.generateDnWithRange`) emits a
  single positive word, aⁿ⁻¹bⁿ⁻¹, repeated. The "eval accuracy" reported for
  them in `crasp/result.md` is therefore accuracy on one positive word plus
  random negatives, not on Dₙ.
