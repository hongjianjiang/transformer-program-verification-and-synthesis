package utils

import scala.sys.process._
import java.io.File

object Verify {

  // ----------------------------
  // small helpers
  // ----------------------------
  private def absPath(path: String): String = new File(path).getAbsolutePath

  /** If word is like "abba", turn into "a b b a". If already space-separated, keep it. */
  private def normalizeWord(word: String): String = {
    val w = word.trim
    if (w.isEmpty) w
    else if (w.contains(" ")) w
    else w.toCharArray.map(_.toString).mkString(" ")
  }

  // ----------------------------
  // Verdicts
  // ----------------------------
  /** Outcome of a property check. Only [[Verdict.Holds]] is a proof. */
  sealed trait Verdict
  object Verdict {
    /** Kind2 proved the property ("No counter example"). */
    case object Holds extends Verdict
    /** Newline-separated counterexample words, EOS markers removed. */
    final case class Fails(counterexamples: String) extends Verdict
    /** Kind2 did not decide (timeout, incomplete induction, crash). Never a proof. */
    final case class Unknown(reason: String) extends Verdict
  }

  /** Run a command in rasp-translation/, returning (exit code, stdout).
    * The Python tool exits 3 for an undecided check, so a nonzero exit code is
    * not by itself an error here; the output is classified by [[parseVerdict]].
    */
  private def runTool(cmd: Seq[String]): (Int, String) = {
    val dir = new File("rasp-translation")
    val out = new StringBuilder
    val err = new StringBuilder
    val code =
      try Process(cmd, dir).!(ProcessLogger(l => out.append(l).append('\n'), l => err.append(l).append('\n')))
      catch {
        case e: Exception =>
          throw new RuntimeException(s"Verification tool failed to run: ${e.getMessage}")
      }
    if (err.nonEmpty) System.err.print(err.toString)
    (code, out.toString.trim)
  }

  /** Classify the Python tool's output (protocol in rasptranslation/main.py).
    *
    * Counterexample lines win; then an explicit "Unknown:"; "No counter
    * example" is accepted as a proof only on a clean exit. Anything else is an
    * error rather than a guess.
    */
  def parseVerdict(exitCode: Int, out: String): Verdict = {
    val prefix = "Counter example: "
    val cexLines = out.linesIterator.map(_.trim).filter(_.startsWith(prefix)).toList
    val unknown = out.linesIterator.map(_.trim).find(_.startsWith("Unknown:"))
    if (cexLines.nonEmpty)
      Verdict.Fails(cexLines.map(_.stripPrefix(prefix).replace("__eos__", "").trim).mkString("\n"))
    else if (unknown.isDefined)
      Verdict.Unknown(unknown.get.stripPrefix("Unknown:").trim)
    else if (exitCode == 0 && out.linesIterator.exists(_.trim == "No counter example"))
      Verdict.Holds
    else
      throw new RuntimeException(s"Unexpected output from verification tool (exit $exitCode):\n$out")
  }

  /** Marker on example files that only supply an alphabet (crasp/examples/tomita-{3,5,6}). */
  val PlaceholderMarker = "STUB, not a reference program"

  /** Whether `path` is a placeholder rather than a program for its language. */
  def isPlaceholder(path: String): Boolean = {
    val f = new File(path)
    f.isFile && scala.util.Using.resource(scala.io.Source.fromFile(f))(_.mkString).contains(PlaceholderMarker)
  }

  /** A check involving a placeholder says nothing about the language: never Holds or Fails. */
  private def placeholderVerdict(paths: String*): Option[Verdict] =
    paths.find(isPlaceholder).map(p => Verdict.Unknown(s"$p is a placeholder, not a reference program"))

  private def runCommand(cmd: Seq[String]): Verdict = {
    val (code, out) = runTool(cmd)
    parseVerdict(code, out)
  }

  // ----------------------------
  // Word acceptance (special: accept prints "Accepted"/"Rejected" in your Python)
  // ----------------------------
  /**
   * Check if the given word is accepted by the C-RASP program (output rule true).
   *
   * This calls:
   *   poetry run main --config=config_example.toml accept <crasp> <output> "<a b c>"
   *
   * Supported Python outputs:
   *   - "Accepted" / "Rejected"
   *   - "True" / "False"
   */
  def accept(crasp: String, output: String, word: String): Boolean = {
    if (isPlaceholder(crasp))
      throw new RuntimeException(s"$crasp is a placeholder, not a reference program; cannot label words with it")
    val spaced = normalizeWord(word)

    val cmd = Seq(
      "poetry", "run", "main",
      "--config=config_example.toml",
      "accept",
      absPath(crasp),
      output,
      spaced
    )

    val (code, raw) = runTool(cmd)
    val out = raw.toLowerCase
    // Undecided runs print "Unknown: ..." and must not be read as a label.
    if (out.linesIterator.exists(_.trim.startsWith("unknown:")))
      throw new RuntimeException(s"Membership undecided by the verification tool:\n$raw")
    if (code != 0)
      throw new RuntimeException(s"Verification tool failed (exit $code):\n$raw")

    // Preferred: explicit accept/reject
    if (out.contains("accepted")) return true
    if (out.contains("rejected")) return false

    // Alternative: boolean print
    if (out == "true") return true
    if (out == "false") return false

    throw new RuntimeException(s"Unexpected output from accept:\n$raw")
  }

  // ----------------------------
  // Other checks (unchanged)
  // ----------------------------
  def check(crasp: String, output: String): Verdict = {
    placeholderVerdict(crasp).foreach(v => return v)
    val cmd = Seq("poetry", "run", "main", "--config=config_example.toml", "check", absPath(crasp), output)
    runCommand(cmd)
  }

  def equal(crasp1: String, output1: String, crasp2: String, output2: String): Verdict = {
    placeholderVerdict(crasp1, crasp2).foreach(v => return v)
    val cmd = Seq(
      "poetry", "run", "main", "--config=config_example.toml",
      "equal",
      absPath(crasp1), output1,
      absPath(crasp2), output2,
      "--num_cexs", "1"
    )
    runCommand(cmd)
  }

  def subset(crasp1: String, output1: String, crasp2: String, output2: String): Verdict = {
    placeholderVerdict(crasp1, crasp2).foreach(v => return v)
    val cmd = Seq(
      "poetry", "run", "main", "--config=config_example.toml",
      "subset",
      absPath(crasp1), output1,
      absPath(crasp2), output2,
      "--num_cexs", "1"
    )
    runCommand(cmd)
  }

  def disjoint(crasp1: String, output1: String, crasp2: String, output2: String): Verdict = {
    placeholderVerdict(crasp1, crasp2).foreach(v => return v)
    val cmd = Seq(
      "poetry", "run", "main", "--config=config_example.toml",
      "disjoint",
      absPath(crasp1), output1,
      absPath(crasp2), output2,
      "--num_cexs", "10"
    )
    runCommand(cmd)
  }

  def robustHamming(crasp: String, output: String, distance: Int, word: String): Verdict = {
    placeholderVerdict(crasp).foreach(v => return v)
    val cmd = Seq(
      "poetry", "run", "main", "--config=config_example.toml",
      "robust",
      absPath(crasp), output, "hamming", distance.toString,
      normalizeWord(word)
    )
    runCommand(cmd)
  }

  // ----------------------------
  // Lustre program generation (no verification)
  // ----------------------------
  /**
   * Return the Lustre program that the `equal`/`subset`/`disjoint` checks
   * verify, without running Kind2. `comparison` is one of "equal",
   * "subset", "disjoint".
   */
  def translateCompare(
      crasp1: String,
      output1: String,
      crasp2: String,
      output2: String,
      comparison: String = "equal",
      outFile: Option[String] = None
  ): String = {
    val base = Seq(
      "poetry", "run", "main",
      "translate_compare",
      absPath(crasp1), output1,
      absPath(crasp2), output2,
      s"--comparison=$comparison"
    )
    val cmd = outFile match {
      case Some(f) => base ++ Seq(s"--out=${absPath(f)}")
      case None    => base
    }

    val dir = new File("rasp-translation")
    try {
      Process(cmd, dir).!!
    } catch {
      case e: Exception =>
        throw new RuntimeException(s"Verification tool failed to run: ${e.getMessage}")
    }
  }

  // ----------------------------
  // CLI wrapper
  // ----------------------------
  private def report(verdict: Verdict): Unit = verdict match {
    case Verdict.Holds => println("Verification successful: Property holds.")
    case Verdict.Fails(cex) => println(s"Verification failed. Counter example: $cex")
    case Verdict.Unknown(reason) =>
      println(s"Verification inconclusive (UNKNOWN): $reason")
      System.exit(3)
  }

  def main(args: Array[String]): Unit = {
    if (args.length < 2) {
      println("Usage: Verify <command> <args...>")
      println("Commands: check, equal, subset, disjoint, robust, accept, translate_equal")
      System.exit(1)
    }

    val command = args(0)
    val rest = args.drop(1)

    try {
      command match {
        case "check" if rest.length == 2 =>
          report(check(rest(0), rest(1)))

        case "equal" if rest.length == 4 =>
          report(equal(rest(0), rest(1), rest(2), rest(3)))

        case "subset" if rest.length == 4 =>
          report(subset(rest(0), rest(1), rest(2), rest(3)))

        case "disjoint" if rest.length == 4 =>
          report(disjoint(rest(0), rest(1), rest(2), rest(3)))

        case "robust" if rest.length == 4 =>
          report(robustHamming(rest(0), rest(1), rest(2).toInt, rest(3)))

        case "accept" if rest.length == 3 =>
          val accepted = accept(rest(0), rest(1), rest(2))
          println(accepted)

        case "translate_equal" if rest.length == 4 || rest.length == 5 =>
          val out = if (rest.length == 5) Some(rest(4)) else None
          val lustre = translateCompare(rest(0), rest(1), rest(2), rest(3), "equal", out)
          out match {
            case Some(f) => println(s"Lustre program written to $f")
            case None    => println(lustre)
          }

        case _ =>
          println(s"Invalid command or arguments for '$command'")
          System.exit(1)
      }
    } catch {
      case e: Exception =>
        println(s"Error: ${e.getMessage}")
        System.exit(1)
    }
  }
}
