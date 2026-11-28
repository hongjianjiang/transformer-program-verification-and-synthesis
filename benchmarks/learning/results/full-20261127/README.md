# Full learning sweep, 2026-11-27

Both suites (`flare`, 18 languages; `classic`, 19 languages), learners B-RASP,
C-RASP and RPNI, seeds 1–5, with `--verify` against the reference programs.
Exact commands: [`COMMANDS.sh`](COMMANDS.sh).

| File | Contents |
| --- | --- |
| `flare.jsonl`, `classic.jsonl` | one record per (language, learner, seed): 198 + 209 = 407 |
| `flare.md`, `classic.md` | `summarize.py` tables |
| `programs/` | every learned program (`.brasp`, `.crasp`) and RPNI DFA (`.rpni.json`) |
| `crasp_seeding/` | `run_crasp_seeding.py --timeout 300`: C-RASP targets with and without warm-start seeds |

## Configuration

- B-RASP: runner defaults, 300 training words, 20,000 iterations × 5 restarts,
  class-balanced objective, 6 slots, depth 2.
- C-RASP: runner defaults, 300 training words (empty word dropped), 20,000 × 5,
  4 Boolean + 3 count rules.
- Learner wall-clock limit 7,200 s (`--timeout 7200`), verify limit 600 s.
  No learner call reached the limit: every B-RASP/C-RASP record is `fits` or
  `exhausted`.
- Verification: B-RASP with ABC (circuit route), C-RASP with Kind2, RPNI by
  exact DFA product search against the generator automaton.

## Machine

MacBook Pro, Intel Core i7-1068NG7 (4 cores / 8 threads), 16 GB, macOS 15.
Four `run_flare.py` workers ran in parallel (plus the C-RASP seeding process
for the first hour), alongside the owner's desktop applications. The CPU was
thermally throttled for the whole run (`pmset -g therm`: `CPU_Speed_Limit`
56–58). Wall-clock times are therefore about 3× those of the reduced pass in
`../reduced-20261127/`, and are only comparable within this sweep. The sweep
ran from 2026-11-27 10:49 to 2026-11-28 07:40 (UTC+8).

A first start with the default 1,800 s learner limit was aborted after
30 minutes: B-RASP searches on languages with no B-RASP program run the full
budget, which took longer than 1,800 s on this machine. That start also left
orphaned JVMs behind on timeout, fixed in `run_flare.py` before this run.

## Reading the tables

- **C-RASP Size is not a program size.** The learner fills a fixed template
  (4 Boolean + 3 count rules, plus the output rule and the alphabet line), so
  every learned C-RASP program has 9 lines.
- Verified `—`: no reference program for the language, or not run because the
  search was exhausted without fitting and no program was verified.
- C-RASP `UNKNOWN` verdicts (Kind2 inconclusive within 600 s) count as not
  proved: dyck-1 seeds 1–5, count-eq seeds 3–5, contains-ab seeds 1–2.

## Decoded counterexamples (checked with `rasp ... eval` on both programs)

| Language | Learner, seed | Word | Learned | Reference |
| --- | --- | --- | --- | --- |
| first | B-RASP, 1 | `b` | reject | accept |
| even-pairs | B-RASP, 2 | `aa` | reject | accept |
| starts-ab | B-RASP, 2 | `ab` | reject | accept |
| tomita-2 | B-RASP, 1 | `aba` | accept | reject |
| anbn | C-RASP, 1 | `ababab` | accept | reject |
| tomita-2 | C-RASP, 1 | `abba` | accept | reject |
| anbncn | C-RASP, 1 | `bac` | accept | reject |

The B-RASP words are the shortest disagreement (all shorter words checked).
`b` occurs 121 times in the full `first` training set but not in the first
300 words the learner sees.
