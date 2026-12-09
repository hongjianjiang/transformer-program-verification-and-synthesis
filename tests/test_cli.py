import contextlib
import io
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from cli import rasp


class CliTests(unittest.TestCase):
    def test_learning_dispatch_preserves_paths_and_arguments(self):
        for language in rasp.LANGUAGES:
            args = rasp.parser().parse_args([language, 'learn', '--data', 'data with spaces.csv',
                                            '--alphabet', 'a,b', '--out', 'output file.' + language,
                                            '--seed', '42', '--iters', '10'])
            with patch.object(rasp, 'classpath', return_value='/classes:/libs/runtime.jar'):
                command = rasp.learn_command(args)
            self.assertIn(str(Path('data with spaces.csv').resolve()), command)
            self.assertIn(str(Path('output file.' + language).resolve()), command)
            self.assertIn('42', command)
            self.assertIn('10', command)
            self.assertIn('brasp.synthesis.RunSynthesis' if language == 'brasp' else 'cli.DatasetLearning', command)

    def test_brasp_balanced_search_is_default_and_can_be_disabled(self):
        base = ['brasp', 'learn', '--data', 'd.csv', '--alphabet', 'a,b', '--out', 'o.brasp']
        with patch.object(rasp, 'classpath', return_value='/classes'):
            default = rasp.learn_command(rasp.parser().parse_args(base))
            disabled = rasp.learn_command(rasp.parser().parse_args(base + ['--no-balanced']))
        self.assertNotIn('--no-balanced', default)
        self.assertIn('--no-balanced', disabled)

    def test_crasp_past_recursion_is_forbidden_unless_allowed(self):
        base = ['crasp', 'learn', '--data', 'd.csv', '--alphabet', 'a,b', '--out', 'o.crasp']
        with patch.object(rasp, 'classpath', return_value='/classes'):
            default = rasp.learn_command(rasp.parser().parse_args(base))
            allowed = rasp.learn_command(rasp.parser().parse_args(base + ['--allow-past-recursion']))
        self.assertNotIn('--allow-past-recursion', default)
        self.assertEqual(allowed[-1], '--allow-past-recursion')

    def test_binary_relation_validation_happens_before_backend(self):
        with patch.object(rasp, 'verify_brasp') as backend, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                rasp.main(['brasp', 'verify', 'subset', 'left.brasp'])
            backend.assert_not_called()

    def test_abc_does_not_treat_successful_process_as_proof(self):
        self.assertEqual(rasp.classify_abc(0, 'Error: cannot open file'), ('UNKNOWN', 3))
        self.assertEqual(rasp.classify_abc(1, 'Property proved.'), ('UNKNOWN', 3))
        self.assertEqual(rasp.classify_abc(0, 'Property proved. Time = 0.1'), ('PROVED', 0))
        self.assertEqual(rasp.classify_abc(0, 'Output 0 of miter "model" was asserted in frame 2.'), ('NOT PROVED', 2))

    def test_brasp_empty_word_counterexample_is_not_proved_on_every_route(self):
        # The compiler decides the empty word itself; no backend may run or claim a proof.
        for route in rasp.BRASP_ROUTES:
            args = rasp.parser().parse_args(['brasp', 'verify', 'equivalent', 'a.brasp', 'b.brasp', '--route', route])
            done = rasp.subprocess.CompletedProcess([], rasp.EMPTY_WORD_COUNTEREXAMPLE)
            out = io.StringIO()
            with patch.object(rasp, 'classpath', return_value='/classes'), \
                    patch.object(rasp.shutil, 'which', return_value='/bin/abc'), \
                    patch.object(rasp, 'run_limited', return_value=done) as run, \
                    patch.object(rasp, 'run_abc') as abc, patch.object(rasp, 'run_baseline') as baseline, \
                    contextlib.redirect_stdout(out):
                self.assertEqual(rasp.verify_brasp(args), 2, route)
            self.assertEqual(out.getvalue().strip(), 'NOT PROVED', route)
            self.assertEqual(run.call_count, 1, route)
            abc.assert_not_called()
            baseline.assert_not_called()

    def test_brasp_route_defaults_to_circuit_and_lists_baselines(self):
        args = rasp.parser().parse_args(['brasp', 'verify', 'empty', 'p.brasp'])
        self.assertEqual(args.route, 'circuit')
        for route in ('one-variable', 'aalta', 'lydia', 'nusmv-bdd', 'nusmv-bmc', 'nusmv-circuit-bdd', 'nusmv-circuit-kind'):
            self.assertEqual(rasp.parser().parse_args(['brasp', 'verify', 'empty', 'p.brasp', '--route', route]).route,
                             route)

    def test_baseline_verdict_needs_a_decided_status(self):
        self.assertEqual(rasp.classify_baseline({'status': 'empty'}), ('PROVED', 0))
        self.assertEqual(rasp.classify_baseline({'status': 'nonempty'}), ('NOT PROVED', 2))
        for status in ('timeout', 'unknown', 'bound', 'size-limit'):
            self.assertEqual(rasp.classify_baseline({'status': status}), ('UNKNOWN', 3))
        self.assertEqual(rasp.classify_baseline({'status': 'error'}), ('ERROR', 1))
        self.assertEqual(rasp.classify_baseline({}), ('ERROR', 1))

    def test_kind2_requires_explicit_property_answers(self):
        def xml(answer):
            return f'<Results><Property><Answer>{answer}</Answer></Property></Results>'
        self.assertEqual(rasp.classify_kind2(0, xml('valid')), ('PROVED', 0))
        self.assertEqual(rasp.classify_kind2(0, xml('falsifiable')), ('NOT PROVED', 2))
        self.assertEqual(rasp.classify_kind2(0, xml('unknown')), ('UNKNOWN', 3))
        self.assertEqual(rasp.classify_kind2(0, '<Results/>'), ('UNKNOWN', 3))
        self.assertEqual(rasp.classify_kind2(0, 'not XML'), ('UNKNOWN', 3))
        self.assertEqual(rasp.classify_kind2(1, xml('valid')), ('UNKNOWN', 3))
        self.assertEqual(rasp.classify_kind2(0, '<Results><Property isCandidate="true"><Answer>valid</Answer></Property></Results>'), ('UNKNOWN', 3))

    def test_score_summary_counts_errors_and_length_buckets(self):
        rows = [('', True), ('a', False), ('ab', True), ('abc', True), ('abcd', False)]
        summary = rasp.summarize_scores(rows, [True, True, True, False, False])
        self.assertEqual((summary['correct'], summary['false_positives'], summary['false_negatives']), (3, 1, 1))
        self.assertEqual(list(summary['by_length']), ['0', '1-1', '2-3', '4-7'])
        self.assertEqual(summary['by_length']['2-3'], {'words': 2, 'accuracy': 0.5})
        with self.assertRaises(RuntimeError):
            rasp.summarize_scores(rows, [True])

    def test_dataset_reader_keeps_empty_word_and_rejects_bad_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'd.csv'
            path.write_text('+,\n\n-,ab\n')
            self.assertEqual(rasp.read_dataset(path), [('', True), ('ab', False)])
            path.write_text('ab\n')
            with self.assertRaises(ValueError):
                rasp.read_dataset(path)

    def test_exit_code_from_learner_is_preserved(self):
        with patch.object(rasp, 'learn_command', return_value=['java', 'learner']), \
             patch.object(rasp.subprocess, 'run') as run:
            run.return_value.returncode = 2
            self.assertEqual(rasp.main(['crasp', 'learn', '--data', 'x', '--alphabet', 'a', '--out', 'y']), 2)

    def test_source_stamp_detects_deletion_and_ignores_build_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'build.sbt').write_text('settings')
            source = root / 'src/main/scala/Main.scala'
            source.parent.mkdir(parents=True)
            source.write_text('object Main')
            first = rasp.source_stamp(root)
            generated = root / 'project/target/generated.scala'
            generated.parent.mkdir(parents=True)
            generated.write_text('generated')
            self.assertEqual(rasp.source_stamp(root), first)
            source.unlink()
            self.assertNotEqual(rasp.source_stamp(root), first)

    def test_bad_budget_is_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rasp.parser().parse_args(['brasp', 'learn', '--data', 'x', '--alphabet', 'a', '--out', 'y', '--restarts', '0'])


    def test_brasp_nonempty_flag_reaches_the_compiler(self):
        args = rasp.parser().parse_args(['brasp', 'verify', 'equivalent', 'a.brasp', 'b.brasp', '--nonempty'])
        done = rasp.subprocess.CompletedProcess([], 1)
        with patch.object(rasp, 'classpath', return_value='/classes'), \
                patch.object(rasp.shutil, 'which', return_value='/bin/abc'), \
                patch.object(rasp, 'run_limited', return_value=done) as run:
            rasp.verify_brasp(args)
        self.assertEqual(run.call_args.args[0][-1], '--nonempty')

    def test_kind2_bounded_depth_is_reported_only_for_undecided_properties(self):
        def prop(answer, true_for=None, candidate=False):
            extra = f'<TrueFor>{true_for}</TrueFor>' if true_for is not None else ''
            flag = ' isCandidate="true"' if candidate else ''
            return f'<Property name="p"{flag}><Answer>{answer}</Answer>{extra}</Property>'
        xml = lambda *ps: '<Results>' + ''.join(ps) + '</Results>'
        self.assertEqual(rasp.kind2_bounded_depth(xml(prop('unknown', 16), prop('valid'))), 16)
        self.assertEqual(rasp.kind2_bounded_depth(xml(prop('unknown', 16), prop('unknown', 9))), 9)
        self.assertEqual(rasp.kind2_bounded_depth(xml(prop('unknown', 16), prop('unknown', 3, True))), 16)
        self.assertIsNone(rasp.kind2_bounded_depth(xml(prop('unknown'))))
        self.assertIsNone(rasp.kind2_bounded_depth('not xml'))
        # A bounded depth never turns UNKNOWN into PROVED.
        self.assertEqual(rasp.classify_kind2(0, xml(prop('unknown', 1000))), ('UNKNOWN', 3))

    def test_timeout_kills_processes_started_by_the_child(self):
        # The child starts a grandchild in a session of its own (as the baseline
        # drivers do) and waits; a timeout must stop both.
        with tempfile.TemporaryDirectory() as directory:
            pidfile = Path(directory) / 'pid'
            script = ('import subprocess, sys, time\n'
                      'p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], '
                      'start_new_session=True)\n'
                      f'open({str(pidfile)!r}, "w").write(str(p.pid))\n'
                      'time.sleep(60)\n')
            with self.assertRaises(rasp.subprocess.TimeoutExpired):
                rasp.run_limited([rasp.sys.executable, '-c', script], 2)
            grandchild = int(pidfile.read_text())
            for _ in range(50):
                try:
                    rasp.os.kill(grandchild, 0)
                except ProcessLookupError:
                    break
                time.sleep(.1)
            else:
                self.fail('grandchild survived the timeout')

    def test_run_limited_returns_output_and_exit_code(self):
        done = rasp.run_limited([rasp.sys.executable, '-c', 'import sys; print(sys.stdin.read()); sys.exit(3)'],
                                30, input='hello')
        self.assertEqual((done.returncode, done.stdout.strip()), (3, 'hello'))

    def test_synthesis_retries_the_next_seed_after_unknown(self):
        def run(verdicts, retries, rounds=5):
            with tempfile.TemporaryDirectory() as directory:
                data = Path(directory) / 'd.csv'
                data.write_text('+,a\n-,b\n')
                args = rasp.parser().parse_args(['crasp', 'synthesize', '--data', str(data), '--alphabet', 'a,b',
                                                 '--reference', 'ref.crasp', '--out', str(Path(directory) / 'o.crasp'),
                                                 '--rounds', str(rounds), '--unknown-retries', str(retries)])
                learned = rasp.subprocess.CompletedProcess([], 0, '', '')
                out = io.StringIO()
                with patch.object(rasp, 'learn_command', return_value=['learner']) as learn, \
                        patch.object(rasp.subprocess, 'run', return_value=learned), \
                        patch.object(rasp, 'verify_crasp', side_effect=list(verdicts)) as verify, \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    code = rasp.synthesize(args)
                seeds = [call.args[0].seed for call in learn.call_args_list]
                return code, verify.call_count, seeds, out.getvalue()
        # UNKNOWN twice, then a program the backend proves: three rounds, three different seeds.
        self.assertEqual(run([3, 3, 0], retries=2)[:3], (0, 3, [0, 1, 2]))
        # The retry budget is spent: inconclusive, and never reported as proved or refuted.
        code, calls, _, text = run([3, 3, 3, 0], retries=2)
        self.assertEqual((code, calls), (3, 3))
        self.assertIn('UNKNOWN', text)
        # --unknown-retries 0 stops at the first UNKNOWN, and the last round is never retried.
        self.assertEqual(run([3, 0], retries=0)[:2], (3, 1))
        self.assertEqual(run([3, 3], retries=5, rounds=2)[:2], (3, 2))

    def test_crasp_compile_checks_the_transformer_against_the_evaluator(self):
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / 'p.crasp'
            program.write_text('ALPHABET: a b\nOut = CA = CB\nCA = #a\nCB = #b\n')
            out = Path(directory) / 'model.npz'
            args = rasp.parser().parse_args(['crasp', 'compile', str(program), '--out', str(out),
                                             '--check-length', '4', '--random-words', '3', '--max-length', '40'])

            def evaluator(command, **kwargs):
                words = Path(command[-1]).read_text().split('\n')[:-1]
                answers = [str(len(w) > 0 and w.count('a') == w.count('b')).lower() for w in words]
                if flip:
                    answers[5] = 'true' if answers[5] == 'false' else 'false'
                return rasp.subprocess.CompletedProcess(command, 0, '\n'.join(answers) + '\n', '')
            for flip, expected in ((False, 0), (True, 2)):
                printed = io.StringIO()
                with patch.object(rasp, 'classpath', return_value='/classes'), \
                        patch.object(rasp.subprocess, 'run', side_effect=evaluator), \
                        contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(rasp.compile_crasp(args), expected)
                self.assertEqual(printed.getvalue().strip(), 'AGREES' if expected == 0 else 'DISAGREES')
            self.assertTrue(out.is_file())

    def test_crasp_compile_rejects_recursion_through_the_past(self):
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / 'p.crasp'
            program.write_text('ALPHABET: a b\nB1 = a | 1 <= C2\nOut = B1\nC2 = #<(1) B1\n')
            args = rasp.parser().parse_args(['crasp', 'compile', str(program)])
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(rasp.compile_crasp(args), 1)
            self.assertEqual(printed.getvalue().strip(), 'UNSUPPORTED')


    def test_crasp_route_defaults_to_kind2_and_reaches_synthesis(self):
        args = rasp.parser().parse_args(['crasp', 'verify', 'equivalent', 'a.crasp', 'b.crasp'])
        self.assertEqual(args.route, 'kind2')
        for route in ('chc', 'eldarica', 'z3'):
            self.assertEqual(rasp.parser().parse_args(['crasp', 'verify', 'check', 'a.crasp', '--route', route]).route,
                             route)
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / 'd.csv'
            data.write_text('+,a\n-,b\n')
            args = rasp.parser().parse_args(['crasp', 'synthesize', '--data', str(data), '--alphabet', 'a,b',
                                             '--reference', 'ref.crasp', '--out', str(Path(directory) / 'o.crasp'),
                                             '--route', 'chc'])
            with patch.object(rasp, 'learn_command', return_value=['learner']), \
                    patch.object(rasp.subprocess, 'run', return_value=rasp.subprocess.CompletedProcess([], 0, '', '')), \
                    patch.object(rasp, 'verify_crasp', return_value=0) as verify, \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(rasp.synthesize(args), 0)
            self.assertEqual(verify.call_args.args[0].route, 'chc')

    def test_chc_route_verdicts_and_eldarica_witness(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / 'a.crasp', Path(directory) / 'b.crasp'
            a.write_text('ALPHABET: a b\nOut = CA = CB\nCA = #a\nCB = #b\n')
            b.write_text('ALPHABET: a b\nOut = CA <= CB\nCA = #a\nCB = #b\n')
            args = rasp.parser().parse_args(['crasp', 'verify', 'equivalent', str(a), str(b), '--route', 'chc'])
            args.witness = None
            answers = [('z3', 'sat\n', 0, 'PROVED'), ('z3', 'unknown\n', 3, 'UNKNOWN'),
                       # State (len, #b) after the empty prefix; the query step reads b.
                       ('eldarica', 'unsat\n\n0: FALSE -> 1\n1: Inv(0, 0)\n', 2, 'NOT PROVED')]
            for solver, stdout, code, verdict in answers:
                printed = io.StringIO()
                done = rasp.subprocess.CompletedProcess([], 0, stdout, '')
                with patch.object(rasp, 'race', return_value=(solver, done)) as race, \
                        patch.object(rasp.shutil, 'which', side_effect=lambda exe: '/bin/' + exe), \
                        contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(rasp.verify_crasp(args), code)
                self.assertEqual(printed.getvalue().strip(), verdict)
                self.assertEqual([name for name, _ in race.call_args.args[0]], ['z3', 'eldarica'])
                self.assertIn('(set-logic HORN)', race.call_args.args[2])
            self.assertEqual(args.witness, ['b'])

    def test_race_returns_the_first_decided_answer_and_stops_the_rest(self):
        python = rasp.sys.executable
        slow_sat = [python, '-c', 'import time; time.sleep(1); print("sat")']
        fast_unknown = [python, '-c', 'print("unknown")']
        name, done = rasp.race([('u', fast_unknown), ('s', slow_sat)], 30, '', lambda out: 'sat' in out.split())
        self.assertEqual((name, done.stdout.strip()), ('s', 'sat'))
        hang = [python, '-c', 'import time; time.sleep(60)']
        start = time.monotonic()
        name, _ = rasp.race([('h', hang), ('s', [python, '-c', 'print("sat")'])], 30, '', lambda out: 'sat' in out)
        self.assertEqual(name, 's')
        self.assertLess(time.monotonic() - start, 20)
        name, done = rasp.race([('u', fast_unknown)], 30, '', lambda out: False)
        self.assertEqual(done.stdout.strip(), 'unknown')
        with self.assertRaises(rasp.subprocess.TimeoutExpired):
            rasp.race([('h', hang)], 1, '', lambda out: True)


    def test_kind2_ts_route_sends_one_lustre_node_and_decodes_the_symbol_stream(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / 'a.crasp', Path(directory) / 'b.crasp'
            a.write_text('ALPHABET: a b\nOut = CA = CB\nCA = #a\nCB = #b\n')
            b.write_text('ALPHABET: a b\nOut = CA <= CB\nCA = #a\nCB = #b\n')
            args = rasp.parser().parse_args(['crasp', 'verify', 'equivalent', str(a), str(b), '--route', 'kind2-ts',
                                             '--kind2', 'kind2'])
            args.witness = None
            xml = ('<Results><Property name="P"><Answer>falsifiable</Answer><CounterExample><Node name="top">'
                   '<Stream name="S" type="int" class="input"><Value instant="0">0</Value>'
                   '<Value instant="1">1</Value><Value instant="2">1</Value></Stream></Node></CounterExample>'
                   '</Property></Results>')
            done = rasp.subprocess.CompletedProcess([], 0, xml, '')
            printed = io.StringIO()
            with patch.object(rasp, 'run_limited', return_value=done) as run, \
                    patch.object(rasp.shutil, 'which', side_effect=lambda exe: None if exe == 'z3' else '/bin/' + exe), \
                    contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(rasp.verify_crasp(args), 2)
            self.assertIn('node top (S: int)', run.call_args.kwargs['input'])
            self.assertEqual(printed.getvalue().strip(), 'NOT PROVED')
            self.assertEqual(args.witness, ['a', 'b', 'b'])


if __name__ == '__main__':
    unittest.main()
