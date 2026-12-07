#!/usr/bin/env python3
"""LaTeX numbers and tables for the paper from the learning sweep (and, when
present, the synthesis runs).

  python3 benchmarks/learning/summarize_paper.py \\
      --sweep benchmarks/learning/results/full-20261127 \\
      [--crasp-sweep benchmarks/learning/results/nopast-20261203] \\
      --synth benchmarks/learning/results/synth-20261128 \\
      [--chc benchmarks/learning/results/chc-20261206] --out paper

--synth takes directories and/or single .jsonl files, e.g. B-RASP from
synth-20261128 and C-RASP from synth-20261203. --chc takes the output of
verify_chc.py (the recorded C-RASP programs re-verified by the Horn-clause
routes) and adds \\Chc... macros.

writes paper/learning-numbers.tex (\\newcommand macros), paper/learning-table.tex
and, with --synth, paper/synth-table.tex. Nothing is typed by hand.
"""
import argparse
import json
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
SUITES = ('flare', 'classic')
LEARNERS = (('brasp', r'\brasp'), ('crasp', r'\crasp'), ('rpni', 'RPNI'))
CLASSES = (('sf', 'star-free'), ('reg', 'regular, not star-free'), ('nonreg', 'non-regular'))


def language_class(info):
    if info['chomsky'] != 'R':
        return 'nonreg'
    return 'sf' if info.get('star_free') else 'reg'


def load(sweep):
    records = []
    for suite in SUITES:
        manifest = json.loads((HERE / suite / 'manifest.json').read_text())['languages']
        merged = sweep / f'{suite}.jsonl'
        files = [merged] if merged.exists() else sorted(sweep.glob(f'{suite}.w*.jsonl'))
        for line in (l for f in files for l in f.read_text().splitlines() if l.strip()):
            r = json.loads(line)
            r['suite'] = suite
            r['class'] = language_class(manifest[r['language']])
            records.append(r)
    return records


def verdict(r):
    v = r.get('verify')
    return v.get('verdict') if isinstance(v, dict) else None


def fits(r):
    return r.get('learn_status') == 'fits'


def test_acc(r):
    t = r.get('test')
    return t.get('accuracy') if isinstance(t, dict) else None


def macro(name, value):
    return f'\\newcommand{{\\{name}}}{{{value}}}\n'


def num(n):
    return f'{n:,}'.replace(',', '{,}')


CHC_SOLVERS = (('eldarica', 'Eld'), ('z3', 'Zthree'))


def chc_macros(directory):
    """Macros for the Horn-clause re-verification (verify_chc.py). A program is
    decided when either solver decides it (the chc route runs both and takes the
    first answer); its time is the faster deciding solver's."""
    def decided(r):
        return [r[s] for s, _ in CHC_SOLVERS if r.get(s, {}).get('verdict') in ('PROVED', 'NOT PROVED')]

    def answer(r):
        verdicts = {x['verdict'] for x in decided(r)}
        if len(verdicts) > 1:
            raise SystemExit(f"Eldarica and Z3 disagree on {r['program']}")
        return verdicts.pop() if verdicts else 'UNKNOWN'

    def seconds(r):
        return min(x['seconds'] for x in decided(r))

    def recorded(r):
        # Older files kept the recorded Kind2 verdict under 'kind2'.
        return r['kind2_recorded'] if 'kind2_recorded' in r else r.get('kind2')

    def proved_by(r, route):
        return isinstance(r.get(route), dict) and r[route]['verdict'] == 'PROVED'
    out = ''
    for name, P in (('learned', 'ChcLearn'), ('synth', 'ChcSynth')):
        rs = [json.loads(l) for l in (directory / f'{name}.jsonl').read_text().splitlines() if l.strip()]
        if name == 'learned':
            # The recorded Kind2 verdict is about this very program.
            bad = [r['program'] for r in rs if recorded(r) in ('PROVED', 'NOT PROVED')
                   and answer(r) not in ('UNKNOWN', recorded(r))]
            if bad:
                raise SystemExit(f'Horn-clause and Kind2 verdicts contradict on {bad}')
            kind2_unknown = [r for r in rs if recorded(r) not in ('PROVED', 'NOT PROVED')]
            out += macro(P + 'KindAgree', sum(answer(r) == recorded(r) for r in rs))
            out += macro(P + 'KindTsUnknownProved', sum(proved_by(r, 'kind2-ts') for r in kind2_unknown))
            out += macro(P + 'KindUnknown', len(kind2_unknown))
            out += macro(P + 'KindUnknownProved', sum(answer(r) == 'PROVED' for r in kind2_unknown))
            out += macro(P + 'KindUnknownMax', f"{max((seconds(r) for r in kind2_unknown if decided(r)), default=0):.1f}")
        else:
            # Final program of each synthesis run. A run that ended UNKNOWN (or timed
            # out) may have saved a program its last verification never finished on.
            unknown_runs = [r for r in rs if r['outcome'] == 'UNKNOWN']
            out += macro(P + 'UnknownRuns', len(unknown_runs))
            out += macro(P + 'UnknownRunsProved', sum(answer(r) == 'PROVED' for r in unknown_runs))
            out += macro(P + 'KindTsUnknownProved', sum(proved_by(r, 'kind2-ts') for r in unknown_runs))
            out += macro(P + 'ProvedRuns', sum(r['outcome'] == 'PROVED' for r in rs)
                         + sum(answer(r) == 'PROVED' for r in unknown_runs))
            bad = [r['program'] for r in rs if r['outcome'] in ('PROVED', 'NOT PROVED')
                   and answer(r) not in ('UNKNOWN', r['outcome'])]
            if bad:
                raise SystemExit(f'Horn-clause verdicts contradict the synthesis outcome on {bad}')
        for route in ('kind2-ts', 'kind2'):
            # Kind2 rerun on the same programs (verify_chc.py --routes ... kind2-ts kind2).
            runs = [(r, r[route]) for r in rs if isinstance(r.get(route), dict)]
            if any(x['verdict'] in ('PROVED', 'NOT PROVED') and answer(r) not in ('UNKNOWN', x['verdict'])
                   for r, x in runs):
                raise SystemExit(f'Horn-clause and {route} verdicts contradict')
        out += macro(P + 'KindTsDecided', sum(r.get('kind2-ts', {}).get('verdict') in ('PROVED', 'NOT PROVED')
                                              for r in rs))
        times = [seconds(r) for r in rs if decided(r)]
        out += macro(P + 'Checked', len(rs))
        out += macro(P + 'Decided', sum(answer(r) != 'UNKNOWN' for r in rs))
        out += macro(P + 'Proved', sum(answer(r) == 'PROVED' for r in rs))
        out += macro(P + 'Median', f'{median(times):.1f}' if times else '--')
        out += macro(P + 'Max', f'{max(times):.1f}' if times else '--')
        for solver, S in CHC_SOLVERS:
            own = [r[solver] for r in rs if r.get(solver, {}).get('verdict') in ('PROVED', 'NOT PROVED')]
            out += macro(P + S + 'Decided', len(own))
            out += macro(P + S + 'Median', f"{median(x['seconds'] for x in own):.1f}" if own else '--')
            out += macro(P + S + 'Max', f"{max(x['seconds'] for x in own):.1f}" if own else '--')
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--sweep', type=Path, default=HERE / 'results/full-20261127')
    p.add_argument('--crasp-sweep', type=Path,
                   help='take the C-RASP learning records from this sweep instead of --sweep')
    p.add_argument('--synth', type=Path, nargs='+',
                   help='synthesis result directories (every *.jsonl in them) and/or .jsonl files')
    p.add_argument('--chc', type=Path, help='verify_chc.py output directory (learned.jsonl, synth.jsonl)')
    p.add_argument('--out', type=Path, default=HERE.parents[1] / 'paper')
    args = p.parse_args()
    rs = load(args.sweep)
    if args.crasp_sweep:
        rs = [r for r in rs if r['learner'] != 'crasp'] + [r for r in load(args.crasp_sweep) if r['learner'] == 'crasp']
    learned = [r for r in rs if r['learner'] != 'rpni']
    with_ref = [r for r in learned if verdict(r) is not None]
    fit_ref = [r for r in with_ref if fits(r)]
    fit_proved = [r for r in fit_ref if verdict(r) == 'PROVED']
    fit_refuted = [r for r in fit_ref if verdict(r) == 'NOT PROVED']
    fit_unknown = [r for r in fit_ref if verdict(r) == 'UNKNOWN']
    high_refuted = [r for r in fit_refuted if (test_acc(r) or 0) >= 0.99]
    langs = {(r['suite'], r['language']) for r in rs}
    times = [v['seconds'] for r in with_ref for v in [r['verify']] if v.get('seconds') is not None]
    times_b = [r['verify']['seconds'] for r in with_ref if r['learner'] == 'brasp' and r['verify'].get('seconds')]
    times_c = [r['verify']['seconds'] for r in with_ref if r['learner'] == 'crasp' and r['verify'].get('seconds')
               and verdict(r) != 'UNKNOWN']
    rpni = [r for r in rs if r['learner'] == 'rpni']
    rpni_ref = [r for r in rpni if verdict(r) is not None]
    def rel(d):
        d = d.resolve()
        return d.relative_to(HERE) if d.is_relative_to(HERE) else d
    sources = [f'--sweep {rel(args.sweep)}'] + ([f'--crasp-sweep {rel(args.crasp_sweep)}'] if args.crasp_sweep else []) \
        + ([f'--synth ' + ' '.join(str(rel(d)) for d in args.synth)] if args.synth else []) \
        + ([f'--chc {rel(args.chc)}'] if args.chc else [])
    out = '% Generated by benchmarks/learning/summarize_paper.py ' + ' '.join(sources) + '\n'
    out += macro('LearnRuns', num(len(rs)))
    out += macro('LearnLanguages', len(langs))
    out += macro('LearnRunsRasp', num(len(learned)))
    out += macro('LearnFitsRasp', num(sum(fits(r) for r in learned)))
    out += macro('LearnWithRef', num(len(with_ref)))
    out += macro('LearnFitWithRef', num(len(fit_ref)))
    out += macro('LearnFitProved', num(len(fit_proved)))
    out += macro('LearnFitRefuted', num(len(fit_refuted)))
    out += macro('LearnFitUnknown', num(len(fit_unknown)))
    out += macro('LearnFitRefutedHighAcc', num(len(high_refuted)))
    out += macro('LearnVerifyMaxBrasp', f'{max(times_b):.1f}')
    out += macro('LearnVerifyMaxCrasp', f'{max(times_c):.1f}')
    out += macro('LearnVerifyMedian', f'{median(times):.1f}')
    out += macro('LearnRpniRuns', len(rpni))
    out += macro('LearnRpniWithRef', len(rpni_ref))
    out += macro('LearnRpniProved', sum(verdict(r) == 'PROVED' for r in rpni_ref))
    for cls, name in (('sf', 'Sf'), ('reg', 'Reg'), ('nonreg', 'Nonreg')):
        g = [r for r in rpni if r['class'] == cls]
        gref = [r for r in g if verdict(r) is not None]
        out += macro(f'Rpni{name}Runs', len(g))
        out += macro(f'Rpni{name}Ref', len(gref))
        out += macro(f'Rpni{name}Proved', sum(verdict(r) == 'PROVED' for r in gref))
        out += macro(f'Rpni{name}Acc', f"{mean(test_acc(r) for r in g if test_acc(r) is not None):.2f}")
        out += macro(f'Rpni{name}Perfect', sum(1 for r in g if (test_acc(r) or 0) >= 0.9995))
    sf = [r for r in learned if r['learner'] == 'brasp' and r['class'] != 'sf']
    out += macro('LearnBraspNonSfFits', sum(fits(r) for r in sf))
    out += macro('LearnBraspNonSfRuns', len(sf))

    rows = []
    for learner, label in LEARNERS:
        for cls, cname in CLASSES:
            g = [r for r in rs if r['learner'] == learner and r['class'] == cls]
            if not g:
                continue
            gref = [r for r in g if verdict(r) is not None]
            fitted = [r for r in gref if fits(r)]
            accs = [test_acc(r) for r in g if test_acc(r) is not None]
            rows.append(f'{label} & {cname} & {len(g)} & {sum(fits(r) for r in g)} & {len(gref)} & '
                        f'{sum(verdict(r) == "PROVED" for r in gref)} & '
                        f'{sum(verdict(r) == "NOT PROVED" for r in fitted)} & '
                        f'{sum(verdict(r) == "UNKNOWN" for r in gref)} & {mean(accs):.3f}\\\\')
    table = ('% Generated by benchmarks/learning/summarize_paper.py\n'
             '\\begin{tabular}{@{}llrrrrrrr@{}}\\toprule\n'
             'Learner & Language class & Runs & Fit & Ref. & PROVED & Fit, refuted & UNKN. & Test acc.\\\\\\midrule\n'
             + '\n'.join(rows) + '\n\\bottomrule\n\\end{tabular}\n')
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'learning-table.tex').write_text(table)

    synth_files = [f for d in args.synth or [] for f in (sorted(d.glob('*.jsonl')) if d.is_dir() else [d])]
    if synth_files:
        syn = [json.loads(l) for f in synth_files for l in f.read_text().splitlines() if l.strip()]
        by = {}
        for r in syn:
            by.setdefault(r['learner'], []).append(r)
        srows = []
        for learner, label in LEARNERS[:2]:
            g = by.get(learner, [])
            if not g:
                continue
            first_proved = sum(1 for r in g if r['first_round'] and r['first_round'].get('verify') == 'PROVED')
            proved = [r for r in g if r['outcome'] == 'PROVED']
            srows.append(f'{label} & {len(g)} & {first_proved} & {len(proved)} & '
                         f'{sum(r["outcome"] == "NOT PROVED" for r in g)} & '
                         f'{sum(r["outcome"] == "UNKNOWN" for r in g)} & '
                         f'{sum(r["outcome"] == "timeout" for r in g)} & '
                         f'{max((r["rounds"] for r in proved), default=0)} & '
                         f'{median([r["seconds"] for r in proved]) if proved else 0:.0f}\\\\')
            P = 'SynthB' if learner == 'brasp' else 'SynthC'
            out += macro(P + 'Runs', len(g))
            out += macro(P + 'Languages', len({r['language'] for r in g}))
            out += macro(P + 'Proved', len(proved))
            out += macro(P + 'FirstProved', first_proved)
            out += macro(P + 'Refined', sum(1 for r in proved if r['rounds'] > 1))
            out += macro(P + 'MaxRounds', max((r['rounds'] for r in proved), default=0))
            out += macro(P + 'MaxAdded', max((len(set(r['counterexamples'])) for r in proved), default=0))
            out += macro(P + 'MedianSeconds', f"{median([r['seconds'] for r in proved]) if proved else 0:.0f}")
            out += macro(P + 'MaxSeconds', f"{max((r['seconds'] for r in proved), default=0):.0f}")
            out += macro(P + 'Unknown', sum(r['outcome'] == 'UNKNOWN' for r in g))
            out += macro(P + 'Refuted', sum(r['outcome'] == 'NOT PROVED' for r in g))
            out += macro(P + 'Timeout', sum(r['outcome'] == 'timeout' for r in g))
            out += macro(P + 'OverTenMinutes', sum(1 for r in g if r['outcome'] != 'timeout' and r['seconds'] > 600))
        (args.out / 'synth-table.tex').write_text(
            '% Generated by benchmarks/learning/summarize_paper.py\n'
            '\\begin{tabular}{@{}lrrrrrrrr@{}}\\toprule\n'
            'Learner & Runs & PROVED, round 1 & PROVED & Refuted & UNKN. & Timeout & Max rounds & Median time (s)\\\\\\midrule\n'
            + '\n'.join(srows) + '\n\\bottomrule\n\\end{tabular}\n')
        allp = [r for r in syn if r['outcome'] == 'PROVED']
        out += macro('SynthRuns', len(syn))
        out += macro('SynthProved', len(allp))
    else:  # synthesis results not yet available
        for name in ('SynthRuns', 'SynthProved', 'SynthFirstProved', 'SynthMaxRounds'):
            out += macro(name, '\\textbf{??}')
        (args.out / 'synth-table.tex').write_text('\\textbf{(synthesis runs pending)}\n')
    if args.chc:
        out += chc_macros(args.chc)
    (args.out / 'learning-numbers.tex').write_text(out)
    print(out + table)


if __name__ == '__main__':
    main()
