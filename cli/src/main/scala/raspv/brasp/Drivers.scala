package raspv.brasp

import java.nio.file.{Files, Path}
import java.util.concurrent.TimeUnit
import scala.collection.mutable
import scala.util.boundary, boundary.break
import scala.jdk.CollectionConverters.*
import scala.util.matching.Regex
import raspv.util.{Json, Proc}

/** The B-RASP solver routes other than ABC, one instance at a time (ports of
  * brasp/scripts/aalta_baseline.py, ltlf_solver_baseline.py, nusmv_baseline.py
  * and nusmv_circuit.py). Each returns the driver's JSON record; `status` is
  * empty, nonempty or a failure, and a witness, if any, is the accepted word. */
object Drivers:
  type Record = mutable.LinkedHashMap[String, Json]

  final case class Run(code: Int, seconds: Double, output: String)
  val Timeout = -999
  val MemoryLimitCode = -998

  private def now(): Double = System.nanoTime() / 1e9
  def round(x: Double, digits: Int): Double =
    java.math.BigDecimal(x).setScale(digits, java.math.RoundingMode.HALF_EVEN).doubleValue

  private def drain(in: java.io.InputStream): java.util.concurrent.FutureTask[String] =
    val t = java.util.concurrent.FutureTask[String](() => String(in.readAllBytes(), "UTF-8"))
    val th = Thread(t); th.setDaemon(true); th.start(); t

  /** A command with stdout and stderr merged; a timeout kills the process and
    * its descendants and returns -999 with the output so far. */
  def runCommand(command: List[String], timeout: Double, cwd: Option[Path] = None, input: Option[String] = None,
      memoryLimitKb: Option[Long] = None): Run =
    val start = now()
    val pb = ProcessBuilder(command.asJava).redirectErrorStream(true)
    cwd.foreach(d => pb.directory(d.toFile))
    if input.isEmpty then pb.redirectInput(ProcessBuilder.Redirect.from(java.io.File("/dev/null")))
    val p = pb.start()
    val out = drain(p.getInputStream)
    input.foreach { text =>
      val t = Thread(() =>
        try { val os = p.getOutputStream; os.write(text.getBytes("UTF-8")); os.close() }
        catch case _: java.io.IOException => ())
      t.setDaemon(true); t.start()
    }
    val hook = Thread(() => Proc.killTree(p))
    Runtime.getRuntime.addShutdownHook(hook)
    try
      var code: Option[Int] = None
      while code.isEmpty do
        val left = timeout - (now() - start)
        val step = math.max(0.01, math.min(1.0, left))
        if p.waitFor((step * 1000).toLong, TimeUnit.MILLISECONDS) then code = Some(p.exitValue)
        else if now() - start >= timeout then { Proc.killTree(p); p.waitFor(); code = Some(Timeout) }
        else if memoryLimitKb.exists(limit => treeRssKb(p) > limit) then
          Proc.killTree(p); p.waitFor(); code = Some(MemoryLimitCode)
      val c = code.get
      val text = try out.get(5, TimeUnit.SECONDS) catch case _: Exception => ""
      Run(c, now() - start, if c == MemoryLimitCode then "" else text)
    finally
      try Runtime.getRuntime.removeShutdownHook(hook) catch case _: IllegalStateException => ()

  /** Resident memory (KiB) of a process and its descendants, from ps. */
  def treeRssKb(p: Process): Long =
    val pids = (p.pid() :: p.descendants().iterator().asScala.map(_.pid()).toList).mkString(",")
    try
      val r = Proc.run(List("ps", "-o", "rss=", "-p", pids), Some(10.0))
      r.stdout.linesIterator.map(_.trim).filter(_.nonEmpty).flatMap(_.toLongOption).sum
    catch case _: Exception => 0L

  // BLACK, ABC and NuSMV recurse per nesting level; raise the stack limit
  // in a shell that then execs the solver (ignored where refused).
  val StackKb = 65520
  def withLargeStack(command: List[String]): List[String] =
    List("/bin/sh", "-c", s"""ulimit -s $StackKb 2>/dev/null; exec "$$@"""", "sh") ++ command

  val MemoryLimitKb: Long = (sys.env.get("RASP_MEMORY_LIMIT_GB").map(_.toDouble).getOrElse(6.0) * 1024 * 1024).toLong

  /** In a fresh process tree, with a large stack and the memory guard. */
  def runIsolated(command: List[String], stdin: Option[String], timeout: Double, cwd: Path): Run =
    runCommand(withLargeStack(command), timeout, Some(cwd), stdin, Some(MemoryLimitKb))

  def sha256(p: Path): String =
    java.security.MessageDigest.getInstance("SHA-256").digest(Files.readAllBytes(p)).map(b => f"${b & 0xff}%02x").mkString

  private def lastLines(s: String, n: Int): Json = Json.strs(s.strip.linesIterator.toList.takeRight(n))

  // -- the one-variable LTLf export ------------------------------------------

  def exportCommand(jar: Path, input: Path, heap: String): List[String] =
    List("java", s"-Xmx$heap", "-jar", jar.toString, input.toString, "--one-variable", "--ltlf")

  /** A failure status for the export step, or None when it succeeded. */
  def classifyExport(code: Int, output: String): Option[String] =
    val lower = output.toLowerCase
    if code == Timeout then Some("timeout")
    else if code != 0 then
      if List("exceed", "too large", "case split", "outofmemory").exists(lower.contains) then Some("size_limit")
      else Some("error")
    else None

  def alphabetOf(input: Path): List[String] =
    Files.readAllLines(input).asScala.find(_.startsWith("alphabet ")).map(_.drop("alphabet ".length).split("\\s+")
      .filter(_.nonEmpty).toList).getOrElse(throw IllegalArgumentException(s"$input declares no alphabet"))

  /** Mirrors LtlfExport.propositionNames. */
  def propositionNames(alphabet: List[String]): List[String] =
    val positional = alphabet.indices.map(i => s"sym$i").toList
    val preferred = alphabet.zip(positional).map((s, f) => if s.matches("[A-Za-z_][A-Za-z0-9_]*") then s else f)
    if preferred.distinct.length == preferred.length then preferred else positional

  /** Mirrors LtlfExport.bitWidth: m when the alphabet is all 2^m bit strings of length m. */
  def bitWidth(alphabet: List[String]): Option[Int] =
    val widths = alphabet.map(_.length).distinct
    if widths.length != 1 then None
    else
      val w = widths.head
      if !(0 < w && w < 31) || alphabet.exists(_.exists(c => c != '0' && c != '1')) then None
      else Option.when(alphabet.distinct.length == (1 << w))(w)

  private val evidenceLine = "^\\([a-zA-Z_]".r

  /** aaltaf's -e evidence as the accepted source word (the trace is reversed). */
  def parseAaltaWitness(output: String, alphabet: List[String]): Option[List[String]] =
    def isEvidence(l: String) = l.startsWith("((") || evidenceLine.findPrefixOf(l).isDefined
    def positives(line: String) = stripChars(line, "()").split(",").map(_.strip)
      .filter(t => t.nonEmpty && !t.startsWith("(!")).toList
    bitWidth(alphabet) match
      case Some(width) =>
        val lines = output.linesIterator.map(_.strip).filter(isEvidence).toList
        val letters = lines.dropRight(1).map { l =>
          val pos = positives(l).toSet
          (0 until width).map(k => if pos.contains(s"b$k") then "1" else "0").mkString
        }
        Some(letters.reverse)
      case None =>
        val toSymbol = propositionNames(alphabet).zip(alphabet).toMap
        val positions = mutable.ArrayBuffer.empty[String]
        val it = output.linesIterator.map(_.strip)
        while it.hasNext do
          val line = it.next()
          if isEvidence(line) then
            val symbols = positives(line).flatMap(toSymbol.get)
            if symbols.length == 1 then positions += symbols.head
            else if symbols.isEmpty then return Some(positions.toList.reverse) // the sentinel ends the word
            else return None
        Some(positions.toList.reverse)

  private def stripChars(s: String, chars: String): String =
    s.dropWhile(c => chars.indexOf(c) >= 0).reverse.dropWhile(c => chars.indexOf(c) >= 0).reverse

  /** Replay a witness through the B-RASP evaluator (scripts/witness_replay.py):
    * (accepted or None if inconclusive, how). */
  def replay(jar: Path, input: Path, witness: List[String], timeout: Double, heap: String = "4g"): (Option[Boolean], String) =
    val tmp = Files.createTempDirectory("witness-replay-")
    try
      // The translator also saves examples/brasp/<stem>.brasp under its working directory: keep that in tmp.
      val t = runSeparate(List("java", s"-Xmx$heap", "-Xss512m", "-jar", jar.toAbsolutePath.toString,
        input.toAbsolutePath.toString, "--brasp"), timeout, cwd = Some(tmp))
      if t.code == Timeout then return (None, "timeout")
      val prog = tmp.resolve(stem(input) + ".brasp")
      if t.code == 0 && t.stdout.stripLeading.startsWith("alphabet") then
        Files.writeString(prog, t.stdout)
        val words = tmp.resolve("word.txt")
        Files.writeString(words, witness.mkString(" ") + "\n")
        val e = runSeparate(List("java", s"-Xmx$heap", "-Xss512m", "-cp", jar.toString, "brasp.synthesis.EvaluateWords",
          prog.toString, words.toString, "--tokens"), timeout)
        if e.code == Timeout then return (None, "timeout")
        if e.code == 0 && (e.stdout.strip == "true" || e.stdout.strip == "false") then
          return (Some(e.stdout.strip == "true"), "brasp evaluator")
      val w = runSeparate(List("java", s"-Xmx$heap", "-Xss512m", "-jar", jar.toString, input.toString, "--word",
        witness.mkString(" ")), timeout)
      if w.code == Timeout then (None, "timeout")
      else if w.code == 0 then (Some(w.stdout.strip.endsWith("true")), "reference evaluator")
      else (None, "error: " + w.stderr.strip.linesIterator.toList.takeRight(1).mkString(" "))
    finally deleteTree(tmp)

  final case class Separate(code: Int, seconds: Double, stdout: String, stderr: String)

  /** subprocess.run with captured streams; -999 on a timeout. */
  def runSeparate(command: List[String], timeout: Double, cwd: Option[Path] = None): Separate =
    val start = now()
    try
      val r = Proc.run(command, Some(math.max(0.01, timeout)), Some(""), cwd = cwd)
      Separate(r.code, now() - start, r.stdout, r.stderr)
    catch case _: raspv.util.TimeoutExpired => Separate(Timeout, now() - start, "", "")

  def stem(p: Path): String =
    val n = p.getFileName.toString
    val i = n.lastIndexOf('.')
    if i > 0 then n.substring(0, i) else n

  def deleteTree(p: Path): Unit =
    if Files.exists(p) then
      Files.walk(p).iterator.asScala.toList.reverse.foreach(f => try Files.delete(f) catch case _: Exception => ())

  // -- aalta (aalta_baseline.py) ----------------------------------------------

  def classifyAalta(code: Int, output: String): String =
    val lower = output.toLowerCase
    if code == Timeout then "timeout"
    else if code != 0 then "error"
    else if "(?m)^\\s*unsat\\s*$".r.findFirstIn(lower).isDefined then "empty"
    else if "(?m)^\\s*sat\\s*$".r.findFirstIn(lower).isDefined then "nonempty"
    else "unknown"

  /** aalta_baseline.measure with --witness, then the witness replay. */
  def aalta(input: Path, jar: Path, aaltaf: Path, timeout: Double, heap: String = "4g"): Record =
    val record: Record = mutable.LinkedHashMap(
      "input" -> Json.str(input.getFileName.toString),
      "bytes" -> Json.num(Files.size(input)),
      "sha256" -> Json.str(sha256(input)),
      "timeout_seconds" -> Json.num(timeout))
    val started = now()
    val ex = runCommand(exportCommand(jar, input, heap), timeout)
    classifyExport(ex.code, ex.output) match
      case Some(failure) =>
        record ++= List("status" -> Json.str(failure), "stage" -> Json.str("export"), "detail" -> lastLines(ex.output, 1))
        return record
      case None =>
    val text = ex.output.strip.linesIterator.toList.last
    val remaining = timeout - (now() - started)
    if remaining <= 0 then
      record ++= List("status" -> Json.str("timeout"), "stage" -> Json.str("export"))
      return record
    val solved = runCommand(List(aaltaf.toString, "-e"), math.max(0.01, remaining), input = Some(text + "\n"))
    val status = classifyAalta(solved.code, solved.output)
    if Set("timeout", "error", "unknown").contains(status) then
      record ++= List("status" -> Json.str(status), "stage" -> Json.str("solve"),
        "export_seconds" -> Json.num(ex.seconds), "detail" -> lastLines(solved.output, 3))
      return record
    val total = now() - started
    if status == "nonempty" then
      record("witness") = parseAaltaWitness(solved.output, alphabetOf(input)).fold(Json.Null)(Json.strs)
    record ++= List("status" -> Json.str(status), "formula_bytes" -> Json.num(text.length.toLong),
      "export_seconds" -> Json.num(round(ex.seconds, 3)), "solve_seconds" -> Json.num(round(solved.seconds, 3)),
      "wall_seconds" -> Json.num(round(total, 3)), "repetitions" -> Json.num(1L))
    record.get("witness") match
      case Some(Json.Arr(ws)) if ws.nonEmpty =>
        val (accepted, how) = replay(jar, input, ws.map(_.str), timeout, heap)
        record("witness_accepted") = accepted.fold(Json.Null)(Json.Bool(_))
        record("witness_replay") = Json.str(how)
      case _ =>
    record

  // -- Lisa, Lydia, BLACK (ltlf_solver_baseline.py) ----------------------------

  private val token = "\\s+|->|[()!&|]|[A-Za-z_][A-Za-z0-9_]*".r
  val Operators = Set("X", "N", "U", "R", "F", "G")
  private val spelling = Map(
    "aalta" -> Map.empty[String, String],
    "black" -> Map("N" -> "wX", "true" -> "True", "false" -> "False"),
    "ltl2sat" -> Map.empty[String, String],
    "lisa" -> Map("X" -> "X[!]", "N" -> "X"),
    "lydia" -> Map("X" -> "X[!]", "N" -> "X"))

  /** Rewrite Aalta-syntax LTLf into the solver's syntax, token by token. */
  def translate(text: String, solver: String): String =
    val sp = spelling(solver)
    val out = StringBuilder()
    var pos = 0
    while pos < text.length do
      val m = token.findPrefixMatchOf(text.substring(pos)).getOrElse(
        throw IllegalArgumentException(s"unexpected character '${text.charAt(pos)}' at offset $pos"))
      var t = m.matched
      pos += t.length
      if sp.contains(t) then t = sp(t)
      else if solver == "lydia" && !Operators.contains(t) && t != "true" && t != "false" &&
          t.matches("[A-Za-z_][A-Za-z0-9_]*") && !t.matches("[a-z_][a-z0-9_]*") then
        t = "\"" + t + "\"" // Lydia's lexer only takes lowercase identifiers bare
      out ++= t
    out.toString

  def checkPropositions(alphabet: List[String]): Unit =
    val clash = Operators.intersect(propositionNames(alphabet).toSet)
    if clash.nonEmpty then
      throw IllegalArgumentException(s"propositions ${clash.toList.sorted.map(c => s"'$c'").mkString("[", ", ", "]")} " +
        "collide with LTLf operator letters")

  def classifyLtlf(solver: String, code: Int, output: String): String =
    val lower = output.toLowerCase
    if code == Timeout then "timeout"
    else if code != 0 && solver != "ltl2sat" then
      if List("bad_alloc", "out of memory", "outofmemory", "memory exhausted").exists(lower.contains) then "size_limit"
      else "error"
    else if solver == "lisa" || solver == "lydia" then
      if "(?m)^(emptiness: )?nonempty\\s*$".r.findFirstIn(lower).isDefined then "nonempty"
      else if "(?m)^(emptiness: )?empty\\s*$".r.findFirstIn(lower).isDefined then "empty"
      else "unknown"
    else if "(?m)^\\s*unsat(isfiable)?\\b".r.findFirstIn(lower).isDefined then "empty"
    else if "(?m)^\\s*sat(isfiable)?\\b".r.findFirstIn(lower).isDefined then "nonempty"
    else "unknown"

  /** BLACK's -m model as the accepted source word. */
  def parseBlackWitness(output: String, alphabet: List[String]): Option[List[String]] =
    val toSymbol = propositionNames(alphabet).zip(alphabet).toMap
    val positions = mutable.ArrayBuffer.empty[String]
    boundary:
      for m <- "(?m)^- t\\s*=\\s*\\d+: \\{(.*)\\}\\s*$".r.findAllMatchIn(output) do
        val symbols = m.group(1).split(",").map(_.strip).filter(_.nonEmpty).toList.flatMap(toSymbol.get)
        if symbols.length == 1 then positions += symbols.head
        else if symbols.isEmpty then break(Some(positions.toList.reverse))
        else break(None)
      Some(positions.toList.reverse)

  val DefaultBin: Path = Path.of(sys.props("user.home"), "opt", "ltlf-solvers", "prefix", "bin")

  /** ltlf_solver_baseline.measure for lisa, lydia or black (no witness). */
  def ltlf(input: Path, solver: String, jar: Path, bin: Path, aaltaf: Path, timeout: Double,
      heap: String = "4g"): Record =
    val record: Record = mutable.LinkedHashMap(
      "input" -> Json.str(input.getFileName.toString),
      "solver" -> Json.str(solver),
      "solver_flags" -> Json.str(""),
      "bytes" -> Json.num(Files.size(input)),
      "sha256" -> Json.str(sha256(input)),
      "timeout_seconds" -> Json.num(timeout))
    val alphabet = alphabetOf(input)
    checkPropositions(alphabet)
    val started = now()
    val ex = runCommand(exportCommand(jar, input, heap), timeout)
    classifyExport(ex.code, ex.output) match
      case Some(failure) =>
        record ++= List("status" -> Json.str(failure), "stage" -> Json.str("export"), "detail" -> lastLines(ex.output, 1))
        return record
      case None =>
    val text = translate(ex.output.strip.linesIterator.toList.last, solver)
    val remaining = timeout - (now() - started)
    if remaining <= 0 then
      record ++= List("status" -> Json.str("timeout"), "stage" -> Json.str("export"))
      return record
    val workdir = Files.createTempDirectory(s"$solver-")
    val solved =
      try
        val (command, onStdin) = solver match
          case "aalta" => (List(aaltaf.toString), true)
          case "black" => (List(bin.resolve("black").toString, "solve", "--finite", "-"), true)
          case "lisa"  => (List(bin.resolve("lisa").toString, "-ltlf", workdir.resolve("formula").toString), false)
          case "lydia" => (List(bin.resolve("lydia-empty").toString), true)
          case other   => throw IllegalArgumentException(other)
        if !onStdin then Files.writeString(workdir.resolve("formula"), text + "\n")
        runIsolated(command, if onStdin then Some(text + "\n") else None, remaining, workdir)
      finally deleteTree(workdir)
    val status = if solved.code == MemoryLimitCode then "memory_limit" else classifyLtlf(solver, solved.code, solved.output)
    if status != "empty" && status != "nonempty" then
      record ++= List("status" -> Json.str(status), "stage" -> Json.str("solve"),
        "export_seconds" -> Json.num(ex.seconds), "detail" -> lastLines(solved.output, 3))
      return record
    val total = now() - started
    record ++= List("status" -> Json.str(status), "formula_bytes" -> Json.num(text.length.toLong),
      "export_seconds" -> Json.num(round(ex.seconds, 3)), "solve_seconds" -> Json.num(round(solved.seconds, 3)),
      "wall_seconds" -> Json.num(round(total, 3)), "repetitions" -> Json.num(1L))
    record

  // -- NuSMV on the LTL formula (nusmv_baseline.py) ---------------------------

  private val Unary = Set("!", "X", "N", "F", "G")
  private val Precedence = Map("->" -> 1, "|" -> 2, "&" -> 3, "U" -> 4, "R" -> 4)

  /** Iterative shunting-yard parser: (nodes as (op, children), root). */
  def parseLtl(text: String): (Vector[(String, List[Int])], Int) =
    val nodes = mutable.ArrayBuffer.empty[(String, List[Int])]
    val values = mutable.ArrayBuffer.empty[Int]
    val operators = mutable.ArrayBuffer.empty[String]
    def reduce(): Unit =
      val op = operators.remove(operators.length - 1)
      val arity = if Unary.contains(op) then 1 else 2
      if values.length < arity then throw IllegalArgumentException(s"missing operand for $op")
      val children = values.takeRight(arity).toList
      values.remove(values.length - arity, arity)
      values += nodes.length
      nodes += ((op, children))
    var pos = 0
    var expecting = true
    while pos < text.length do
      val m = token.findPrefixMatchOf(text.substring(pos)).getOrElse(
        throw IllegalArgumentException(s"unexpected character at $pos"))
      val t = m.matched
      pos += t.length
      if !t.isBlank then
        if expecting then
          if Unary.contains(t) || t == "(" then operators += t
          else if Precedence.contains(t) || t == ")" then throw IllegalArgumentException(s"expected operand, got $t")
          else { values += nodes.length; nodes += ((t, Nil)); expecting = false }
        else if t == ")" then
          while operators.nonEmpty && operators.last != "(" do reduce()
          if operators.isEmpty then throw IllegalArgumentException("unmatched closing parenthesis")
          operators.remove(operators.length - 1)
        else if Precedence.contains(t) then
          while operators.nonEmpty && operators.last != "(" && (Unary.contains(operators.last) ||
              Precedence(operators.last) > Precedence(t) ||
              (Precedence(operators.last) == Precedence(t) && !Set("->", "U", "R").contains(t))) do reduce()
          operators += t
          expecting = true
        else throw IllegalArgumentException(s"expected operator, got $t")
    if expecting then throw IllegalArgumentException("missing final operand")
    while operators.nonEmpty do
      if operators.last == "(" then throw IllegalArgumentException("unclosed parenthesis")
      reduce()
    if values.length != 1 then throw IllegalArgumentException("invalid formula")
    (nodes.toVector, values.head)

  /** The finite-trace formula relativized to the active prefix, as an SMV model. */
  def ltlToSmv(text: String): (String, mutable.LinkedHashMap[String, String]) =
    val (nodes, root) = parseLtl(text)
    val names = mutable.LinkedHashMap.empty[String, String]
    for (op, children) <- nodes if children.isEmpty && op != "true" && op != "false" && !names.contains(op) do
      names(op) = s"p${names.size}"
    val output = StringBuilder()
    val pending = mutable.Stack[Either[String, Int]](Right(root))
    while pending.nonEmpty do
      pending.pop() match
        case Left(s) => output ++= s
        case Right(item) =>
          val (op, children) = nodes(item)
          if children.isEmpty then
            output ++= (op match { case "true" => "TRUE"; case "false" => "FALSE"; case o => names.getOrElse(o, o) })
          else
            val pieces: List[Either[String, Int]] = op match
              case "!" => List(Left("!("), Right(children(0)), Left(")"))
              case "X" | "N" | "F" | "G" =>
                val prefix = Map("X" -> "X(active & (", "N" -> "X(!active | (", "F" -> "F(active & (",
                  "G" -> "G(!active | (")(op)
                List(Left(prefix), Right(children(0)), Left("))"))
              case "U" | "R" =>
                val middle = if op == "U" then ") U (active & (" else ") V (!active | ("
                List(Left("(("), Right(children(0)), Left(middle), Right(children(1)), Left(")))"))
              case _ => List(Left("("), Right(children(0)), Left(s" $op "), Right(children(1)), Left(")"))
            pieces.reverse.foreach(pending.push)
    val model = List("MODULE main", "VAR", "  active : boolean;") ++ names.values.map(n => s"  $n : boolean;") ++
      List("INIT active", "TRANS !active -> !next(active)", "LTLSPEC !(F(!active) & (" + output + "));", "")
    (model.mkString("\n"), names)

  def classifyNusmv(code: Int, output: String, engine: String): String =
    if code == Timeout then "timeout"
    else if code != 0 then
      if "(?i)out of memory|bad_alloc|memory exhausted".r.findFirstIn(output).isDefined then "size_limit" else "error"
    else
      val verdicts = "(?m)^-- specification .* is (true|false)\\s*$".r.findAllMatchIn(output).map(_.group(1)).toList
      if verdicts == List("false") then "nonempty"
      else if verdicts == List("true") && engine == "bdd" then "empty"
      else if engine == "bmc" && output.contains("no counterexample found with bound") then "bound_limit"
      else "unknown"

  def nusmvWitness(output: String, names: collection.Map[String, String], alphabet: List[String]): Option[List[String]] =
    val symbols = alphabet.zip(propositionNames(alphabet)).collect { case (s, p) if names.contains(p) => names(p) -> s }
    val state = mutable.HashMap.empty[String, String]
    val word = mutable.ArrayBuffer.empty[String]
    boundary:
      for block <- output.split("-> State: [^\n]*<-").drop(1) do
        for m <- "(?m)^\\s*(\\w+) = (TRUE|FALSE)\\s*$".r.findAllMatchIn(block) do state(m.group(1)) = m.group(2)
        if state.get("active").contains("FALSE") then break(None)
        val present = symbols.collect { case (p, s) if state.get(p).contains("TRUE") => s }
        if present.isEmpty then break(if word.nonEmpty then Some(word.toList.reverse) else None)
        if present.length != 1 then break(None)
        word += present.head
      None

  def nusmvDefault(root: Path): Path =
    Proc.which("NuSMV").map(Path.of(_)).getOrElse(root.resolve("nusmv/bin/NuSMV"))

  /** nusmv_baseline.measure, one repetition; work files under workRoot. */
  def nusmv(source: Path, engine: String, jar: Path, nusmvBin: Path, timeout: Double, workRoot: Path,
      bound: Int = 100, heap: String = "4g"): Record =
    val alphabet = alphabetOf(source)
    checkPropositions(alphabet)
    if propositionNames(alphabet).toSet.intersect(Set("true", "false", "bos_marker")).nonEmpty then
      throw IllegalArgumentException("alphabet collides with reserved LTLf export names")
    val record: Record = mutable.LinkedHashMap(
      "input" -> Json.str(source.getFileName.toString), "solver" -> Json.str("nusmv"), "engine" -> Json.str(engine),
      "timeout_seconds" -> Json.num(timeout), "bound" -> (if engine == "bmc" then Json.num(bound.toLong) else Json.Null),
      "sha256" -> Json.str(sha256(source)))
    val work = workRoot.resolve("artifacts").resolve(engine).resolve(stem(source))
    Files.createDirectories(work)
    val samples = mutable.ArrayBuffer.empty[Json]
    locally {
      val start = now()
      val ex = runIsolated(exportCommand(jar, source.toAbsolutePath, heap), None, timeout, work)
      Files.writeString(work.resolve("export-0.log"), ex.output)
      classifyExport(ex.code, ex.output) match
        case Some(failure) =>
          record ++= List("status" -> Json.str(failure), "stage" -> Json.str("export"),
            "wall_seconds" -> Json.num(now() - start))
        case None =>
          val formula = ex.output.strip.linesIterator.toList.last
          Files.writeString(work.resolve("formula.ltlf"), formula + "\n")
          val (smv, names) = ltlToSmv(formula)
          Files.writeString(work.resolve("model.smv"), smv)
          Files.writeString(work.resolve("propositions.json"),
            "{\n" + names.map((k, v) => s"  ${Json.dumps(Json.str(k))}: ${Json.dumps(Json.str(v))}").mkString(",\n") +
              (if names.isEmpty then "}" else "\n}"))
          val encodeS = now() - start - ex.seconds
          val remaining = timeout - (now() - start)
          if remaining <= 0 then
            record ++= List("status" -> Json.str("timeout"), "stage" -> Json.str("encode"),
              "wall_seconds" -> Json.num(now() - start))
          else
            val commands = (if engine == "bdd" then "go\ncheck_ltlspec\n" else s"go_bmc\ncheck_ltlspec_bmc_inc -k $bound\n") +
              "quit\n"
            Files.writeString(work.resolve("commands.smv"), commands)
            val solved = runIsolated(List(nusmvBin.toString, "-s", "-source", "commands.smv", "model.smv"), None,
              remaining, work)
            Files.writeString(work.resolve("solver-0.log"), solved.output)
            val status = if solved.code == MemoryLimitCode then "memory_limit"
              else classifyNusmv(solved.code, solved.output, engine)
            val wall = now() - start
            val sample = List("status" -> Json.str(status), "export_seconds" -> Json.num(ex.seconds),
              "encode_seconds" -> Json.num(encodeS), "solve_seconds" -> Json.num(solved.seconds),
              "wall_seconds" -> Json.num(wall), "returncode" -> Json.num(solved.code.toLong))
            samples += Json.obj(sample*)
            record ++= sample
            record ++= List("stage" -> Json.str("solve"), "formula_bytes" -> Json.num(formula.length.toLong),
              "smv_bytes" -> Json.num(smv.length.toLong))
            if status == "nonempty" then
              record("witness") = nusmvWitness(solved.output, names, alphabet).fold(Json.Null)(Json.strs)
    }
    record("samples") = Json.Arr(samples.toList)
    record("repetitions") = Json.num(samples.length.toLong)
    val st = record("status").str
    if st == "empty" || st == "nonempty" then
      for key <- List("export_seconds", "encode_seconds", "solve_seconds", "wall_seconds") do
        record(key) = Json.num(round(record(key).num, 6))
    record

  // -- NuSMV on the direct circuit (nusmv_circuit.py) ------------------------

  /** Plain binary AIGER: (inputs, latch next literals, outputs, ands (lhs, rhs0, rhs1)). */
  def readAiger(data: Array[Byte]): (Int, Vector[Int], Vector[Int], Vector[(Int, Int, Int)]) =
    val newline = data.indexOf('\n'.toByte)
    val header = String(data, 0, newline, "ISO-8859-1").split("\\s+").toList
    if header.head != "aig" || header.length != 6 then
      throw IllegalArgumentException(s"expected a plain binary AIGER header 'aig M I L O A', got $header")
    val List(_, inputs, latches, outputs, ands) = header.tail.map(_.toInt): @unchecked
    var position = newline + 1
    def line(): Int =
      val end = data.indexOf('\n'.toByte, position)
      val fields = String(data, position, end - position, "ISO-8859-1").trim.split("\\s+")
      position = end + 1
      if fields.length != 1 then throw IllegalArgumentException("latch reset values / AIGER 1.9 sections are not supported")
      fields(0).toInt
    val latchNext = Vector.fill(latches)(line())
    val outs = Vector.fill(outputs)(line())
    def delta(): Int =
      var value = 0; var shift = 0
      var done = false
      while !done do
        val b = data(position) & 0xff
        position += 1
        value |= (b & 0x7f) << shift
        if b < 0x80 then done = true else shift += 7
      value
    val gates = (0 until ands).toVector.map { k =>
      val lhs = 2 * (inputs + latches + 1 + k)
      val rhs0 = lhs - delta()
      val rhs1 = rhs0 - delta()
      (lhs, rhs0, rhs1)
    }
    (inputs, latchNext, outs, gates)

  def aigerToSmv(data: Array[Byte]): String =
    val (inputs, latchNext, outputs, gates) = readAiger(data)
    if outputs.length != 1 then throw IllegalArgumentException(s"expected exactly one (bad) output, got ${outputs.length}")
    val firstLatch = inputs + 1
    val firstAnd = inputs + latchNext.length + 1
    def name(v: Int) = if v < firstLatch then s"i$v" else if v < firstAnd then s"l$v" else s"a$v"
    def literal(x: Int) = if x < 2 then (if x != 0 then "TRUE" else "FALSE") else (if (x & 1) != 0 then "!" else "") + name(x >> 1)
    val lines = mutable.ArrayBuffer("MODULE main")
    if inputs > 0 then
      lines += "IVAR"
      lines ++= (1 until firstLatch).map(v => s"  i$v : boolean;")
    lines += "VAR"
    lines ++= (firstLatch until firstAnd).map(v => s"  l$v : boolean;")
    lines += "  bad_seen : boolean;"
    if gates.nonEmpty then
      lines += "DEFINE"
      lines ++= gates.map((lhs, a, b) => s"  ${name(lhs >> 1)} := ${literal(a)} & ${literal(b)};")
    lines += "ASSIGN"
    for (successor, index) <- latchNext.zipWithIndex do
      val latch = name(firstLatch + index)
      lines ++= List(s"  init($latch) := FALSE;", s"  next($latch) := ${literal(successor)};")
    lines ++= List("  init(bad_seen) := FALSE;", s"  next(bad_seen) := ${literal(outputs(0))};", "INVARSPEC !bad_seen", "")
    lines.mkString("\n")

  def classifyCircuit(code: Int, raw: String, engine: String): String =
    if code == Timeout then "timeout"
    else if code != 0 then
      if "(?i)out of memory|bad_alloc|memory exhausted|stack overflow".r.findFirstIn(raw).isDefined then "size_limit"
      else "error"
    else
      val verdicts = "(?m)^-- invariant .* is (true|false)\\s*$".r.findAllMatchIn(raw).map(_.group(1)).toList
      if verdicts == List("true") then "empty"
      else if verdicts == List("false") then "nonempty"
      else if engine == "kind" && "(?i)no (proof or )?counterexample found with bound".r.findFirstIn(raw).isDefined then
        "bound_limit"
      else "unknown"

  /** nusmv_circuit.solve: compile the direct circuit, translate, run NuSMV. */
  def nusmvCircuit(input: Path, engine: String, jar: Path, nusmvBin: Path, timeout: Double, route: String = "direct-realizable",
      heap: String = "4g", stack: String = "512m", budget: Long = 1000000000000L, bound: Int = 10000): Record =
    val start = now()
    val tmp = Files.createTempDirectory("nusmv-circuit-")
    try
      val aig = tmp.resolve("model.aig")
      val compile = List("java", s"-Xmx$heap", s"-Xss$stack", s"-Ddirect.maxCellSymbols=$budget", "-cp",
        jar.toAbsolutePath.toString, "brasp.CircuitStudy", input.toString, route, aig.toString)
      val c = runSeparate(compile, timeout)
      var raw = c.stdout + c.stderr
      val record: Record = mutable.LinkedHashMap(
        "input" -> Json.str(input.getFileName.toString), "route" -> Json.str(route), "solver" -> Json.str("nusmv"),
        "engine" -> Json.str(engine), "bound" -> (if engine == "kind" then Json.num(bound.toLong) else Json.Null),
        "compile_wall_seconds" -> Json.num(round(c.seconds, 3)))
      if c.code == 0 then
        val t0 = now()
        val smv = tmp.resolve("model.smv")
        Files.writeString(smv, aigerToSmv(Files.readAllBytes(aig)))
        val script = tmp.resolve("commands.cmd")
        Files.writeString(script, (if engine == "bdd" then "go\ncheck_invar\n"
          else s"go_bmc\ncheck_invar_bmc_inc -a dual -s forward -k $bound\n") + "quit\n")
        record("translate_seconds") = Json.num(round(now() - t0, 3))
        record("smv_bytes") = Json.num(Files.size(smv))
        val s = runSeparate(withLargeStack(List(nusmvBin.toAbsolutePath.toString, "-source", script.toString, smv.toString)),
          timeout - (now() - start))
        record("solver_wall_seconds") = Json.num(round(s.seconds, 3))
        raw += "\n" + s.stdout + s.stderr
        record("status") = Json.str(classifyCircuit(s.code, raw, engine))
      else
        val lower = raw.toLowerCase
        record("status") = Json.str(if c.code == Timeout then "timeout"
          else if List("exceed", "too large", "outofmemory").exists(lower.contains) then "size_limit" else "error")
        record("stage") = Json.str("compile")
      record("wall_seconds") = Json.num(round(now() - start, 3))
      "header=aig (\\d+) (\\d+) (\\d+) (\\d+) (\\d+)".r.findFirstMatchIn(raw).foreach { m =>
        record("aig") = Json.obj(List("variables", "inputs", "latches", "outputs", "ands").zipWithIndex
          .map((k, i) => k -> Json.num(m.group(i + 1).toLong))*)
      }
      record("log") = Json.str(raw)
      record
    finally deleteTree(tmp)

  def json(r: Record): Json = Json.Obj(scala.collection.immutable.ListMap.from(r))
