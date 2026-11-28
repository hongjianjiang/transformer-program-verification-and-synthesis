import contextlib
import io
from pathlib import Path
import tempfile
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
                    patch.object(rasp, 'empty_word_violates', return_value=False), \
                    patch.object(rasp.shutil, 'which', return_value='/bin/abc'), \
                    patch.object(rasp.subprocess, 'run', return_value=done) as run, \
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

    def test_empty_word_decides_relations_the_routes_cannot_see(self):
        # Routes only decide nonempty words; the empty word is checked separately.
        cases = [('empty', (True,), True), ('empty', (False,), False),
                 ('subset', (True, False), True), ('subset', (False, True), False), ('subset', (True, True), False),
                 ('equivalent', (True, False), True), ('equivalent', (False, True), True),
                 ('equivalent', (False, False), False)]
        for relation, accepts, violated in cases:
            args = rasp.parser().parse_args(['brasp', 'verify', relation, 'l.brasp'] +
                                            (['r.brasp'] if relation != 'empty' else []))
            with patch.object(rasp, 'brasp_accepts_empty', side_effect=list(accepts)):
                self.assertEqual(rasp.empty_word_violates(args, '/cp', 0), violated, (relation, accepts))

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


if __name__ == '__main__':
    unittest.main()

    def test_brasp_nonempty_flag_reaches_the_compiler(self):
        args = rasp.parser().parse_args(['brasp', 'verify', 'equivalent', 'a.brasp', 'b.brasp', '--nonempty'])
        done = rasp.subprocess.CompletedProcess([], 1)
        with patch.object(rasp, 'classpath', return_value='/classes'), \
                patch.object(rasp.shutil, 'which', return_value='/bin/abc'), \
                patch.object(rasp.subprocess, 'run', return_value=done) as run:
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
