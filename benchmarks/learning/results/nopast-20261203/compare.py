import glob, json, statistics, sys
from collections import defaultdict
sys.path.insert(0, 'crasp/rasp-translation')
from rasptranslation.rasp.parsers import parse_crasp
from rasptranslation.transformer import compile_crasp, CompileError
B = 'benchmarks/learning/results/'
def load(files):
    out = {}
    for f in files:
        for line in open(f):
            if line.strip():
                r = json.loads(line)
                if r['learner'] == 'crasp':
                    out[(r['language'], r['seed'])] = r
    return out
base = load([B + 'full-20261127/flare.jsonl', B + 'full-20261127/classic.jsonl'])
new = load(sorted(glob.glob(B + 'nopast-20261203/*.w*.jsonl')))
def recursive(r):
    p = r.get('program')
    if not p:
        return None
    try:
        compile_crasp(parse_crasp(open(p).read()))
        return False
    except CompileError as e:
        return 'earlier position' in str(e)
def acc(r):
    t = r.get('test') or {}
    return t.get('accuracy')
def verdict(r):
    v = r.get('verify')
    return v.get('verdict') if isinstance(v, dict) else v
langs = sorted({k[0] for k in new})
print(f'{len(new)} new records, {len(base)} baseline records')
print('language | base fits | new fits | base rec | new rec | base test med | new test med | base verify | new verify')
tot = defaultdict(int)
for lang in langs:
    seeds = sorted(s for (l, s) in new if l == lang)
    b = [base[(lang, s)] for s in seeds if (lang, s) in base]
    n = [new[(lang, s)] for s in seeds]
    bf = sum(r['learn_status'] == 'fits' for r in b); nf = sum(r['learn_status'] == 'fits' for r in n)
    br = sum(recursive(r) is True for r in b); nr = sum(recursive(r) is True for r in n)
    med = lambda rs: round(statistics.median([acc(r) for r in rs if acc(r) is not None]), 3) if any(acc(r) is not None for r in rs) else '-'
    vb = ','.join(str(verdict(r)) for r in b if verdict(r)); vn = ','.join(str(verdict(r)) for r in n if verdict(r))
    print(f'{lang} | {bf}/{len(b)} | {nf}/{len(n)} | {br} | {nr} | {med(b)} | {med(n)} | {vb or "-"} | {vn or "-"}')
    for k, v in (('bf', bf), ('nf', nf), ('br', br), ('nr', nr), ('runs', len(n))):
        tot[k] += v
    tot['bproved'] += sum(verdict(r) == 'PROVED' for r in b); tot['nproved'] += sum(verdict(r) == 'PROVED' for r in n)
print('TOTAL', dict(tot))
print('Per-run, where the baseline program was recursive (lang seed: base status/test -> new status/test):')
for (lang, s), r in sorted(new.items()):
    b = base.get((lang, s))
    if b and recursive(b):
        print(f'  {lang} s{s}: {b["learn_status"]}/{acc(b)} {verdict(b)} -> {r["learn_status"]}/{acc(r)} {verdict(r)}')
