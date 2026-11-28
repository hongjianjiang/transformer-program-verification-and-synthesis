# Reduced-budget pass, 2026-11-27

A pipeline check, not the paper configuration: one seed, B-RASP 5,000 × 2
(the runner default is 20,000 × 5), C-RASP `--iters 5000 --restarts 2`, first
300 training words, `--verify` with ABC (B-RASP), Kind2 v3.0.0 + Z3
(C-RASP) and exact product search (RPNI). Run in a 4-core cloud container.

* `classic.md` / `classic.csv` / `classic.jsonl`: the 19-language classic suite.
* `flare.md` / `flare.csv` / `flare.jsonl` + `flare.rpni.jsonl`: all 18 FLaRe languages.
* `programs/`: every learned program (`.brasp`, `.crasp`, RPNI DFA as `.json`).

What it shows at this budget:

* Learn-then-verify separates "fits" from "correct". C-RASP fit the samples of
  anbn (test 0.999) and tomita-2 (0.993), and Kind2 refuted both. Of the 10
  B-RASP/C-RASP sample fits with a reference, 7 were proved equivalent, 2
  refuted and 1 UNKNOWN (next point).
* The empty-word guard fired on a real learned program: for a-star-b-star,
  ABC's circuit route said PROVED for the learned B-RASP program, which
  disagrees with the reference on the empty word.
* The C-RASP learner can emit cyclic definitions (count-eq: B3 → C3 → C2 → B3).
  The Scala evaluator accepts the program; Kind2 rejects the Lustre, and the
  CLI reports UNKNOWN.
* RPNI fits every sample and is proved equivalent on 13 of 19 classic
  languages, including the non-star-free tomita-3/5/6 (and scores 1.000 on
  FLaRe parity). On counting languages and FLaRe's non-regular languages it
  is near chance (0.48–0.72), where C-RASP reaches 0.99–1.00 on dyck-1,
  count-eq, anbn and majority and 0.74–0.95 on the other non-regular FLaRe
  languages (anbncn is the exception at 0.53).
* B-RASP at this budget fits only 4 of 11 star-free classic languages; the
  budget study in `../brasp_budget` suggests the full budget is needed.
* C-RASP program size reads 9 lines everywhere because the learner's
  template has a fixed number of rules (`--bools 4 --counts 3`).
