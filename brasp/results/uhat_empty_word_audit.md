# Empty-word audit of UHAT equivalence results (2026-11-29)

The old `--equivalent SPEC LEARNED --run-abc` jar path decided equivalence over nonempty words only;
a PROVED there is sound iff both programs also agree on the empty word. `scripts/uhat_empty_word_audit.py`
evaluated every learned program under `results/` and every specification of the same name under
`examples/brasp/` on the empty word (one JVM, `brasp.synthesis.EmptyWord`).

- 3558 learned programs, 9448 (learned, spec) pairs; 122 pairs disagree on the empty word (`uhat_empty_word_audit.csv`).
- Equivalence CSVs whose PROVED rows are all unaffected: `uhat_equivalence_*.csv`, `uhat_iid_certified.csv`, `uhat_coverage_verdicts.csv`, `uhat_padded_verdicts.csv`, and the `uhat_sweep` / `uhat_new` best picks (their disagreeing programs are non-selected configurations with train accuracy < 1).
- **`uhat_iid_verdicts.csv`: 25 PROVED rows are unsound** (spec `examples/brasp/random100/<task>.brasp`): the learned program and the specification differ on the empty word, so the correct verdict is NOT PROVED with witness (empty word). The paper does not use this table.

| task | stem | learned accepts ε | spec accepts ε |
|---|---|---|---|
| rand_004 | rand_004__l9_h1_t1 | true | false |
| rand_010 | rand_010__l5_h1_t1 | true | false |
| rand_011 | rand_011__l4_h1_t1 | true | false |
| rand_011 | rand_011__l6_h1_t2 | true | false |
| rand_013 | rand_013__l8_h1_t1 | true | false |
| rand_014 | rand_014__l6_h1_t1 | true | false |
| rand_015 | rand_015__l6_h1_t1 | true | false |
| rand_015 | rand_015__l9_h1_t1 | true | false |
| rand_016 | rand_016__l3_h1_t1 | true | false |
| rand_016 | rand_016__l5_h1_t1 | true | false |
| rand_018 | rand_018__l2_h1_t1 | true | false |
| rand_022 | rand_022__l5_h1_t1 | true | false |
| rand_023 | rand_023__l4_h2_t2 | true | false |
| rand_023 | rand_023__l5_h1_t2 | true | false |
| rand_034 | rand_034__l3_h1_t1 | true | false |
| rand_062 | rand_062__l3_h2_t2 | true | false |
| rand_066 | rand_066__l3_h1_t1 | true | false |
| rand_069 | rand_069__l4_h1_t1 | true | false |
| rand_076 | rand_076__l3_h2_t2 | true | false |
| rand_080 | rand_080__l4_h2_t2 | true | false |
| rand_081 | rand_081__l4_h1_t1 | true | false |
| rand_086 | rand_086__l2_h1_t1 | true | false |
| rand_088 | rand_088__l4_h1_t1 | true | false |
| rand_092 | rand_092__l3_h1_t1 | true | false |
| rand_095 | rand_095__l2_h2_t1 | true | false |
