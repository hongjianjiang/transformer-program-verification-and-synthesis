#!/usr/bin/env python3
"""Write the reference B-RASP and C-RASP programs to programs/{brasp,crasp}/.

    python3 benchmarks/literature/make_programs.py

Programs are hand-written here (parameterized families are generated from
templates). Each is validated against the ground-truth predicate in
languages.py by check.py; a program that is written here but fails check.py
is a bug, not a benchmark. A missing program means "no reference yet", not
"not expressible".
"""

from __future__ import annotations

from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

BRASP: dict[str, str] = {}
CRASP: dict[str, str] = {}

# --- B-RASP -------------------------------------------------------------------
# Attention is strict-past; position 0 is BOS; acceptance is read at the last
# position. Idioms: prev_x = rightmost(true, is_x@j) (previous symbol is x);
# seen_x = rightmost(is_x@j, true) (an x occurs strictly before).

FIRST = """is_bos = bos
seen_symbol = rightmost(!is_bos@j, true)
at_first = !is_bos & !seen_symbol"""


def symbols(alphabet: str, prev: bool = True) -> str:
    lines = [f'is_{s} = symbol {s}' for s in alphabet]
    if prev:
        lines += [f'prev_{s} = rightmost(true, is_{s}@j)' for s in alphabet]
    return '\n'.join(lines)


def brasp(name: str, comment: str, alphabet: str, body: str, output: str = 'accept') -> None:
    BRASP[name] = f"# {comment}\nalphabet {' '.join(alphabet)}\n\n{body.strip()}\n\noutput {output}\n"


brasp('tomita-1', 'Tomita 1: 1* (a = 0, b = 1)', 'ab', """
is_a = symbol a
seen_a = rightmost(is_a@j, true)
accept = !is_a & !seen_a""")

brasp('tomita-2', 'Tomita 2: (10)* (a = 0, b = 1): starts with b, alternates, ends with a', 'ab', f"""
{FIRST}
{symbols('ab')}
bad = (at_first & is_a) | (is_a & prev_a) | (is_b & prev_b)
seen_bad = rightmost(bad@j, true)
accept = is_a & !bad & !seen_bad""")

brasp('tomita-4', 'Tomita 4: no 000 factor (a = 0, b = 1)', 'ab', """
is_a = symbol a
prev_a = rightmost(true, is_a@j)
prev2_a = rightmost(true, prev_a@j)
triple = is_a & prev_a & prev2_a
seen_triple = rightmost(triple@j, true)
accept = !triple & !seen_triple""")

brasp('tomita-7', 'Tomita 7: 0*1*0*1* (a = 0, b = 1) = at most one ba factor', 'ab', """
is_a = symbol a
is_b = symbol b
prev_b = rightmost(true, is_b@j)
descent = is_a & prev_b
earlier_descent = rightmost(descent@j, true)
second_descent = descent & earlier_descent
seen_second = rightmost(second_descent@j, true)
accept = !second_descent & !seen_second""")

brasp('dyck1-depth-1', 'D_1 = (ab)*: starts with a, alternates, ends with b', 'ab', f"""
{FIRST}
{symbols('ab')}
bad = (at_first & is_b) | (is_a & prev_a) | (is_b & prev_b)
seen_bad = rightmost(bad@j, true)
accept = is_b & !bad & !seen_bad""")

brasp('abcde-plus', 'aa*bb*cc*dd*ee* (Bhattamishra et al. 2020)', 'abcde', f"""
{FIRST}
{symbols('abcde')}
bad_a = is_a & !at_first & !prev_a
bad_b = is_b & !prev_a & !prev_b
bad_c = is_c & !prev_b & !prev_c
bad_d = is_d & !prev_c & !prev_d
bad_e = is_e & !prev_d & !prev_e
bad = (at_first & !is_a) | bad_a | bad_b | bad_c | bad_d | bad_e
seen_bad = rightmost(bad@j, true)
accept = is_e & !bad & !seen_bad""")

brasp('abd-bc', '{a,b}* d {b,c}* (Bhattamishra et al. 2020)', 'abcd', """
is_a = symbol a
is_c = symbol c
is_d = symbol d
seen_d = rightmost(is_d@j, true)
bad = (is_d & seen_d) | (is_c & !seen_d) | (is_a & seen_d)
seen_bad = rightmost(bad@j, true)
accept = (is_d | seen_d) & !bad & !seen_bad""")

brasp('ends-ac-star', '{a,b,c}* a c*: the last non-c symbol exists and is a', 'abc', """
is_bos = bos
is_a = symbol a
is_c = symbol c
last_non_c_is_a = rightmost(!is_c@j & !is_bos@j, is_a@j)
accept = is_a | (is_c & last_non_c_is_a)""")

brasp('dwyer-absence', 'Dwyer absence, global: G !p', 'npq', """
is_p = symbol p
seen_p = rightmost(is_p@j, true)
accept = !is_p & !seen_p""")

brasp('dwyer-existence', 'Dwyer existence, global: F p', 'npq', """
is_p = symbol p
seen_p = rightmost(is_p@j, true)
accept = is_p | seen_p""")

brasp('dwyer-universality', 'Dwyer universality, global: G p', 'npq', """
is_bos = bos
is_p = symbol p
seen_other = rightmost(!is_p@j & !is_bos@j, true)
accept = is_p & !seen_other""")

brasp('dwyer-bounded-existence-2', 'Dwyer bounded existence, global: at most 2 occurrences of p', 'npq', """
is_p = symbol p
seen_p = rightmost(is_p@j, true)
two_before = rightmost(is_p@j, seen_p@j)
third = is_p & two_before
seen_third = rightmost(third@j, true)
accept = !third & !seen_third""")

brasp('dwyer-response', 'Dwyer response, global: G(p -> F q): the last p (if any) is followed by a q', 'npq', """
is_p = symbol p
is_q = symbol q
seen_p = rightmost(is_p@j, true)
last_pq_is_q = rightmost(is_p@j | is_q@j, is_q@j)
accept = is_q | (!is_p & (last_pq_is_q | !seen_p))""")

brasp('dwyer-precedence', 'Dwyer precedence, global: q precedes p (!p W q)', 'npq', """
is_p = symbol p
is_q = symbol q
seen_q = rightmost(is_q@j, true)
bad = is_p & !seen_q
seen_bad = rightmost(bad@j, true)
accept = !bad & !seen_bad""")

brasp('dwyer-absence-between', 'Dwyer absence, between q and r: no p inside a q ... r segment closed by r', 'npqr', """
is_p = symbol p
is_q = symbol q
is_r = symbol r
q_open = rightmost(is_q@j | is_r@j, is_q@j)
p_open = is_p & q_open
last_rp_is_p = rightmost(is_r@j | p_open@j, p_open@j)
violation = is_r & last_rp_is_p
seen_violation = rightmost(violation@j, true)
accept = !violation & !seen_violation""")

for pattern in ('ab', 'abc', 'abcd'):
    alphabet = 'abcd'[:max(3, len(pattern))]
    lines = [f'is_{s} = symbol {s}' for s in alphabet]
    lines += [f'seen_{pattern[0]} = rightmost(is_{pattern[0]}@j, true)']
    previous = f'seen_{pattern[0]}'
    for k, symbol in enumerate(pattern[1:], start=2):
        lines.append(f'stage{k} = is_{symbol} & {previous}')
        lines.append(f'seen_stage{k} = rightmost(stage{k}@j, true)')
        previous = f'seen_stage{k}'
    k = len(pattern)
    lines.append(f'accept = stage{k} | seen_stage{k}')
    brasp(f'subseq-{pattern}', f'Contains {pattern} as a subsequence', alphabet, '\n'.join(lines))

brasp('factor-aba', 'Contains aba as a factor', 'ab', """
is_a = symbol a
is_b = symbol b
prev_a = rightmost(true, is_a@j)
prev_b = rightmost(true, is_b@j)
prev2_a = rightmost(true, prev_a@j)
here = is_a & prev_b & prev2_a
seen_here = rightmost(here@j, true)
accept = here | seen_here""")

brasp('factor-abba', 'Contains abba as a factor', 'ab', """
is_a = symbol a
is_b = symbol b
prev_a = rightmost(true, is_a@j)
prev_b = rightmost(true, is_b@j)
prev2_a = rightmost(true, prev_a@j)
prev2_b = rightmost(true, prev_b@j)
prev3_a = rightmost(true, prev2_a@j)
here = is_a & prev_b & prev2_b & prev3_a
seen_here = rightmost(here@j, true)
accept = here | seen_here""")

# Existing, separately verified programs reused verbatim.
COPIED_BRASP = {'dyck1-depth-2': ROOT / 'brasp/examples/brasp/dyck/dyck_d2.brasp'}

# --- C-RASP -------------------------------------------------------------------
# `#P` counts positions <= i where P holds; `#<(k) P` is 1 if P holds at
# position i - k (exactly k back) and 0 otherwise. Acceptance is Out at the last position.


def crasp(name: str, comment: str, alphabet: str, body: str) -> None:
    # No comment line: the Scala evaluator accepts only // comments and the
    # Lark parser used for Kind2 verification only /* */ comments.
    CRASP[name] = f"ALPHABET: {' '.join(alphabet)}\n\n{body.strip()}\n"


PREV = '\n'.join(f'Prev{s.upper()} = 1 <= #<(1) {s}' for s in 'ab')

crasp('tomita-1', 'Tomita 1: 1* (a = 0, b = 1)', 'ab', 'Out = (#a = 0)')
crasp('tomita-2', 'Tomita 2: (10)* (a = 0, b = 1)', 'ab', f"""
{PREV}
First = (#(a | b) = 1)
Bad = (First & a) | (a & PrevA) | (b & PrevB)
Out = a & (#Bad = 0)""")
crasp('tomita-4', 'Tomita 4: no 000 factor (a = 0, b = 1)', 'ab', """
Triple = a & (#<(1) a = 1) & (#<(2) a = 1)
Out = (#Triple = 0)""")
crasp('tomita-7', 'Tomita 7: 0*1*0*1* = at most one ba factor', 'ab', f"""
{PREV}
Descent = a & PrevB
Out = (#Descent <= 1)""")


def dyck_crasp(bound):
    depth = '' if bound is None else f' | ({bound} < Bal)'
    return f"""
Ca = #a
Cb = #b
Bal = Ca - Cb
Viol = (Ca < Cb){depth}
Out = (Ca = Cb) & (#Viol = 0)"""


for k in (1, 2, 3, 4, 12):
    crasp(f'dyck1-depth-{k}', f'D_{k}: Dyck-1 with nesting depth at most {k}', 'ab', dyck_crasp(k))
crasp('dyck-1', 'Dyck-1: balanced brackets (a = open, b = close)', 'ab', dyck_crasp(None))
crasp('shuffle-2', 'Shuffle-2: (a,b) and (c,d) each balanced on their own', 'abcd', """
Ca = #a
Cb = #b
Cc = #c
Cd = #d
Viol = (Ca < Cb) | (Cc < Cd)
Out = (Ca = Cb) & (Cc = Cd) & (#Viol = 0)""")


def blocks_crasp(letters: str, equal: bool) -> str:
    lines = [f'C{s} = #{s}' for s in letters]
    for i, s in enumerate(letters[:-1]):
        later = ' + '.join(f'C{t}' for t in letters[i + 1:])
        lines.append(f'Late{s} = {s} & (1 <= {later})')
    bad = ' | '.join(f'Late{s}' for s in letters[:-1])
    lines.append(f'Bad = {bad}')
    present = ' & '.join(f'(1 <= C{s})' for s in letters)
    same = ' & '.join(f'(C{s} = C{t})' for s, t in zip(letters, letters[1:])) if equal else ''
    lines.append(f"Out = (#Bad = 0) & {present}" + (f' & {same}' if same else ''))
    return '\n'.join(lines)


crasp('abcde-plus', 'aa*bb*cc*dd*ee*', 'abcde', blocks_crasp('abcde', False))
crasp('anbn', 'a^n b^n, n >= 1', 'ab', blocks_crasp('ab', True))
crasp('anbncn', 'a^n b^n c^n, n >= 1', 'abc', blocks_crasp('abc', True))
crasp('anbncndn', 'a^n b^n c^n d^n, n >= 1', 'abcd', blocks_crasp('abcd', True))
crasp('abd-bc', '{a,b}* d {b,c}*', 'abcd', """
SeenD = 1 <= #d
Bad = (a & SeenD) | (c & !SeenD)
Out = (#d = 1) & (#Bad = 0)""")
crasp('aa-star', '(aa)*: `% m = r` holds at 0-based position index = r mod m', 'a', 'Out = %2 = 1')
crasp('aaaa-star', '(aaaa)*', 'a', 'Out = %4 = 3')
crasp('abab-star', '(abab)*: (ab)* with length divisible by 4', 'ab', f"""
{PREV}
First = (#(a | b) = 1)
Bad = (First & b) | (a & PrevA) | (b & PrevB)
Out = b & (#Bad = 0) & (%4 = 3)""")
crasp('dwyer-absence', 'Dwyer absence, global: G !p', 'npq', 'Out = (#p = 0)')
crasp('dwyer-existence', 'Dwyer existence, global: F p', 'npq', 'Out = (1 <= #p)')
crasp('dwyer-universality', 'Dwyer universality, global: G p', 'npq', 'Out = (#(!p) = 0)')
crasp('dwyer-bounded-existence-2', 'Dwyer bounded existence: at most 2 p', 'npq', 'Out = (#p <= 2)')
crasp('dwyer-precedence', 'Dwyer precedence: q precedes p (!p W q)', 'npq', """
Bad = p & (#q = 0)
Out = (#Bad = 0)""")
for pattern in ('ab', 'abc', 'abcd'):
    alphabet = 'abcd'[:max(3, len(pattern))]
    lines = [f'L1 = 1 <= #{pattern[0]}']
    for k, symbol in enumerate(pattern[1:], start=2):
        lines.append(f'Q{k} = {symbol} & L{k - 1}')
        lines.append(f'L{k} = 1 <= #Q{k}')
    lines.append(f'Out = L{len(pattern)}')
    crasp(f'subseq-{pattern}', f'Contains {pattern} as a subsequence', alphabet, '\n'.join(lines))
crasp('factor-aba', 'Contains aba as a factor', 'ab', """
Here = a & (#<(1) b = 1) & (#<(2) a = 1)
Out = (1 <= #Here)""")
crasp('factor-abba', 'Contains abba as a factor', 'ab', """
Here = a & (#<(1) b = 1) & (#<(2) b = 1) & (#<(3) a = 1)
Out = (1 <= #Here)""")


def main() -> int:
    for language, programs, suffix in (('brasp', BRASP, '.brasp'), ('crasp', CRASP, '.crasp')):
        folder = HERE / 'programs' / language
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in programs.items():
            (folder / f'{name}{suffix}').write_text(text)
    for name, source in COPIED_BRASP.items():
        shutil.copyfile(source, HERE / 'programs/brasp' / f'{name}.brasp')
    print(f'wrote {len(BRASP) + len(COPIED_BRASP)} B-RASP and {len(CRASP)} C-RASP programs')
    return 0


if __name__ == '__main__':
    sys.exit(main())
