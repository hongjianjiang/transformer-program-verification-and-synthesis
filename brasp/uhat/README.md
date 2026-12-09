# Training a UHAT and verifying what it learned

A masked unique-hard-attention transformer (UHAT) recognises exactly the
star-free languages, and so does B-RASP — which is what the rest of this
repository compiles and model-checks. This package closes the loop from the
other end: it *trains* a model in that class, reads a B-RASP program off the
weights, and hands it to the existing verification routes.

```
train (torch)  ->  extract  ->  .brasp  ->  2LTL -> PVWAA -> circuit -> abc
```

## Quickstart

```bash
python3 -m uhat.train --task ends_ab --layers 1 --heads 2 --terms 1 \
    --out examples/brasp/learned__ends_ab.brasp \
    --jar target/scala-3.5.1/brasp-verification.jar
```

which prints the learned program

```
h1_1   = rightmost(true, !is_a@j)
accept = !is_bos & !is_a & is_b & !h1_1
```

and then, against a hand-written specification of the same language:

```bash
java -jar target/scala-3.5.1/brasp-verification.jar \
    --equivalent spec_ends_ab.brasp examples/brasp/learned__ends_ab.brasp --run-abc
# ABC: PROVED — the languages are equivalent.
```

That last step is the point: the claim is not "the model scored well on a test
set" but "the program the model computes is *the* language", proved.

## Why extraction is exact

The model is a UHAT whose every activation is one Boolean per position, and
whose score, value, and combination functions are small DNFs over the
Booleans available at that layer — i.e. the shape of a B-RASP subprogram.
Two things make the read-off exact rather than approximate:

* **The attention relaxation is exact, not merely smooth.** Writing `s_j` for
  the probability that `j` satisfies a head's score predicate, the
  probability that `j` is the *rightmost* such position is
  `s_j * prod_{j<k<i} (1 - s_k)`, with `prod_{k<i} (1 - s_k)` left over for
  "nothing matched", which contributes `false`. At 0/1 scores this *is*
  `Brasp.evaluate`; in between it is differentiable with closed-form suffix
  products. No temperature annealing on the attention itself.
* **Training ends in the discrete regime.** The last quarter of training runs
  with argmax gates and straight-through binarised activations, so the thing
  being optimised at the end is the program that gets extracted.

`tests/test_uhat.py` checks the invariant directly — a hardened model and its
extraction agree on every word, at random weights, across five architectures.
That is a sharper test than checking it only where training happened to land.

## What the knobs do, and one that bites

`--layers`, `--heads`, `--terms` set the architecture; unused heads are pruned
out of the extracted program, so over-provisioning costs nothing in the output.

The one non-obvious hazard is `Schedule.binarisation_weight`, which pushes
derived features toward 0/1 during the soft phase. It is **off by default and
should stay off**: at 0.05 it takes `ends_ab` from 6/6 restarts solved to 1/6.
It bites before a head carries any information, freezing it at a constant, and
the hard phase discretises the features anyway. When a run stalls, the
signature is a plateau where the output uses only base features — e.g.
`accept = !is_a & is_b`, which is "ends in b", 0.75 accuracy, all
false-positives and no false-negatives.

Restarts matter more than steps. Failures are greedy-basin failures, not slow
convergence, and a failed restart is usually visible within a few hundred
steps.

## Scope of this package in RASPV

The library (`train`, `extract`, `brasp`, `tasks`) is kept because the B-RASP
benchmark generators (`scripts/brasp_families.py`, `scripts/dyck_family.py`) and
`scripts/uhat_dfa.py` use its B-RASP builders. The scripts, Slurm jobs and
result tables of the separate UHAT training study (sweeps, coverage, padding,
certification) are not part of the RASPV artifact; they remain in the git
history before the Zenodo snapshot. The empty-word audit cited in the paper is
`results/uhat_empty_word_audit.{md,csv}` with its inputs
`results/uhat_{coverage,iid,padded}_verdicts.csv` and
`results/uhat_iid_certified.csv`.
