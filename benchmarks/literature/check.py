#!/usr/bin/env python3
"""Validate every reference program against its ground-truth predicate.

    python3 benchmarks/literature/check.py            # all programs
    python3 benchmarks/literature/check.py tomita-4   # one language

Scores each program in programs/{brasp,crasp}/ with `rasp <lang> score` on
the union of the language's exhaustive, train and test splits (run
generate.py first) and requires 100% accuracy. This is sample-based
evidence over every short word plus balanced long words up to the test
length, not a proof; prove equivalence between two programs with
`rasp ... verify equivalent`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from languages import BY_NAME  # noqa: E402

HERE = Path(__file__).resolve().parent
RASP = HERE.parents[1] / 'rasp'
SPLITS = ('exhaustive', 'train', 'test')


def score(language: str, program: Path, data: Path) -> dict:
    result = subprocess.run([str(RASP), language, 'score', str(program), str(data), '--json'],
                            capture_output=True, text=True)
    if result.returncode != 0:
        tail = (result.stderr.strip().splitlines() or ['(no output)'])[-1]
        return {'error': tail}
    return json.loads(result.stdout)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('languages', nargs='*')
    parser.add_argument('--data', type=Path, default=HERE / 'data')
    args = parser.parse_args(argv)
    failures = 0
    for language, suffix in (('brasp', '.brasp'), ('crasp', '.crasp')):
        for program in sorted((HERE / 'programs' / language).glob(f'*{suffix}')):
            name = program.stem
            if args.languages and name not in args.languages:
                continue
            if name not in BY_NAME:
                print(f'{language} {name:28} SKIP (not in catalog)')
                continue
            missing = [s for s in SPLITS if not (args.data / name / f'{s}.csv').is_file()]
            if missing:
                print(f'{language} {name:28} SKIP (run generate.py; missing {", ".join(missing)})')
                continue
            with tempfile.NamedTemporaryFile('w', suffix='.csv', delete=False) as union:
                for split in SPLITS:
                    union.write((args.data / name / f'{split}.csv').read_text())
            summary = score(language, program, Path(union.name))
            Path(union.name).unlink()
            if 'error' in summary:
                failures += 1
                print(f"{language} {name:28} ERROR {summary['error']}")
            elif summary['accuracy'] < 1.0:
                failures += 1
                print(f"{language} {name:28} FAIL  {summary['correct']}/{summary['words']} "
                      f"(fp {summary['false_positives']}, fn {summary['false_negatives']})")
            else:
                print(f"{language} {name:28} ok    {summary['words']} words")
    print('all reference programs agree with the ground truth' if not failures else f'{failures} failing program(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
