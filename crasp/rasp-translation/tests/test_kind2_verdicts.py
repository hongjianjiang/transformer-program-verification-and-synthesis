"""Regression: a Kind2 run without a counterexample is not a proof.

Kind2 omits counterexamples on timeouts, incomplete induction and unknown
answers. These used to be printed as "No counter example", which the C-RASP
CEGIS loops (crasp/src/main/scala/Utils/Verify.scala) read as "verified".
"""
import subprocess
from unittest.mock import patch

import pytest

from rasptranslation import main
from rasptranslation.checkers import kind2 as kind2_module
from rasptranslation.checkers.kind2 import (
    Kind2,
    Kind2Config,
    Kind2Result,
    Kind2Status,
    interpret,
)
from rasptranslation.checkers.runners import check_kind2
from rasptranslation.translation.properties_translators import (
    LustreProperty,
)
from rasptranslation.lustre.ast_nodes import Program


def results(answer, cex=None, candidate=None):
    """Minimal Kind2 -xml output with one property."""
    flag = f' isCandidate="{candidate}"' if candidate else ""
    trace = ""
    if cex is not None:
        values = "".join(f'<Value instant="{i}">{v}</Value>' for i, v in enumerate(cex))
        trace = ('<CounterExample><Node name="__CHECK__">'
                 f'<Stream name="__I__" type="int" class="input">{values}</Stream>'
                 '</Node></CounterExample>')
    return (f'<Results><Property name="__P__"{flag}><Answer source="bmc">{answer}</Answer>'
            f'{trace}</Property></Results>')


def outcome_of(xml):
    return interpret(xml, "__CHECK__", "__I__")


class TestInterpret:
    def test_valid_is_the_only_proof(self):
        assert outcome_of(results("valid")).status is Kind2Status.VALID

    @pytest.mark.parametrize("answer", ["unknown", "timeout", "", "reachable?"])
    def test_undecided_answers_are_unknown(self, answer):
        assert outcome_of(results(answer)).status is Kind2Status.UNKNOWN

    def test_no_properties_is_unknown(self):
        assert outcome_of("<Results></Results>").status is Kind2Status.UNKNOWN

    def test_unparsable_output_is_unknown(self):
        result = outcome_of("Kind2 crashed")
        assert result.status is Kind2Status.UNKNOWN
        assert "unparsable" in result.reason

    def test_candidate_properties_do_not_count(self):
        xml = ('<Results><Property name="inv" isCandidate="true"><Answer>valid</Answer></Property>'
               '</Results>')
        assert outcome_of(xml).status is Kind2Status.UNKNOWN

    def test_falsifiable_carries_counterexample(self):
        result = outcome_of(results("falsifiable", [0, 1, 2]))
        assert result.status is Kind2Status.FALSIFIABLE
        assert result.counter_example == [0, 1, 2]

    def test_falsifiable_without_trace_is_unknown_not_valid(self):
        assert outcome_of(results("falsifiable")).status is Kind2Status.UNKNOWN


class TestKind2Process:
    def test_timeout_is_unknown(self):
        checker = Kind2(Kind2Config("kind2", timeout=1))
        with patch.object(kind2_module, "print_lustre", return_value=""), \
                patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("kind2", 11)):
            result = checker.run(Program([]), "__CHECK__", "__I__")
        assert result.status is Kind2Status.UNKNOWN

    def test_timeout_is_passed_to_kind2(self):
        checker = Kind2(Kind2Config("kind2", timeout=30))
        done = subprocess.CompletedProcess([], 0, results("valid"), "")
        with patch.object(kind2_module, "print_lustre", return_value=""), \
                patch.object(subprocess, "run", return_value=done) as run:
            checker.run(Program([]), "__CHECK__", "__I__")
        command = run.call_args.args[0]
        assert command[command.index("--timeout") + 1] == "30"
        assert run.call_args.kwargs["timeout"] == 40

    def test_config_reads_optional_timeout(self):
        assert Kind2Config.load({"kind2_executable": "k"}).timeout is None
        assert Kind2Config.load({"kind2_executable": "k", "kind2_timeout": 60}).timeout == 60.0


def prop():
    return LustreProperty(lustre=Program([]), alphabet_map={0: "a", 1: "b", 2: "__eos__"},
                          check_node="__CHECK__", input_var="__I__", eos=2, eternity=3)


def run_check(answers, n=1):
    with patch.object(Kind2, "run", side_effect=answers):
        return check_kind2(Kind2Config(), prop(), n)


class TestCheckKind2:
    def test_unknown_is_not_valid(self):
        outcome = run_check([Kind2Result(Kind2Status.UNKNOWN, reason="timeout")])
        assert outcome.status is Kind2Status.UNKNOWN
        assert outcome.reason == "timeout"

    def test_valid(self):
        assert run_check([Kind2Result(Kind2Status.VALID)]).status is Kind2Status.VALID

    def test_counterexamples_survive_a_later_unknown(self):
        with patch("rasptranslation.checkers.runners.block_counter_example"):
            outcome = run_check([Kind2Result(Kind2Status.FALSIFIABLE, [0, 2]),
                                 Kind2Result(Kind2Status.UNKNOWN)], n=3)
        assert outcome.status is Kind2Status.FALSIFIABLE
        assert outcome.counter_examples == [[0, 2]]


class TestPrintedProtocol:
    """The lines Verify.scala parses."""

    def printed(self, outcome_results, capsys, command="check"):
        config = main.Config()
        with patch.object(Kind2, "run", side_effect=outcome_results):
            if command == "check":
                code = main.check_and_print(config, prop())
            else:
                with patch.object(main, "parse_crasp"), \
                        patch.object(main, "translate_word_acceptance", return_value=prop()), \
                        patch("builtins.open"):
                    code = main.do_accept(config, "p.crasp", "Out", ["a"])
        return code, capsys.readouterr().out.strip()

    def test_unknown_never_prints_no_counter_example(self, capsys):
        code, out = self.printed([Kind2Result(Kind2Status.UNKNOWN, reason="timeout")], capsys)
        assert out == "Unknown: timeout"
        assert code == main.UNKNOWN_EXIT
        assert "No counter example" not in out

    def test_valid_prints_no_counter_example(self, capsys):
        assert self.printed([Kind2Result(Kind2Status.VALID)], capsys) == (0, "No counter example")

    def test_counterexample_is_decoded(self, capsys):
        code, out = self.printed([Kind2Result(Kind2Status.FALSIFIABLE, [0, 1, 2])], capsys)
        assert (code, out) == (0, "Counter example: a b __eos__")

    def test_accept_does_not_guess_rejected_on_unknown(self, capsys):
        code, out = self.printed([Kind2Result(Kind2Status.UNKNOWN, reason="crash")], capsys, "accept")
        assert out == "Unknown: crash"
        assert code == main.UNKNOWN_EXIT

    def test_accept_labels(self, capsys):
        assert self.printed([Kind2Result(Kind2Status.FALSIFIABLE, [0])], capsys, "accept") == (0, "Accepted")
        assert self.printed([Kind2Result(Kind2Status.VALID)], capsys, "accept") == (0, "Rejected")

    def test_unknown_reports_bounded_depth_but_stays_unknown(self):
        xml = ('<Results><Property name="p"><Answer>unknown</Answer><TrueFor>16</TrueFor></Property>'
               '</Results>')
        result = outcome_of(xml)
        assert result.status is Kind2Status.UNKNOWN
        assert "length < 16" in result.reason
