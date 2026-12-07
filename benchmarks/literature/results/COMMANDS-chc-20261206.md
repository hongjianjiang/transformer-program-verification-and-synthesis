# CHC verification of the 7 Kind2-UNKNOWN literature C-RASP programs (2026-12-06)

Input: rows of `benchmarks/literature/results/learning-20261203.jsonl` with
`learner == "crasp"` and `verify == "UNKNOWN"` (7 rows: dyck-1 s1-3,
dyck1-depth-12 s1-3, dyck1-depth-2 s3). Reference: `benchmarks/literature/programs/crasp/<language>.crasp`.

For each pair and each route R in chc, eldarica, z3, run separately (one at a time, from the repo root):

    caffeinate -i python3 cli/rasp.py crasp verify equivalent <reference> <program> --route R --timeout 300

- chc: Eldarica and Z3 (Spacer) in parallel, first answer wins; eldarica / z3: that solver only.
- Exit code 0 = PROVED, 2 = NOT PROVED (counterexample on stderr), 3 = UNKNOWN.
- `seconds` is the wall-clock time of the whole command (includes translation;
  so a 300 s solver timeout shows up as about 301 s).
- Machine: macOS laptop with 8 cores; idle background daemons (mds_stores, mediaanalysisd) were running.
- The run was interrupted after 5 programs (the Mac slept) and resumed for the last 2,
  appending to the same files. Results are not affected.

Outputs: `chc-20261206.jsonl` (one line per program), `chc-20261206.log` (full stdout/stderr per command).

Counterexample check: each counterexample word (spaces removed) was evaluated with
`python3 cli/rasp.py crasp eval <file> <word>` on the reference and on the learned program, and
checked against `accepts` in `benchmarks/literature/languages.py`. In every case the
reference rejects it, the learned program accepts it, and the ground truth rejects it
(depth 13 > 12).

Driver script (not committed):

```python
import json, subprocess, time, re, sys
root='/Users/alexander/work/cav27'
rows=[json.loads(l) for l in open(f'{root}/benchmarks/literature/results/learning-20261203.jsonl')]
rows=[r for r in rows if r.get('learner')=='crasp' and r.get('verify')=='UNKNOWN']
rows.sort(key=lambda r:(r['language'],r['seed']))
done={(json.loads(l)['language'],json.loads(l)['seed']) for l in open(f'{root}/benchmarks/literature/results/chc-20261206.jsonl')}
rows=[r for r in rows if (r['language'],r['seed']) not in done]
out=open(f'{root}/benchmarks/literature/results/chc-20261206.jsonl','a')
logf=open(f'{root}/benchmarks/literature/results/chc-20261206.log','a')
V={0:'PROVED',2:'NOT PROVED',3:'UNKNOWN'}
for r in rows:
    ref=f"benchmarks/literature/programs/crasp/{r['language']}.crasp"
    rec={'language':r['language'],'seed':r['seed'],'program':r['program'],'reference':ref,'kind2':r['verify']}
    for route in ('chc','eldarica','z3'):
        cmd=['caffeinate','-i','python3','cli/rasp.py','crasp','verify','equivalent',ref,r['program'],'--route',route,'--timeout','300']
        t=time.time(); p=subprocess.run(cmd,cwd=root,capture_output=True,text=True); dt=round(time.time()-t,2)
        m=re.search(r'counterexample:\s*(.*)',p.stderr+'\n'+p.stdout)
        rec[route]={'verdict':V.get(p.returncode,f'ERROR(exit {p.returncode})'),'exit':p.returncode,'seconds':dt,'counterexample':m.group(1).strip() if m else None}
        logf.write(f"=== {r['language']} s{r['seed']} {route} exit={p.returncode} {dt}s\n$ {' '.join(cmd)}\n--stdout--\n{p.stdout}--stderr--\n{p.stderr}\n"); logf.flush()
        print(r['language'],r['seed'],route,rec[route],flush=True)
    out.write(json.dumps(rec)+'\n'); out.flush()
```
