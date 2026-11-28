#!/usr/bin/env python3
"""Check that every reference program in a suite manifest scores 100% on every
split of its language (C-RASP is scored without the empty word, which it
rejects by definition). A reference that fails is not a valid oracle for
learn-then-verify, so this runs before any benchmark that uses one.

  python3 benchmarks/learning/check_references.py                       # classic suite
  python3 benchmarks/learning/check_references.py --data benchmarks/learning/flare
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from run_flare import subset  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--data', type=Path, default=HERE / 'classic')
    args = p.parse_args()
    manifest = json.loads((args.data / 'manifest.json').read_text())
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        for lang, entry in sorted(manifest['languages'].items()):
            for learner, ref in sorted(entry.get('reference', {}).items()):
                results = []
                for split, info in entry['splits'].items():
                    scored = Path(tmp) / f'{lang}.{learner}.{split}.csv'
                    subset(args.data / lang / info['file'], scored, 0, learner == 'crasp')
                    proc = subprocess.run([str(ROOT / 'rasp'), learner, 'score', str(ROOT / ref), str(scored), '--json'],
                                          capture_output=True, text=True)
                    if proc.returncode:
                        results.append((split, None, proc.stderr.strip().splitlines()[-1:]))
                    else:
                        results.append((split, json.loads(proc.stdout)['accuracy'], None))
                ok = all(acc == 1.0 for _, acc, _ in results)
                failures += not ok
                detail = ' '.join(f'{s}={a:.4f}' if a is not None else f'{s}=ERROR {e}' for s, a, e in results)
                print(f"{'ok  ' if ok else 'FAIL'} {lang:16} {learner}  {detail}", flush=True)
    print(f'{failures} failing reference(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
