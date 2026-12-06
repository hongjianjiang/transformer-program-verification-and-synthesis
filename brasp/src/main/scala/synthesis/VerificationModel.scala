package brasp.synthesis

import brasp.*
import java.nio.file.{Files, Path}

/** Emit the bad-language circuit consumed by the shared CLI's ABC backend, or,
  * when OUTPUT ends in `.brasp`, the bad-language program itself (for the
  * CLI's alternative verification routes). The property holds iff it is empty.
  *
  * The summary circuit only samples the output at ordinary positions, never at
  * BOS, so it cannot see the empty word. The empty word is therefore decided
  * here, with the evaluator's own semantics, before any backend runs: if the
  * bad language contains it, nothing is written and the exit code is
  * [[EmptyWordCounterexample]], with the witness reported on stderr.
  * With a trailing `--nonempty` flag the empty word is ignored (only nonempty
  * words are compared, as the CLI's `--nonempty` option requests).
  */
object VerificationModel:
  /** Exit code: the bad language contains the empty word (property refuted). */
  val EmptyWordCounterexample = 2

  def badProgram(relation: String, left: Program, right: => Program): Program = relation match
    case "empty" => left
    case "equivalent" => Inclusion.equivalenceCounterexampleProgram(left, right)
    case "subset" => Inclusion.counterexampleProgram(left, right)
    case other => throw IllegalArgumentException(s"unsupported relation: $other")

  /** Whether the bad language contains the empty word (the case the circuit misses). */
  def acceptsEmptyWord(bad: Program): Boolean = Brasp.accepts(bad, Vector.empty)

  /** The same question answered from the two programs separately, without the
    * composed bad-language program: a cross-check that costs no extra JVM.
    */
  def emptyWordViolates(relation: String, left: Program, right: => Program): Boolean =
    val l = Brasp.accepts(left, Vector.empty)
    relation match
      case "empty" => l
      case "subset" => l && !Brasp.accepts(right, Vector.empty)
      case "equivalent" => l != Brasp.accepts(right, Vector.empty)
      case other => throw IllegalArgumentException(s"unsupported relation: $other")

  def run(args: Array[String]): Int =
    val nonempty = args.length == 5 && args(4) == "--nonempty"
    require(args.length == 4 || nonempty, "expected RELATION LEFT RIGHT_OR_DASH OUTPUT.aig [--nonempty]")
    def read(path: String): Program =
      val text = Files.readString(Path.of(path))
      if path.endsWith(".json") then Brasp.fromJson(Json.parse(text)) else BraspText.parse(text)
    val left = read(args(1))
    lazy val right = read(args(2))
    val bad = badProgram(args(0), left, right)
    if !nonempty && (acceptsEmptyWord(bad) || emptyWordViolates(args(0), left, right)) then
      System.err.println("witness: (empty word)")
      return EmptyWordCounterexample
    if args(3).endsWith(".brasp") then
      Files.writeString(Path.of(args(3)), BraspText.render(bad) + "\n")
    else
      val model = DirectSummary.generate(BraspToLtl.translateProgram(bad), reduceRealizable = true)
      Files.write(Path.of(args(3)), model.model)
    0

  def main(args: Array[String]): Unit = System.exit(run(args))
