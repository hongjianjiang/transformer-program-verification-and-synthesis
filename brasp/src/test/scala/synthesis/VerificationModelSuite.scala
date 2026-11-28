package brasp.synthesis

import brasp.*
import java.nio.file.{Files, Path}

/** Regression: the summary circuit never samples the output at BOS, so a bad
  * language that contains only the empty word compiles to a circuit with no
  * reachable bad state. `VerificationModel` must refute such properties itself.
  */
class VerificationModelSuite extends munit.FunSuite:
  private val onlyEmpty =
    """alphabet a b
      |is_bos = bos
      |accept = is_bos
      |output accept""".stripMargin
  private val nothing =
    """alphabet a b
      |is_bos = bos
      |never = is_bos & !is_bos
      |output never""".stripMargin
  private val lastA =
    """alphabet a b
      |is_a = symbol a
      |accept = is_a
      |output accept""".stripMargin
  // Same as lastA on nonempty words, but also accepts the empty word.
  private val lastAOrEmpty =
    """alphabet a b
      |is_bos = bos
      |is_a = symbol a
      |accept = is_a | is_bos
      |output accept""".stripMargin

  private def file(dir: Path, name: String, text: String): String =
    val path = dir.resolve(name)
    Files.writeString(path, text + "\n")
    path.toString

  /** (exit code, whether the backend input was written) for each output kind. */
  private def verify(relation: String, left: String, right: Option[String], flags: String*): List[(Int, Boolean)] =
    val dir = Files.createTempDirectory("verification-model-")
    val l = file(dir, "left.brasp", left)
    val r = right.map(file(dir, "right.brasp", _)).getOrElse("-")
    for output <- List("model.aig", "bad.brasp") yield
      val target = dir.resolve(output)
      val code = VerificationModel.run(Array(relation, l, r, target.toString) ++ flags)
      (code, Files.exists(target))

  private val refuted = List.fill(2)((VerificationModel.EmptyWordCounterexample, false))
  private val compiled = List.fill(2)((0, true))

  test("the evaluator semantics the fix relies on: BOS decides the empty word") {
    assert(Brasp.accepts(BraspText.parse(onlyEmpty), Vector.empty))
    assert(!Brasp.accepts(BraspText.parse(onlyEmpty), Vector("a")))
    assert(!Brasp.accepts(BraspText.parse(lastA), Vector.empty))
    for n <- 1 to 4; w <- (0 until n).foldLeft(List(Vector.empty[String]))((ws, _) => for p <- ws; s <- List("a", "b") yield p :+ s) do
      assertEquals(Brasp.accepts(BraspText.parse(lastA), w), Brasp.accepts(BraspText.parse(lastAOrEmpty), w), w.mkString)
  }

  test("root cause: the summary circuit alone reports {empty word} as empty") {
    val model = DirectSummary.generate(BraspToLtl.translateProgram(BraspText.parse(onlyEmpty))).model
    val lines = new String(model, java.nio.charset.StandardCharsets.US_ASCII).split("\n")
    val latches = lines.head.split("\\s+")(3).toInt
    assertEquals(lines(1 + latches).trim, "0", "bad output is the constant false literal")
  }

  test("emptiness of a language that is exactly {empty word} is refuted") {
    assertEquals(verify("empty", onlyEmpty, None), refuted)
  }

  test("programs that differ only on the empty word are not equivalent") {
    assertEquals(verify("equivalent", onlyEmpty, Some(nothing)), refuted)
    assertEquals(verify("equivalent", nothing, Some(onlyEmpty)), refuted)
    assertEquals(verify("equivalent", lastAOrEmpty, Some(lastA)), refuted)
  }

  test("subset fails when only the left program accepts the empty word") {
    assertEquals(verify("subset", lastAOrEmpty, Some(lastA)), refuted)
    assertEquals(verify("subset", lastA, Some(lastAOrEmpty)), compiled)
  }

  test("properties that hold on the empty word still compile for the backend") {
    assertEquals(verify("empty", nothing, None), compiled)
    assertEquals(verify("equivalent", lastA, Some(lastA)), compiled)
    assertEquals(verify("equivalent", lastAOrEmpty, Some(lastAOrEmpty)), compiled)
  }

  test("--nonempty compares nonempty words only and leaves the empty word to the caller") {
    assertEquals(verify("empty", onlyEmpty, None, "--nonempty"), compiled)
    assertEquals(verify("equivalent", lastAOrEmpty, Some(lastA), "--nonempty"), compiled)
  }
