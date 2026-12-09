"""Shared command line for the two independent Scala projects."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = ('brasp', 'crasp')
CIRCUIT_ROUTES = ('direct-support', 'direct-realizable', 'one-variable', 'one-variable-shared',
                  'one-variable-realizable')
LTLF_ROUTES = ('aalta', 'lydia', 'lisa', 'black')
NUSMV_ROUTES = ('nusmv-bdd', 'nusmv-bmc')
NUSMV_CIRCUIT_ROUTES = ('nusmv-circuit-bdd', 'nusmv-circuit-kind')
BRASP_ROUTES = ('circuit', *CIRCUIT_ROUTES, *LTLF_ROUTES, *NUSMV_ROUTES, *NUSMV_CIRCUIT_ROUTES)
CRASP_ROUTES = ('kind2', 'kind2-ts', 'chc', 'eldarica', 'z3')
CRASP_ROUTE_HELP = ('kind2 (default): Lustre -> Kind2; kind2-ts: the Horn-clause transition system as one '
                    'Lustre node -> Kind2; chc: Horn clauses -> Eldarica and Z3 (Spacer) in '
                    'parallel, first answer wins; eldarica / z3: Horn clauses -> that solver only')
# brasp.synthesis.VerificationModel exit code: the bad language contains the empty word.
EMPTY_WORD_COUNTEREXAMPLE = 2


def absolute(value):
    return str(Path(value).expanduser().resolve())


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError('must be nonnegative')
    return number


def positive(value):
    number = nonnegative(value)
    if number == 0:
        raise argparse.ArgumentTypeError('must be positive')
    return number


def parser():
    p = argparse.ArgumentParser(prog='rasp', description='B-RASP and C-RASP learning and verification')
    commands = p.add_subparsers(dest='action', required=True)
    for name in ('build', 'test'):
        cmd = commands.add_parser(name, help=f'{name} one or both Scala projects')
        cmd.add_argument('language', choices=(*LANGUAGES, 'all'), default='all', nargs='?')
    for language in LANGUAGES:
        lang = commands.add_parser(language, help=f'{language.upper()} tools')
        actions = lang.add_subparsers(dest='operation', required=True)
        learn = actions.add_parser('learn', help='learn from +,word / -,word samples')
        learn.add_argument('--data', required=True, type=absolute)
        learn.add_argument('--alphabet', required=True, help='comma-separated symbols')
        learn.add_argument('--out', required=True, type=absolute)
        learn.add_argument('--seed', type=int, default=0)
        learn.add_argument('--iters', type=nonnegative, default=20000)
        learn.add_argument('--restarts', type=positive, default=4)
        if language == 'brasp':
            learn.add_argument('--slots', type=positive, default=6)
            learn.add_argument('--depth', type=nonnegative, default=2)
            learn.add_argument('--tokens', action='store_true')
            learn.add_argument('--threads', type=positive, default=1,
                               help='parallel sample scoring (default 1; the result does not depend on it)')
            learn.add_argument('--balanced', action=argparse.BooleanOptionalAction, default=True,
                               help='weight errors by class size during search (default: on)')
        else:
            learn.add_argument('--bools', type=nonnegative, default=4, help='auxiliary Boolean rules, excluding Out')
            learn.add_argument('--counts', type=nonnegative, default=3)
            learn.add_argument('--allow-past-recursion', action='store_true',
                               help='allow rules that depend on themselves at an earlier position through #<; '
                                    'such programs have no fixed-depth transformer')
        synth = actions.add_parser('synthesize', help='learn, verify against a reference, add the '
                                   'counterexample to the data, and repeat until PROVED')
        synth.add_argument('--data', required=True, type=absolute, help='initial +,word / -,word samples')
        synth.add_argument('--alphabet', required=True, help='comma-separated single-character symbols')
        synth.add_argument('--reference', required=True, type=absolute, help='program defining the target language')
        synth.add_argument('--out', required=True, type=absolute, help='final learned program')
        synth.add_argument('--rounds', type=positive, default=10, help='maximum learn-verify rounds (default 10)')
        synth.add_argument('--log', type=absolute, help='write one JSON line per round to this file')
        synth.add_argument('--seed', type=int, default=0)
        synth.add_argument('--iters', type=nonnegative, default=20000)
        synth.add_argument('--restarts', type=positive, default=4)
        synth.add_argument('--timeout', type=positive, default=120, help='seconds per verification call')
        synth.add_argument('--unknown-retries', type=nonnegative, default=2,
                           help='after an UNKNOWN verification, learn again with the next seed at most this '
                                'many times before giving up (default 2; 0 stops at the first UNKNOWN)')
        synth.add_argument('--no-counterexamples', action='store_true',
                           help='ablation: never add a counterexample to the samples, so that every round '
                                'only changes the seed (reseed-only baseline for the synthesis loop)')
        if language == 'brasp':
            synth.add_argument('--slots', type=positive, default=6)
            synth.add_argument('--depth', type=nonnegative, default=2)
            synth.add_argument('--balanced', action=argparse.BooleanOptionalAction, default=True)
            synth.add_argument('--threads', type=positive, default=1)
            synth.add_argument('--nonempty', action='store_true', help='ignore the empty word when verifying')
        else:
            synth.add_argument('--bools', type=nonnegative, default=4)
            synth.add_argument('--counts', type=nonnegative, default=3)
            synth.add_argument('--route', choices=CRASP_ROUTES, default='kind2', help=CRASP_ROUTE_HELP)
            synth.add_argument('--allow-past-recursion', action='store_true',
                               help='allow rules that depend on themselves at an earlier position through #<; '
                                    'such programs have no fixed-depth transformer')
        evaluate = actions.add_parser('eval', help='evaluate a concrete word')
        evaluate.add_argument('input', type=absolute)
        evaluate.add_argument('word', help='quote the empty word as ""')
        score = actions.add_parser('score', help='accuracy of a program on a +,word / -,word dataset')
        score.add_argument('input', type=absolute)
        score.add_argument('data', type=absolute)
        score.add_argument('--json', action='store_true', help='print a JSON summary instead of text')
        translate = actions.add_parser('translate', help='translate to LTL (B-RASP) or Lustre (C-RASP)')
        translate.add_argument('input', type=absolute)
        if language == 'crasp':
            compile_ = actions.add_parser('compile', help='compile to softmax-transformer weights (Yang and Chiang '
                                          'construction) and check them against the evaluator')
            compile_.add_argument('input', type=absolute)
            compile_.add_argument('--out', type=absolute, help='write the weights to this .npz file')
            compile_.add_argument('--output-rule', default='Out')
            compile_.add_argument('--check-length', type=nonnegative, default=8,
                                  help='compare with the evaluator on every word up to this length (default 8)')
            compile_.add_argument('--random-words', type=nonnegative, default=50,
                                  help='also compare on this many random longer words (default 50)')
            compile_.add_argument('--max-length', type=positive, default=300,
                                  help='maximum length of the random words (default 300)')
            compile_.add_argument('--seed', type=int, default=0)
        if language == 'crasp':
            for command in (evaluate, score, translate):
                command.add_argument('--output-rule', default='Out')
        verify = actions.add_parser('verify', help='verify a property using ABC or Kind2')
        relations = ['empty', 'equivalent', 'subset'] if language == 'brasp' else ['check', 'equivalent', 'subset', 'disjoint']
        verify.add_argument('relation', choices=relations)
        verify.add_argument('input', type=absolute, help='left-hand program')
        verify.add_argument('other', nargs='?', type=absolute, help='right-hand program for a binary relation')
        verify.add_argument('--timeout', type=positive, default=120, help='seconds, excluding automatic build')
        if language == 'brasp':
            local_abc = ROOT / 'abc/abc'
            verify.add_argument('--abc', default=os.environ.get('ABC_BIN', str(local_abc) if local_abc.is_file() else 'abc'),
                                help='ABC executable (default: ABC_BIN, workspace abc/abc, or PATH)')
            verify.add_argument('--nonempty', action='store_true',
                                help='compare nonempty words only (default: the empty word, accepted or '
                                     'rejected at BOS, is part of the language)')
            verify.add_argument('--route', choices=BRASP_ROUTES, default='circuit',
                                help='circuit (default): B-RASP -> 2LTL -> direct circuit -> ABC; '
                                     'direct-*/one-variable*: other circuit encodings -> ABC; '
                                     'aalta/lydia/lisa/black: one-variable LTLf -> LTLf solver; '
                                     'nusmv-bdd/nusmv-bmc: one-variable LTL -> NuSMV; '
                                     'nusmv-circuit-bdd/-kind: direct circuit -> NuSMV BDD / k-induction')
        else:
            verify.add_argument('--output-rule', default='Out')
            verify.add_argument('--other-output-rule', default='Out')
            verify.add_argument('--config', type=absolute, help='Kind2 TOML configuration')
            verify.add_argument('--kind2', help='Kind2 executable; overrides --config (default: KIND2_BIN, workspace kind2/bin/kind2, or PATH)')
            verify.add_argument('--route', choices=CRASP_ROUTES, default='kind2', help=CRASP_ROUTE_HELP)
            verify.add_argument('--eldarica', help='Eldarica executable (default: ELDARICA_BIN, workspace eldarica/eld, or PATH)')
            verify.add_argument('--z3', help='Z3 executable for the chc and z3 routes (default: Z3_BIN or PATH)')
    return p


def source_stamp(project):
    files = [project / 'build.sbt']
    for folder, suffixes in [('src/main', ('.scala', '.java')), ('project', ('.sbt', '.scala', '.properties'))]:
        files.extend(f for f in (project / folder).rglob('*')
                     if f.is_file() and f.suffix in suffixes and 'target' not in f.relative_to(project).parts)
    return [(str(f.relative_to(project)), f.stat().st_mtime_ns, f.stat().st_size) for f in sorted(files)]


def classpath(language, force=False):
    project = ROOT / language
    cache = project / 'target/rasp-cli-classpath.json'
    stamp = source_stamp(project)
    if not force and cache.exists():
        stored = json.loads(cache.read_text())
        if stored['stamp'] == json.loads(json.dumps(stamp)) and all(Path(x).exists() for x in stored['classpath'].split(os.pathsep)):
            return stored['classpath']
    result = subprocess.run(['sbt', '-batch', '-no-colors', 'compile', 'export Runtime / fullClasspath'],
                            cwd=project, stdout=subprocess.PIPE, stderr=sys.stderr, text=True)
    print(result.stdout, file=sys.stderr, end='')
    if result.returncode:
        raise RuntimeError(f'{language} build failed (exit {result.returncode})')
    lines = [line.strip().removeprefix('[info] ') for line in result.stdout.splitlines()]
    candidates = [line for line in lines if line.startswith('/') and
                  all(Path(x).exists() for x in line.split(os.pathsep))]
    if not candidates:
        raise RuntimeError('sbt did not return a runtime classpath')
    cp = candidates[-1]
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({'stamp': stamp, 'classpath': cp}))
    return cp


def descendants(pid):
    """Process ids of every descendant of pid (children first is not guaranteed)."""
    try:
        table = subprocess.run(['ps', '-A', '-o', 'pid=,ppid='], capture_output=True, text=True).stdout
    except OSError:
        return []
    children = {}
    for line in table.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0].isdigit() and fields[1].isdigit():
            children.setdefault(int(fields[1]), []).append(int(fields[0]))
    found, stack = [], [pid]
    while stack:
        for child in children.get(stack.pop(), []):
            found.append(child)
            stack.append(child)
    return found


def kill_tree(process):
    """Kill a child and everything it started.

    Kind2 runs SMT solvers and the baseline drivers run their solvers in
    sessions of their own, so killing only the child leaves them running.
    The children stay in this process's group (no new session here), so a
    caller that kills our group still reaches them."""
    for pid in [*descendants(process.pid), process.pid]:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def run_limited(command, timeout, input=None, capture=True, cwd=None):
    """subprocess.run with a time limit that also stops the child's descendants.

    Raises subprocess.TimeoutExpired like subprocess.run; on a timeout or an
    interrupt no process started by the command is left behind."""
    pipe = subprocess.PIPE if capture else None
    process = subprocess.Popen(command, cwd=cwd, text=True, stdout=pipe, stderr=pipe,
                               stdin=subprocess.PIPE if input is not None else None)
    try:
        out, err = process.communicate(input, timeout=timeout)
    except BaseException:
        kill_tree(process)
        process.communicate()
        raise
    return subprocess.CompletedProcess(command, process.returncode, out, err)


def java(language, main, args):
    return ['java', '-Xss16m', '-cp', classpath(language), main, *map(str, args)]


def learn_command(args):
    if args.action == 'brasp':
        options = []
        for name in ('data', 'alphabet', 'out', 'seed', 'iters', 'restarts', 'slots', 'depth'):
            options.extend(['--' + name, str(getattr(args, name))])
        if getattr(args, 'threads', 1) != 1:
            options.extend(['--threads', str(args.threads)])
        if args.tokens:
            options.append('--tokens')
        if not args.balanced:
            options.append('--no-balanced')
        return java('brasp', 'brasp.synthesis.RunSynthesis', options)
    return java('crasp', 'cli.DatasetLearning', [args.data, args.alphabet, args.out, args.seed,
                args.iters, args.restarts, args.bools, args.counts]
                + (['--allow-past-recursion'] if getattr(args, 'allow_past_recursion', False) else []))


def read_dataset(path):
    """Parse +,word / -,word lines (the learners' format) into (word, label)."""
    rows = []
    for number, raw in enumerate(Path(path).read_text().splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line[:2] not in ('+,', '-,'):
            raise ValueError(f'{path}:{number}: expected +,word or -,word')
        rows.append((line[2:].strip(), line[0] == '+'))
    return rows


def summarize_scores(rows, predictions):
    """Accuracy overall and per length bucket (powers of two)."""
    if len(rows) != len(predictions):
        raise RuntimeError(f'evaluator returned {len(predictions)} answers for {len(rows)} words')
    buckets = {}
    for (word, label), predicted in zip(rows, predictions):
        n = len(word)
        key = '0' if n == 0 else f'{1 << (n.bit_length() - 1)}-{(1 << n.bit_length()) - 1}'
        total, correct = buckets.get(key, (0, 0))
        buckets[key] = (total + 1, correct + (predicted == label))
    correct = sum(c for _, c in buckets.values())
    order = sorted(buckets, key=lambda k: int(k.split('-')[0]))
    return {'words': len(rows), 'correct': correct, 'accuracy': correct / len(rows) if rows else 1.0,
            'false_positives': sum(1 for (_, y), p in zip(rows, predictions) if p and not y),
            'false_negatives': sum(1 for (_, y), p in zip(rows, predictions) if y and not p),
            'by_length': {k: {'words': buckets[k][0], 'accuracy': buckets[k][1] / buckets[k][0]} for k in order}}


def score_dataset(args):
    rows = read_dataset(args.data)
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False) as handle:
        handle.write(''.join(word + '\n' for word, _ in rows))
        words_file = handle.name
    try:
        if args.action == 'brasp':
            command = java('brasp', 'brasp.synthesis.EvaluateWords', [args.input, words_file])
        else:
            command = java('crasp', 'cli.EvaluateWords', [args.input, args.output_rule, words_file])
        result = subprocess.run(command, cwd=ROOT / args.action, stdout=subprocess.PIPE, stderr=sys.stderr, text=True)
    finally:
        os.unlink(words_file)
    if result.returncode:
        raise RuntimeError(f'evaluator failed (exit {result.returncode})')
    answers = result.stdout.split()
    if any(a not in ('true', 'false') for a in answers):
        raise RuntimeError('evaluator printed something other than true/false')
    summary = summarize_scores(rows, [a == 'true' for a in answers])
    if args.json:
        print(json.dumps(summary))
    else:
        print(f"accuracy {summary['accuracy']:.4f} ({summary['correct']}/{summary['words']}), "
              f"FP {summary['false_positives']}, FN {summary['false_negatives']}")
        for key, bucket in summary['by_length'].items():
            print(f"  len {key:>9}: {bucket['accuracy']:.4f} ({bucket['words']})")
    return 0


def classify_abc(code, text):
    if code != 0:
        return 'UNKNOWN', 3
    # ABC can return exit 0 for command errors. Require an explicit PDR result.
    if re.search(r'\bProperty proved\b', text):
        return 'PROVED', 0
    if re.search(r'Output \d+ of miter .* was asserted|counter-example', text, re.I):
        return 'NOT PROVED', 2
    return 'UNKNOWN', 3


def brasp_jar():
    """Assembly jar used by the baseline scripts; rebuilt when any source is newer."""
    project = ROOT / 'brasp'
    jar = project / 'target/scala-3.5.1/brasp-verification.jar'
    newest = max(mtime for _, mtime, _ in source_stamp(project))
    if not jar.is_file() or jar.stat().st_mtime_ns < newest:
        if subprocess.run(['sbt', '-batch', '-no-colors', 'assembly'], cwd=project,
                          stdout=sys.stderr, stderr=sys.stderr).returncode:
            raise RuntimeError('brasp assembly failed')
    return jar


def run_abc(abc, directory, deadline):
    import time
    solved = run_limited([abc, '-c', 'read_aiger model.aig; scleanup; dc2; pdr; print_status; write_cex -n cex.txt'],
                         max(.001, deadline - time.monotonic()), cwd=directory)
    print(solved.stdout + solved.stderr, file=sys.stderr, end='')
    return classify_abc(solved.returncode, solved.stdout + solved.stderr)


def abc_witness(directory):
    """Decode ABC's counterexample (write_cex -n) into a word.

    The direct circuit has ceil(log2 |alphabet|) inputs that bit-blast the
    index of the current symbol (bit k = input k), one frame per position; the
    symbol table is in the AIGER comment section. The output is asserted at
    the last position, so the word has one symbol per frame. Inputs that ABC
    removed as irrelevant are absent and taken as 0. Returns a list of
    symbols, or None if there is no counterexample file."""
    cex = Path(directory) / 'cex.txt'
    if not cex.is_file():
        return None
    table = {}
    for line in (Path(directory) / 'model.aig').read_bytes().split(b'\nc\n', 1)[-1].decode('ascii', 'replace').splitlines():
        m = re.match(r"symbol = (\d+) represents input symbol '(.*)' ", line)
        if m:
            table[int(m.group(1))] = m.group(2)
    length, bits = None, {}
    for line in cex.read_text().splitlines():
        m = re.match(r'# COUNTEREXAMPLE LENGTH: (\d+)', line)
        if m:
            length = int(m.group(1))
        m = re.match(r'pi(\d+)@(\d+)=([01])', line)
        if m and m.group(3) == '1':
            bit, frame = int(m.group(1)), int(m.group(2))
            bits[frame] = bits.get(frame, 0) | (1 << bit)
    if length is None or not table:
        return None
    word = [table.get(bits.get(frame, 0)) for frame in range(length)]
    return None if None in word else word


def classify_baseline(record):
    status = record.get('status')
    if status == 'empty':
        return 'PROVED', 0
    if status == 'nonempty':
        return 'NOT PROVED', 2
    if status == 'error' or (status or '').startswith('export') or status is None:
        return 'ERROR', 1
    return 'UNKNOWN', 3


def run_baseline(args, bad, directory, deadline):
    """Run one of brasp/scripts' baseline drivers on the bad-language program."""
    import time
    remaining = max(1.0, deadline - time.monotonic())
    records = Path(directory) / 'records.jsonl'
    if args.route == 'aalta':
        script, extra = 'aalta_baseline.py', ['--witness']
    elif args.route in LTLF_ROUTES:
        script, extra = 'ltlf_solver_baseline.py', ['--solver', args.route]
    elif args.route in NUSMV_CIRCUIT_ROUTES:
        # Same direct circuit as the default route, checked by NuSMV instead of ABC.
        engine = args.route.removeprefix('nusmv-circuit-')
        out = Path(directory) / 'nusmv-circuit'
        records = out / engine / 'records.jsonl'
        script, extra = 'nusmv_circuit.py', ['--engine', engine, '--heap', '4g', '--out', str(out)]
    else:
        script, extra = 'nusmv_baseline.py', ['--engine', args.route.removeprefix('nusmv-')]
    command = [sys.executable, f'scripts/{script}', str(bad), *extra, '--jar', str(brasp_jar()),
               '--timeout', str(remaining)]
    if args.route not in NUSMV_CIRCUIT_ROUTES:
        command += ['--repetitions', '1', '--out', str(records)]
    solved = run_limited(command, remaining + 30, cwd=ROOT / 'brasp')
    print(solved.stdout + solved.stderr, file=sys.stderr, end='')
    lines = records.read_text().splitlines() if records.is_file() else []
    if not lines:
        return 'ERROR', 1
    record = json.loads(lines[-1])
    if record.get('witness') is not None:
        print('witness: ' + (' '.join(record['witness']) or '(empty word)'), file=sys.stderr)
    return classify_baseline(record)


def verify_brasp(args):
    import time
    deadline = time.monotonic() + args.timeout
    uses_abc = args.route == 'circuit' or args.route in CIRCUIT_ROUTES
    abc = shutil.which(args.abc) if uses_abc else None
    if uses_abc and not abc:
        raise RuntimeError('ABC not found; pass --abc /path/to/abc or set ABC_BIN')
    cp = classpath('brasp')
    # Every route decides the bad language over NONEMPTY words (acceptance at the
    # last ordinary position), while B-RASP evaluation also accepts or rejects the
    # empty word at BOS. VerificationModel decides the empty word in the same JVM
    # that compiles the model (exit code EMPTY_WORD_COUNTEREXAMPLE), so a
    # difference there is never reported as PROVED.
    with tempfile.TemporaryDirectory(prefix='rasp-verify-') as directory:
        # Relative fixed file name avoids embedding user paths in ABC's command language.
        model = str(Path(directory) / 'model.aig')
        if args.route == 'circuit':
            target = model
        else:
            # Alternative routes check emptiness of the bad-language program.
            target = str(Path(directory) / 'bad.brasp')
        compile_cmd = ['java', '-Xss16m', '-cp', cp, 'brasp.synthesis.VerificationModel',
                       args.relation, args.input, args.other or '-', target]
        if args.nonempty:
            compile_cmd.append('--nonempty')
        compiled = run_limited(compile_cmd, max(.001, deadline - time.monotonic()), capture=False)
        if compiled.returncode == EMPTY_WORD_COUNTEREXAMPLE:
            # Decided by the evaluator: no backend sees the empty word (see VerificationModel).
            args.witness = []
            print('counterexample: the empty word', file=sys.stderr)
            print('NOT PROVED')
            return 2
        if compiled.returncode:
            return 1
        if args.route in CIRCUIT_ROUTES:
            encoded = run_limited(['java', '-Xss16m', '-cp', cp, 'brasp.CircuitStudy', target, args.route, model],
                                  max(.001, deadline - time.monotonic()))
            print(encoded.stdout + encoded.stderr, file=sys.stderr, end='')
            if encoded.returncode:
                return 1
        if uses_abc:
            verdict, code = run_abc(abc, directory, deadline)
            if code == 2 and args.route == 'circuit':
                witness = abc_witness(directory)
                if witness is not None:
                    args.witness = witness
                    print('counterexample: ' + (' '.join(witness) or '(empty word)'), file=sys.stderr)
        else:
            verdict, code = run_baseline(args, target, directory, deadline)
        print(verdict)
        return code


def crasp_lustre(args):
    sys.path.insert(0, str(ROOT / 'crasp/rasp-translation'))
    try:
        from rasptranslation.api import crasp_to_lustre, compare_to_lustre, Comparison
    except ImportError as error:
        raise RuntimeError('C-RASP translation requires lark: python3 -m pip install "lark>=1.3.1"') from error
    if args.operation == 'translate' or args.relation == 'check':
        return crasp_to_lustre(Path(args.input), args.output_rule)
    comparison = {'equivalent': Comparison.EQUAL, 'subset': Comparison.SUBSET, 'disjoint': Comparison.DISJOINT}[args.relation]
    return compare_to_lustre(Path(args.input), args.output_rule, Path(args.other), args.other_output_rule, comparison)


def compile_crasp(args):
    """Compile a C-RASP program into a softmax transformer and check the
    transformer against the Scala evaluator, the reference semantics.

    Exit 0 when they agree on every checked word, 2 on a disagreement (the
    word is printed), 1 when the program is outside the compiled fragment."""
    import itertools
    import random
    sys.path.insert(0, str(ROOT / 'crasp/rasp-translation'))
    try:
        from rasptranslation.api import parse
        from rasptranslation.transformer import CompileError, compile_crasp as build
    except ImportError as error:
        raise RuntimeError(f'C-RASP compilation requires lark and numpy ({error})') from error
    program = parse(Path(args.input))
    try:
        model = build(program, args.output_rule)
    except CompileError as error:
        print(f'cannot compile: {error}', file=sys.stderr)
        print('UNSUPPORTED')
        return 1
    summary = model.summary()
    print(f"transformer: d_model {summary['d_model']}, {summary['blocks']} blocks, "
          f"{sum(summary['heads'])} attention heads ({summary['relative_offset_heads']} with a relative "
          f"position bias), FFN widths {summary['ffn_hidden']}, periodic encodings "
          f"{summary['periodic_encodings'] or 'none'}, {summary['parameters']} parameters", file=sys.stderr)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        model.save(Path(args.out))
        print(f'saved {args.out}', file=sys.stderr)
    alphabet = sorted(program.alphabet)
    words = [''.join(w) for n in range(args.check_length + 1) for w in itertools.product(alphabet, repeat=n)]
    rng = random.Random(args.seed)
    longest = max(args.check_length + 1, args.max_length)
    words += [''.join(rng.choice(alphabet) for _ in range(rng.randint(args.check_length + 1, longest)))
              for _ in range(args.random_words)]
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False) as handle:
        handle.write(''.join(w + '\n' for w in words))
        words_file = handle.name
    try:
        result = subprocess.run(java('crasp', 'cli.EvaluateWords', [args.input, args.output_rule, words_file]),
                                cwd=ROOT / 'crasp', stdout=subprocess.PIPE, stderr=sys.stderr, text=True)
    finally:
        os.unlink(words_file)
    answers = result.stdout.split()
    if result.returncode or len(answers) != len(words) or any(a not in ('true', 'false') for a in answers):
        raise RuntimeError('the C-RASP evaluator failed')
    for word, answer in zip(words, answers):
        if model.accepts(list(word)) != (answer == 'true'):
            print(f"disagreement on {word or '(empty word)'}: evaluator {answer}", file=sys.stderr)
            print('DISAGREES')
            return 2
    print(f'agrees with the evaluator on all {len(words) - args.random_words} words up to length '
          f'{args.check_length} and {args.random_words} random words up to length {longest}', file=sys.stderr)
    print('AGREES')
    return 0


def crasp_property(args):
    """The Lustre property object (alphabet map, input stream, EOS code) for a verify call."""
    sys.path.insert(0, str(ROOT / 'crasp/rasp-translation'))
    from rasptranslation.api import crasp_to_lustre_property, compare_to_lustre_property, Comparison
    if args.relation == 'check':
        return crasp_to_lustre_property(Path(args.input), args.output_rule)
    comparison = {'equivalent': Comparison.EQUAL, 'subset': Comparison.SUBSET, 'disjoint': Comparison.DISJOINT}[args.relation]
    return compare_to_lustre_property(Path(args.input), args.output_rule, Path(args.other), args.other_output_rule,
                                      comparison)


def kind2_witness(text, prop):
    """Decode the input stream of Kind2's falsified property into a word (up to EOS)."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    for p in root.findall('.//Property'):
        if p.get('isCandidate') == 'true' or (p.findtext('Answer') or '').strip().lower() != 'falsifiable':
            continue
        for stream in p.iter('Stream'):
            if stream.get('name') != prop.input_var or stream.get('class') != 'input':
                continue
            values = sorted((int(v.get('instant')), int(v.text.strip())) for v in stream.findall('Value'))
            word = []
            for _, code in values:
                if code in (prop.eos, prop.eternity):
                    break
                if code not in prop.alphabet_map:
                    return None
                word.append(prop.alphabet_map[code])
            return word
    return None


def classify_kind2(code, text):
    # --exit_code_mode only_errors makes any nonzero exit a backend failure.
    if code != 0:
        return 'UNKNOWN', 3
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return 'UNKNOWN', 3
    properties = [p for p in root.findall('.//Property') if p.get('isCandidate') != 'true']
    answers = [(p.findtext('Answer') or '').strip().lower() for p in properties]
    if 'falsifiable' in answers:
        return 'NOT PROVED', 2
    if answers and all(a == 'valid' for a in answers):
        return 'PROVED', 0
    return 'UNKNOWN', 3


def kind2_bounded_depth(text):
    """Steps Kind2's BMC checked without a counterexample for every undecided property.

    Kind2 reports <TrueFor>k</TrueFor> on a property it could not decide: no
    counterexample exists in the first k instants. The end-of-stream marker
    takes one instant, so every word of length < k was checked. This is a
    bounded result, never a proof; None when Kind2 reports no depth."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    depths = []
    for p in root.findall('.//Property'):
        if p.get('isCandidate') == 'true' or (p.findtext('Answer') or '').strip().lower() == 'valid':
            continue
        true_for = (p.findtext('TrueFor') or '').strip()
        if not true_for.isdigit():
            return None
        depths.append(int(true_for))
    return min(depths) if depths else None


def chc_executable(args, solver):
    if solver == 'eldarica':
        local = ROOT / 'eldarica/eld'
        return getattr(args, 'eldarica', None) or os.environ.get('ELDARICA_BIN', str(local) if local.is_file() else 'eld')
    return getattr(args, 'z3', None) or os.environ.get('Z3_BIN', 'z3')


def race(commands, timeout, input, decided):
    """Run the commands side by side on the same input; return (name, completed
    process) of the first whose output decided() accepts, else of the last to
    finish. The others are stopped with everything they started."""
    import queue
    import threading
    finished = queue.Queue()
    processes = {name: subprocess.Popen(command, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE) for name, command in commands}

    def wait(name, process):
        try:
            out, err = process.communicate(input)
        except (OSError, ValueError):
            out, err = '', ''
        finished.put((name, subprocess.CompletedProcess(process.args, process.returncode, out, err)))
    for name, process in processes.items():
        threading.Thread(target=wait, args=(name, process), daemon=True).start()
    result = None
    try:
        import time
        deadline = time.monotonic() + timeout
        for _ in processes:
            result = finished.get(timeout=max(0.0, deadline - time.monotonic()))
            if decided(result[1].stdout):
                break
    except queue.Empty:
        if result is None:
            raise subprocess.TimeoutExpired([c for _, c in commands], timeout)
    finally:
        for process in processes.values():
            if process.poll() is None:
                kill_tree(process)
    return result


def verify_crasp_chc(args):
    """Verify with constrained Horn clauses (rasptranslation.chc): sat is an
    inductive invariant of the lockstep product, so PROVED; unsat is NOT PROVED."""
    sys.path.insert(0, str(ROOT / 'crasp/rasp-translation'))
    try:
        from rasptranslation.api import parse
        from rasptranslation import chc
    except ImportError as error:
        raise RuntimeError('C-RASP translation requires lark: python3 -m pip install "lark>=1.3.1"') from error
    a = parse(Path(args.input))
    b = parse(Path(args.other)) if args.relation != 'check' else None
    try:
        encoder = chc.Encoder(a, b, args.output_rule, args.other_output_rule)
        # Equalities between counters, mined from sample runs and proved inductive
        # with Z3, spare the solvers the hardest part of the invariant.
        lemmas = chc.linear_lemmas(encoder, chc_executable(args, 'z3'))
        clauses = encoder.smtlib(args.relation, lemmas)
    except chc.ChcError as error:
        raise RuntimeError(f'outside the Horn-clause encoding: {error}') from error
    solvers = ['z3', 'eldarica'] if args.route == 'chc' else [args.route]
    commands = [(s, chc.solver_command(s, args.timeout, chc_executable(args, s))) for s in solvers]
    solver, solved = race(commands, args.timeout + 5, clauses, lambda out: chc.classify(out) != 'UNKNOWN')
    print(f'{solver}:\n' + solved.stdout + solved.stderr, file=sys.stderr, end='')
    verdict = chc.classify(solved.stdout)
    code = {'PROVED': 0, 'NOT PROVED': 2}.get(verdict, 3)
    if code == 2 and args.operation == 'verify':
        # Eldarica's derivation fixes the word; Z3 gives none, so search short words.
        witness = chc.witness(encoder, solved.stdout, args.relation) if solver == 'eldarica' else None
        if witness is None:
            witness = chc.shortest_violation(a, b, args.relation, args.output_rule, args.other_output_rule,
                                             max_length=8, limit=100_000)
        if witness is None and solver != 'eldarica':
            try:  # a longer word: ask Eldarica for the derivation
                traced = run_limited(chc.solver_command('eldarica', args.timeout, chc_executable(args, 'eldarica')),
                                     args.timeout + 5, input=clauses)
                if chc.classify(traced.stdout) == 'NOT PROVED':
                    witness = chc.witness(encoder, traced.stdout, args.relation)
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                pass
        if witness is not None:
            args.witness = list(witness)
            print('counterexample: ' + ' '.join(witness), file=sys.stderr)
    print(verdict)
    return code


def kind2_symbol_witness(text, alphabet):
    """The word of a falsified property of the kind2-ts node: its input stream S
    holds one symbol index per instant, up to the violating prefix."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    for p in root.findall('.//Property'):
        if p.get('isCandidate') == 'true' or (p.findtext('Answer') or '').strip().lower() != 'falsifiable':
            continue
        for stream in p.iter('Stream'):
            if stream.get('name') == 'S' and stream.get('class') == 'input':
                values = sorted((int(v.get('instant')), int(v.text.strip())) for v in stream.findall('Value'))
                if all(0 <= x < len(alphabet) for _, x in values):
                    return [alphabet[x] for _, x in values]
    return None


def verify_crasp(args):
    route = getattr(args, 'route', 'kind2')
    if route not in ('kind2', 'kind2-ts'):
        return verify_crasp_chc(args)
    configuration = tomllib.loads(Path(args.config).read_text()) if args.config else {}
    local_kind2 = ROOT / 'kind2/bin/kind2'
    default = str(local_kind2) if local_kind2.is_file() else 'kind2'
    executable = args.kind2 or configuration.get('kind2_executable') or os.environ.get('KIND2_BIN', default)
    executable = shutil.which(executable)
    if not executable:
        raise RuntimeError('Kind2 not found; pass --kind2 /path/to/kind2, --config FILE, or set KIND2_BIN')
    if route == 'kind2-ts':
        sys.path.insert(0, str(ROOT / 'crasp/rasp-translation'))
        from rasptranslation.api import parse
        from rasptranslation import chc
        try:
            encoder = chc.Encoder(parse(Path(args.input)), parse(Path(args.other)) if args.relation != 'check' else None,
                                  args.output_rule, args.other_output_rule)
            lustre = chc.lustre(encoder, args.relation, chc.linear_lemmas(encoder, chc_executable(args, 'z3')))
        except chc.ChcError as error:
            raise RuntimeError(f'outside the transition-system encoding: {error}') from error
    else:
        lustre = crasp_lustre(args)
    solved = run_limited([executable, '-xml', '--exit_code_mode', 'only_errors', '--timeout', str(args.timeout)],
                         args.timeout + 2, input=lustre)
    # Preserve raw diagnostics and counterexamples on stderr.
    print(solved.stdout + solved.stderr, file=sys.stderr, end='')
    verdict, code = classify_kind2(solved.returncode, solved.stdout)
    if code == 2 and args.operation == 'verify':
        try:
            witness = kind2_symbol_witness(solved.stdout, encoder.alphabet) if route == 'kind2-ts' else \
                kind2_witness(solved.stdout, crasp_property(args))
        except Exception:  # decoding is best effort; the verdict stands
            witness = None
        if witness is not None:
            args.witness = witness
            print('counterexample: ' + (' '.join(witness) or '(empty word)'), file=sys.stderr)
    depth = kind2_bounded_depth(solved.stdout) if verdict == 'UNKNOWN' else None
    if depth:
        print(f'bounded: no counterexample on words of length < {depth} (not a proof)', file=sys.stderr)
    print(verdict)
    return code


def accepts(language, program, word):
    """Evaluate a program on a word given as a list of single-character symbols."""
    text = ''.join(word)
    command = java('brasp', 'brasp.Translator', [program, '--word', text]) if language == 'brasp' else \
        java('crasp', 'cli.Evaluate', [program, 'Out', text])
    result = subprocess.run(command, cwd=ROOT / language, capture_output=True, text=True)
    answer = result.stdout.strip().splitlines()[-1:] if result.returncode == 0 else []
    if answer not in (['true'], ['false']):
        raise RuntimeError(f'cannot evaluate {text!r} on {program}: {result.stderr.strip()[-200:]}')
    return answer == ['true']


def synthesize(args):
    """Counterexample-guided learning: learn, verify against the reference,
    add the counterexample with its reference label to the samples, repeat.

    Each round uses the next seed. A counterexample that is already in the
    samples (the learner did not fit them) is not added again. An UNKNOWN
    verdict says nothing about the program, but another seed often yields a
    program the backend can decide, so the round is repeated with the next
    seed and the same samples, at most --unknown-retries times.
    Exit 0 when a learned program is PROVED equivalent to the reference,
    2 when the rounds run out,
    3 when verification stays inconclusive, 1 on errors."""
    import time
    language = args.action
    alphabet = args.alphabet.split(',')
    if any(len(a) != 1 for a in alphabet):
        raise ValueError('synthesize requires single-character symbols')
    rows = [line.strip() for line in Path(args.data).read_text().splitlines() if line.strip()]
    if language == 'crasp':
        rows = [r for r in rows if r not in ('+,', '-,')]  # C-RASP learning is over nonempty words
    log = Path(args.log).open('w') if args.log else None
    added = []
    unknown = 0
    try:
        with tempfile.TemporaryDirectory(prefix='rasp-synth-') as work:
            data = Path(work) / 'data.csv'
            for round_number in range(1, args.rounds + 1):
                data.write_text('\n'.join(rows) + '\n')
                learn = argparse.Namespace(action=language, data=str(data), alphabet=args.alphabet, out=args.out,
                                           seed=args.seed + round_number - 1, iters=args.iters, restarts=args.restarts)
                if language == 'brasp':
                    learn.slots, learn.depth, learn.tokens, learn.balanced = args.slots, args.depth, False, args.balanced
                    learn.threads = args.threads
                else:
                    learn.bools, learn.counts, learn.allow_past_recursion = args.bools, args.counts, args.allow_past_recursion
                start = time.monotonic()
                learned = subprocess.run(learn_command(learn), cwd=ROOT / language, capture_output=True, text=True)
                learn_seconds = time.monotonic() - start
                status = {0: 'fits', 2: 'exhausted'}.get(learned.returncode, 'error')
                record = {'round': round_number, 'samples': len(rows), 'learn': status,
                          'learn_seconds': round(learn_seconds, 2)}
                if status == 'error':
                    print(learned.stderr, file=sys.stderr, end='')
                    raise RuntimeError(f'learner failed in round {round_number}')
                verify = argparse.Namespace(action=language, operation='verify', relation='equivalent',
                                            input=args.reference, other=args.out, timeout=args.timeout, witness=None)
                if language == 'brasp':
                    local_abc = ROOT / 'abc/abc'
                    verify.abc = os.environ.get('ABC_BIN', str(local_abc) if local_abc.is_file() else 'abc')
                    verify.nonempty, verify.route = args.nonempty, 'circuit'
                else:
                    verify.output_rule = verify.other_output_rule = 'Out'
                    verify.config = verify.kind2 = verify.eldarica = verify.z3 = None
                    verify.route = args.route
                start = time.monotonic()
                with open(os.devnull, 'w') as quiet:  # keep solver transcripts out of the synthesis log
                    saved = sys.stdout, sys.stderr
                    sys.stdout = sys.stderr = quiet
                    try:
                        code = verify_brasp(verify) if language == 'brasp' else verify_crasp(verify)
                    finally:
                        sys.stdout, sys.stderr = saved
                record['verify'] = {0: 'PROVED', 2: 'NOT PROVED'}.get(code, 'UNKNOWN')
                record['verify_seconds'] = round(time.monotonic() - start, 2)
                witness = verify.witness
                if code == 2 and witness is not None:
                    label = accepts(language, args.reference, witness)
                    if accepts(language, args.out, witness) == label:
                        witness = None  # decoded word does not separate the programs; do not trust it
                    else:
                        record['counterexample'] = ''.join(witness)
                        record['label'] = '+' if label else '-'
                print(f"round {round_number}: {len(rows)} samples, learn {status} ({learn_seconds:.1f}s), "
                      f"{record['verify']}" + (f", counterexample {''.join(witness) or '(empty word)'!s} "
                      f"({record['label']})" if 'counterexample' in record else ''), file=sys.stderr)
                if log:
                    log.write(json.dumps(record) + '\n')
                    log.flush()
                if code == 0:
                    print(f'PROVED after {round_number} round(s); added {len(added)} counterexample(s): '
                          + (', '.join(w or '(empty word)' for w in added) or 'none'))
                    return 0
                if code != 2:
                    unknown += 1
                    if unknown > getattr(args, 'unknown_retries', 0) or round_number == args.rounds:
                        print(f'UNKNOWN: verification inconclusive in {unknown} round(s)')
                        return 3
                    continue  # same samples, next seed
                if getattr(args, 'no_counterexamples', False):
                    continue  # ablation: the counterexample is logged but not added; next seed
                if witness is None:
                    raise RuntimeError('verification refuted the program but no counterexample word was recovered')
                line = f"{record['label']},{''.join(witness)}"
                if line in rows:
                    # The learner exhausted its budget without fitting a word it already
                    # has; learn again with the next seed rather than give up.
                    continue
                rows.append(line)
                added.append(''.join(witness))
        print(f'NOT PROVED after {args.rounds} round(s); added {len(added)} counterexample(s)')
        return 2
    finally:
        if log:
            log.close()


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    try:
        if args.action in ('build', 'test'):
            languages = LANGUAGES if args.language == 'all' else [args.language]
            for language in languages:
                if args.action == 'build':
                    classpath(language, force=True)
                else:
                    code = subprocess.run(['sbt', '-batch', 'test'], cwd=ROOT / language).returncode
                    if code:
                        return code
            return 0
        language = args.action
        if args.operation == 'learn':
            return subprocess.run(learn_command(args), cwd=ROOT / language).returncode
        if args.operation == 'synthesize':
            return synthesize(args)
        if args.operation == 'eval':
            command = java(language, 'brasp.Translator', [args.input, '--word', args.word]) if language == 'brasp' else \
                java(language, 'cli.Evaluate', [args.input, args.output_rule, args.word])
            return subprocess.run(command, cwd=ROOT / language).returncode
        if args.operation == 'score':
            return score_dataset(args)
        if args.operation == 'compile':
            return compile_crasp(args)
        if args.operation == 'translate':
            if language == 'brasp':
                return subprocess.run(java(language, 'brasp.Translator', [args.input, '--ltl']), cwd=ROOT / language).returncode
            print(crasp_lustre(args))
            return 0
        binary = args.relation not in ('empty', 'check')
        if binary != bool(args.other):
            p.error('this relation requires two programs' if binary else 'this relation accepts only one program')
        if language == 'brasp':
            return verify_brasp(args)
        return verify_crasp(args)
    except subprocess.TimeoutExpired:
        print('UNKNOWN: timeout', file=sys.stderr)
        return 3
    except (OSError, RuntimeError, ValueError) as error:
        print(f'rasp: {error}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())
