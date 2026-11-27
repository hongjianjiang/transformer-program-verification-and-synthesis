import utils.Verify
import utils.Verify.Verdict

/** Regression: the CEGIS loops (LsCegis, RunOptimize, RunCL) used to treat any
  * output without a counterexample as "verified", including Kind2 timeouts and
  * unknown answers. Only an explicit "No counter example" on a clean exit is a
  * proof now (protocol: crasp/rasp-translation/rasptranslation/main.py).
  */
class VerifyVerdictTest extends munit.FunSuite:
  test("explicit proof on a clean exit holds") {
    assertEquals(Verify.parseVerdict(0, "No counter example"), Verdict.Holds)
  }

  test("an undecided Kind2 run is UNKNOWN, never Holds") {
    assertEquals(Verify.parseVerdict(3, "Unknown: Kind2 did not decide the property"),
      Verdict.Unknown("Kind2 did not decide the property"))
    assertEquals(Verify.parseVerdict(0, "Unknown: timeout"), Verdict.Unknown("timeout"))
  }

  test("a proof line with a failing exit code is not trusted") {
    intercept[RuntimeException](Verify.parseVerdict(3, "No counter example"))
  }

  test("empty or unrecognised output is an error, not a proof") {
    intercept[RuntimeException](Verify.parseVerdict(0, ""))
    intercept[RuntimeException](Verify.parseVerdict(0, "Traceback (most recent call last): ..."))
  }

  test("counterexamples are collected and EOS markers removed") {
    assertEquals(Verify.parseVerdict(0, "Counter example: a b __eos__\nCounter example: b __eos__"),
      Verdict.Fails("a b\nb"))
  }
