package raspv

import java.io.{OutputStream, PrintStream}
import java.nio.charset.StandardCharsets.UTF_8
import java.nio.file.{Files, Path}
import java.util.concurrent.TimeUnit
import scala.collection.mutable
import scala.jdk.CollectionConverters.*
import scala.util.boundary, boundary.break
import raspv.brasp.Drivers
import raspv.crasp.{Chc, ChcError, CompileError, Comparison, LustreProperty, Parser, Properties, PyOrdering, Transformer}
import raspv.util.{Json, Proc, PyRandom, TimeoutExpired}

/** The `rasp` command line: learning, synthesis, evaluation, translation,
  * compilation and verification for B-RASP and C-RASP. The learners,
  * evaluators and the B-RASP compiler live in the brasp and crasp sbt
  * projects and run in JVMs of their own; the C-RASP translations (Lustre,
  * Horn clauses, transformer weights) and the solver drivers run here. */
object Cli:
  val Languages = List("brasp", "crasp")
  val CircuitRoutes = List("direct-support", "direct-realizable", "one-variable", "one-variable-shared",
    "one-variable-realizable")
  val LtlfRoutes = List("aalta", "lydia", "lisa", "black")
  val NusmvRoutes = List("nusmv-bdd", "nusmv-bmc")
  val NusmvCircuitRoutes = List("nusmv-circuit-bdd", "nusmv-circuit-kind")
  val BraspRoutes: List[String] = "circuit" :: CircuitRoutes ++ LtlfRoutes ++ NusmvRoutes ++ NusmvCircuitRoutes
  val CraspRoutes = List("kind2", "kind2-ts", "chc", "eldarica", "z3")
  val CraspRouteHelp = "kind2 (default): Lustre -> Kind2; kind2-ts: the Horn-clause transition system as one " +
    "Lustre node -> Kind2; chc: Horn clauses -> Eldarica and Z3 (Spacer) in parallel, first answer wins; " +
    "eldarica / z3: Horn clauses -> that solver only"
  /** brasp.synthesis.VerificationModel exit code: the bad language contains the empty word. */
  val EmptyWordCounterexample = 2

  /** The repository: -Draspv.root (set by the rasp script), RASPV_ROOT, or the
    * nearest folder above this jar that holds brasp/ and crasp/. */
  lazy val Root: Path =
    sys.props.get("raspv.root").orElse(sys.env.get("RASPV_ROOT")).map(p => Path.of(p).toAbsolutePath.normalize)
      .getOrElse {
        val start =
          try Path.of(Cli.getClass.getProtectionDomain.getCodeSource.getLocation.toURI).toAbsolutePath
          catch case _: Exception => Path.of("").toAbsolutePath
        Iterator.iterate(start)(_.getParent).takeWhile(_ != null)
          .find(p => Files.isRegularFile(p.resolve("brasp/build.sbt")) && Files.isDirectory(p.resolve("crasp")))
          .getOrElse(Path.of("").toAbsolutePath)
      }

  /** Where verdicts and diagnostics go; synthesis silences its verify calls. */
  final class Out(val out: PrintStream, val err: PrintStream):
    def println(s: String): Unit = { out.println(s); out.flush() }
    def eprint(s: String): Unit = { err.print(s); err.flush() }
    def eprintln(s: String): Unit = { err.println(s); err.flush() }
  object Out:
    val std = Out(System.out, System.err)
    lazy val quiet: Out =
      val nul = PrintStream(OutputStream.nullOutputStream())
      Out(nul, nul)

  // -- argument parsing --------------------------------------------------------

  /** argparse's `Path(value).expanduser().resolve()`. */
  def absolute(value: String): String =
    val home = sys.props("user.home")
    val expanded =
      if value == "~" then home
      else if value.startsWith("~/") then home + value.substring(1)
      else value
    def real(p: Path): Path =
      try p.toRealPath()
      catch case _: java.io.IOException =>
        val parent = p.getParent
        if parent == null then p else real(parent).resolve(p.getFileName)
    real(Path.of(expanded).toAbsolutePath.normalize).toString

  def int(value: String): Any = value.strip.toInt
  def nonnegative(value: String): Any =
    val n = value.strip.toInt
    if n < 0 then throw Args.TypeError("must be nonnegative")
    n
  def positive(value: String): Any =
    val n = nonnegative(value).asInstanceOf[Int]
    if n == 0 then throw Args.TypeError("must be positive")
    n

  def parser(): Args.Parser =
    val p = Args.Parser("rasp", "B-RASP and C-RASP learning and verification")
    p.subcommands("action")
    for name <- List("build", "test") do
      val cmd = p.command(name, s"$name one or both Scala projects")
      cmd.positional("language", choices = Languages :+ "all", optional = true, default = "all")
    for language <- Languages do
      val lang = p.command(language, s"${language.toUpperCase} tools")
      lang.subcommands("operation")
      val learn = lang.command("learn", "learn from +,word / -,word samples")
      learn.option("--data", required = true, typeName = "absolute", conv = absolute)
      learn.option("--alphabet", "comma-separated symbols", required = true)
      learn.option("--out", required = true, typeName = "absolute", conv = absolute)
      learn.option("--seed", default = 0, typeName = "int", conv = int)
      learn.option("--iters", default = 20000, typeName = "nonnegative", conv = nonnegative)
      learn.option("--restarts", default = 4, typeName = "positive", conv = positive)
      if language == "brasp" then
        learn.option("--slots", default = 6, typeName = "positive", conv = positive)
        learn.option("--depth", default = 2, typeName = "nonnegative", conv = nonnegative)
        learn.flag("--tokens")
        learn.option("--threads", "parallel sample scoring (default 1; the result does not depend on it)",
          default = 1, typeName = "positive", conv = positive)
        learn.switch("--balanced", true, "weight errors by class size during search (default: on)")
      else
        learn.option("--bools", "auxiliary Boolean rules, excluding Out", default = 4, typeName = "nonnegative",
          conv = nonnegative)
        learn.option("--counts", default = 3, typeName = "nonnegative", conv = nonnegative)
        learn.flag("--allow-past-recursion", "allow rules that depend on themselves at an earlier position " +
          "through #<; such programs have no fixed-depth transformer")
      val synth = lang.command("synthesize", "learn, verify against a reference, add the counterexample to " +
        "the data, and repeat until PROVED")
      synth.option("--data", "initial +,word / -,word samples", required = true, typeName = "absolute", conv = absolute)
      synth.option("--alphabet", "comma-separated single-character symbols", required = true)
      synth.option("--reference", "program defining the target language", required = true, typeName = "absolute",
        conv = absolute)
      synth.option("--out", "final learned program", required = true, typeName = "absolute", conv = absolute)
      synth.option("--rounds", "maximum learn-verify rounds (default 10)", default = 10, typeName = "positive",
        conv = positive)
      synth.option("--log", "write one JSON line per round to this file", typeName = "absolute", conv = absolute)
      synth.option("--seed", default = 0, typeName = "int", conv = int)
      synth.option("--iters", default = 20000, typeName = "nonnegative", conv = nonnegative)
      synth.option("--restarts", default = 4, typeName = "positive", conv = positive)
      synth.option("--timeout", "seconds per verification call", default = 120, typeName = "positive", conv = positive)
      synth.option("--unknown-retries", "after an UNKNOWN verification, learn again with the next seed at most " +
        "this many times before giving up (default 2; 0 stops at the first UNKNOWN)", default = 2,
        typeName = "nonnegative", conv = nonnegative)
      synth.flag("--no-counterexamples", "ablation: never add a counterexample to the samples, so that every " +
        "round only changes the seed (reseed-only baseline for the synthesis loop)")
      if language == "brasp" then
        synth.option("--slots", default = 6, typeName = "positive", conv = positive)
        synth.option("--depth", default = 2, typeName = "nonnegative", conv = nonnegative)
        synth.switch("--balanced", true)
        synth.option("--threads", default = 1, typeName = "positive", conv = positive)
        synth.flag("--nonempty", "ignore the empty word when verifying")
      else
        synth.option("--bools", default = 4, typeName = "nonnegative", conv = nonnegative)
        synth.option("--counts", default = 3, typeName = "nonnegative", conv = nonnegative)
        synth.option("--route", CraspRouteHelp, default = "kind2", choices = CraspRoutes)
        synth.flag("--allow-past-recursion", "allow rules that depend on themselves at an earlier position " +
          "through #<; such programs have no fixed-depth transformer")
      val evaluate = lang.command("eval", "evaluate a concrete word")
      evaluate.positional("input", typeName = "absolute", conv = absolute)
      evaluate.positional("word", "quote the empty word as \"\"")
      val score = lang.command("score", "accuracy of a program on a +,word / -,word dataset")
      score.positional("input", typeName = "absolute", conv = absolute)
      score.positional("data", typeName = "absolute", conv = absolute)
      score.flag("--json", "print a JSON summary instead of text")
      val translate = lang.command("translate", "translate to LTL (B-RASP) or Lustre (C-RASP)")
      translate.positional("input", typeName = "absolute", conv = absolute)
      if language == "crasp" then
        val compile = lang.command("compile", "compile to softmax-transformer weights (Yang and Chiang " +
          "construction) and check them against the evaluator")
        compile.positional("input", typeName = "absolute", conv = absolute)
        compile.option("--out", "write the weights to this .npz file", typeName = "absolute", conv = absolute)
        compile.option("--output-rule", default = "Out")
        compile.option("--check-length", "compare with the evaluator on every word up to this length (default 8)",
          default = 8, typeName = "nonnegative", conv = nonnegative)
        compile.option("--random-words", "also compare on this many random longer words (default 50)",
          default = 50, typeName = "nonnegative", conv = nonnegative)
        compile.option("--max-length", "maximum length of the random words (default 300)", default = 300,
          typeName = "positive", conv = positive)
        compile.option("--seed", default = 0, typeName = "int", conv = int)
        for command <- List(evaluate, score, translate) do command.option("--output-rule", default = "Out")
      val verify = lang.command("verify", "verify a property using ABC or Kind2")
      val relations = if language == "brasp" then List("empty", "equivalent", "subset")
        else List("check", "equivalent", "subset", "disjoint")
      verify.positional("relation", choices = relations)
      verify.positional("input", "left-hand program", typeName = "absolute", conv = absolute)
      verify.positional("other", "right-hand program for a binary relation", typeName = "absolute", conv = absolute,
        optional = true)
      verify.option("--timeout", "seconds, excluding automatic build", default = 120, typeName = "positive",
        conv = positive)
      if language == "brasp" then
        verify.option("--abc", "ABC executable (default: ABC_BIN, workspace abc/abc, or PATH)", default = defaultAbc)
        verify.flag("--nonempty", "compare nonempty words only (default: the empty word, accepted or rejected " +
          "at BOS, is part of the language)")
        verify.option("--route", "circuit (default): B-RASP -> 2LTL -> direct circuit -> ABC; " +
          "direct-*/one-variable*: other circuit encodings -> ABC; aalta/lydia/lisa/black: one-variable LTLf -> " +
          "LTLf solver; nusmv-bdd/nusmv-bmc: one-variable LTL -> NuSMV; nusmv-circuit-bdd/-kind: direct circuit " +
          "-> NuSMV BDD / k-induction", default = "circuit", choices = BraspRoutes)
      else
        verify.option("--output-rule", default = "Out")
        verify.option("--other-output-rule", default = "Out")
        verify.option("--config", "Kind2 TOML configuration", typeName = "absolute", conv = absolute)
        verify.option("--kind2", "Kind2 executable; overrides --config (default: KIND2_BIN, workspace " +
          "kind2/bin/kind2, or PATH)")
        verify.option("--route", CraspRouteHelp, default = "kind2", choices = CraspRoutes)
        verify.option("--eldarica", "Eldarica executable (default: ELDARICA_BIN, workspace eldarica/eld, or PATH)")
        verify.option("--z3", "Z3 executable for the chc and z3 routes (default: Z3_BIN or PATH)")
    p

  def defaultAbc: String =
    val local = Root.resolve("abc/abc")
    sys.env.getOrElse("ABC_BIN", if Files.isRegularFile(local) then local.toString else "abc")

  // -- builds ------------------------------------------------------------------

  private def suffix(name: String): String =
    val i = name.lastIndexOf('.')
    if i <= 0 || i == name.length - 1 then "" else name.substring(i)

  /** (relative path, mtime ns, size) of every build input of an sbt project. */
  def sourceStamp(project: Path): List[(String, Long, Long)] =
    val files = mutable.ArrayBuffer(project.resolve("build.sbt"))
    for (folder, suffixes) <- List(("src/main", Set(".scala", ".java")), ("project", Set(".sbt", ".scala", ".properties"))) do
      val dir = project.resolve(folder)
      if Files.isDirectory(dir) then
        val walk = Files.walk(dir)
        try
          files ++= walk.iterator.asScala.filter { f =>
            Files.isRegularFile(f) && suffixes.contains(suffix(f.getFileName.toString)) &&
              !project.relativize(f).iterator.asScala.exists(_.toString == "target")
          }
        finally walk.close()
    def parts(f: Path) = project.relativize(f).iterator.asScala.map(_.toString).toList
    given Ordering[List[String]] = Ordering.Implicits.seqOrdering(using PyOrdering)
    files.toList.sortBy(parts).map { f =>
      (project.relativize(f).toString, Files.getLastModifiedTime(f).to(TimeUnit.NANOSECONDS), Files.size(f))
    }

  private def stampJson(stamp: List[(String, Long, Long)]): Json =
    Json.Arr(stamp.map((p, m, s) => Json.Arr(List(Json.str(p), Json.num(m), Json.num(s)))))

  /** Run an sbt command whose output goes to `out.err`; returns the exit code
    * and, with keepStdout, the captured stdout instead of echoing it. */
  private def runToErr(command: List[String], cwd: Path, out: Out, keepStdout: Boolean): (Int, String) =
    val pb = ProcessBuilder(command.asJava).directory(cwd.toFile).redirectInput(ProcessBuilder.Redirect.INHERIT)
    val p = pb.start()
    val captured = StringBuilder()
    def pump(in: java.io.InputStream, keep: Boolean): Thread =
      val t = Thread { () =>
        val reader = java.io.BufferedReader(java.io.InputStreamReader(in, UTF_8))
        var line = reader.readLine()
        while line != null do
          if keep then captured.synchronized(captured.append(line).append('\n'))
          else out.eprintln(line)
          line = reader.readLine()
      }
      t.setDaemon(true); t.start(); t
    val threads = List(pump(p.getInputStream, keepStdout), pump(p.getErrorStream, false))
    val hook = Thread(() => Proc.killTree(p))
    Runtime.getRuntime.addShutdownHook(hook)
    try
      val code = p.waitFor()
      threads.foreach(_.join())
      (code, captured.toString)
    finally try Runtime.getRuntime.removeShutdownHook(hook) catch case _: IllegalStateException => ()

  /** The runtime classpath of brasp or crasp, cached until a build input changes. */
  def classpath(language: String, force: Boolean = false, out: Out = Out.std): String =
    val project = Root.resolve(language)
    val cache = project.resolve("target/rasp-cli-classpath.json")
    val stamp = sourceStamp(project)
    def exists(cp: String) = cp.split(java.io.File.pathSeparator).forall(x => Files.exists(Path.of(x)))
    val cached =
      if force || !Files.exists(cache) then None
      else
        val stored = Json.parse(Files.readString(cache))
        val cp = stored("classpath").str
        Option.when(stored("stamp") == Json.parse(Json.dumps(stampJson(stamp))) && exists(cp))(cp)
    cached.getOrElse {
      val (code, stdout) = runToErr(List("sbt", "-batch", "-no-colors", "compile", "export Runtime / fullClasspath"),
        project, out, keepStdout = true)
      out.eprint(stdout)
      if code != 0 then throw RuntimeException(s"$language build failed (exit $code)")
      val candidates = stdout.linesIterator.map(_.strip.stripPrefix("[info] "))
        .filter(l => l.startsWith("/") && exists(l)).toList
      if candidates.isEmpty then throw RuntimeException("sbt did not return a runtime classpath")
      val cp = candidates.last
      Files.createDirectories(cache.getParent)
      Files.writeString(cache, Json.dumps(Json.obj("stamp" -> stampJson(stamp), "classpath" -> Json.str(cp))))
      cp
    }

  /** The java launcher for the brasp/crasp JVMs (-Draspv.java overrides it in tests). */
  def javaBin: String = sys.props.getOrElse("raspv.java", "java")

  def jvm(language: String, main: String, args: Seq[Any], out: Out = Out.std): List[String] =
    List(javaBin, "-Xss16m", "-cp", classpath(language, out = out), main) ++ args.map(_.toString)

  /** The brasp assembly jar used by the baseline drivers; rebuilt when any source is newer. */
  def braspJar(out: Out = Out.std): Path =
    val project = Root.resolve("brasp")
    val jar = project.resolve("target/scala-3.5.1/brasp-verification.jar")
    val newest = sourceStamp(project).map(_._2).max
    if !Files.isRegularFile(jar) || Files.getLastModifiedTime(jar).to(TimeUnit.NANOSECONDS) < newest then
      val (code, _) = runToErr(List("sbt", "-batch", "-no-colors", "assembly"), project, out, keepStdout = false)
      if code != 0 then throw RuntimeException("brasp assembly failed")
    jar

  // -- learning and scoring ------------------------------------------------------

  final case class LearnArgs(language: String, data: String, alphabet: String, out: String, seed: Int, iters: Int,
      restarts: Int, slots: Int = 6, depth: Int = 2, tokens: Boolean = false, threads: Int = 1,
      balanced: Boolean = true, bools: Int = 4, counts: Int = 3, allowPastRecursion: Boolean = false)

  def learnCommand(a: LearnArgs, out: Out = Out.std): List[String] =
    if a.language == "brasp" then
      val options = mutable.ArrayBuffer.empty[String]
      for (name, value) <- List("data" -> a.data, "alphabet" -> a.alphabet, "out" -> a.out, "seed" -> a.seed,
          "iters" -> a.iters, "restarts" -> a.restarts, "slots" -> a.slots, "depth" -> a.depth) do
        options ++= List("--" + name, value.toString)
      if a.threads != 1 then options ++= List("--threads", a.threads.toString)
      if a.tokens then options += "--tokens"
      if !a.balanced then options += "--no-balanced"
      jvm("brasp", "brasp.synthesis.RunSynthesis", options.toList, out)
    else
      jvm("crasp", "cli.DatasetLearning", List(a.data, a.alphabet, a.out, a.seed, a.iters, a.restarts, a.bools,
        a.counts) ++ (if a.allowPastRecursion then List("--allow-past-recursion") else Nil), out)

  /** Python's str.splitlines. */
  def splitlines(text: String): List[String] =
    if text.isEmpty then Nil
    else
      val parts = text.split("\r\n|[\n\r\u000b\u000c\u001c\u001d\u001e\u0085  ]", -1).toList
      if parts.last.isEmpty then parts.init else parts

  /** +,word / -,word lines (the learners' format) as (word, label). */
  def readDataset(path: String): List[(String, Boolean)] =
    splitlines(Files.readString(Path.of(path))).zipWithIndex.flatMap { (raw, i) =>
      val line = raw.strip
      if line.isEmpty then None
      else if !(line.startsWith("+,") || line.startsWith("-,")) then
        throw IllegalArgumentException(s"$path:${i + 1}: expected +,word or -,word")
      else Some((line.substring(2).strip, line.head == '+'))
    }

  /** Accuracy overall and per length bucket (powers of two). */
  def summarizeScores(rows: List[(String, Boolean)], predictions: List[Boolean]): Json =
    if rows.length != predictions.length then
      throw RuntimeException(s"evaluator returned ${predictions.length} answers for ${rows.length} words")
    val buckets = mutable.LinkedHashMap.empty[String, (Int, Int)]
    for ((word, label), predicted) <- rows.zip(predictions) do
      val n = word.codePointCount(0, word.length)
      val bits = 32 - Integer.numberOfLeadingZeros(n)
      val key = if n == 0 then "0" else s"${1 << (bits - 1)}-${(1 << bits) - 1}"
      val (total, correct) = buckets.getOrElse(key, (0, 0))
      buckets(key) = (total + 1, correct + (if predicted == label then 1 else 0))
    val correct = buckets.values.map(_._2).sum
    val order = buckets.keys.toList.sortBy(_.split("-")(0).toInt)
    Json.obj(
      "words" -> Json.num(rows.length.toLong),
      "correct" -> Json.num(correct.toLong),
      "accuracy" -> Json.num(if rows.nonEmpty then correct.toDouble / rows.length else 1.0),
      "false_positives" -> Json.num(rows.zip(predictions).count { case ((_, y), p) => p && !y }.toLong),
      "false_negatives" -> Json.num(rows.zip(predictions).count { case ((_, y), p) => y && !p }.toLong),
      "by_length" -> Json.Obj(scala.collection.immutable.ListMap.from(order.map { k =>
        k -> Json.obj("words" -> Json.num(buckets(k)._1.toLong),
          "accuracy" -> Json.num(buckets(k)._2.toDouble / buckets(k)._1))
      })))

  /** Python's f"{x:.nf}": the exact binary value rounded half to even. */
  def fixed(x: Double, digits: Int): String =
    java.math.BigDecimal(x).setScale(digits, java.math.RoundingMode.HALF_EVEN).toPlainString

  private def withWordsFile[A](words: Seq[String])(body: Path => A): A =
    val file = Files.createTempFile("tmp", ".txt")
    try
      Files.writeString(file, words.map(_ + "\n").mkString)
      body(file)
    finally Files.deleteIfExists(file)

  def scoreDataset(language: String, input: String, data: String, outputRule: String, asJson: Boolean): Int =
    val rows = readDataset(data)
    val result = withWordsFile(rows.map(_._1)) { words =>
      val command =
        if language == "brasp" then jvm("brasp", "brasp.synthesis.EvaluateWords", List(input, words))
        else jvm("crasp", "cli.EvaluateWords", List(input, outputRule, words))
      Proc.run(command, cwd = Some(Root.resolve(language)), stderrToParent = true)
    }
    if result.code != 0 then throw RuntimeException(s"evaluator failed (exit ${result.code})")
    val answers = result.stdout.split("\\s+").filter(_.nonEmpty).toList
    if answers.exists(a => a != "true" && a != "false") then
      throw RuntimeException("evaluator printed something other than true/false")
    val summary = summarizeScores(rows, answers.map(_ == "true"))
    if asJson then println(Json.dumps(summary))
    else
      println(s"accuracy ${fixed(summary("accuracy").num, 4)} (${summary("correct").int}/${summary("words").int}), " +
        s"FP ${summary("false_positives").int}, FN ${summary("false_negatives").int}")
      for (key, bucket) <- summary("by_length").obj do
        println(f"  len $key%9s: ${fixed(bucket("accuracy").num, 4)} (${bucket("words").int})")
    0

  // -- B-RASP verification -----------------------------------------------------

  final case class VerifyArgs(language: String, relation: String, input: String, other: Option[String], timeout: Int,
      route: String, abc: String = "abc", nonempty: Boolean = false, outputRule: String = "Out",
      otherOutputRule: String = "Out", config: Option[String] = None, kind2: Option[String] = None,
      eldarica: Option[String] = None, z3: Option[String] = None, operation: String = "verify")

  /** Exit code and, for NOT PROVED, the counterexample word when one was decoded. */
  final case class Verdict(code: Int, witness: Option[List[String]] = None)

  private def now(): Double = System.nanoTime() / 1e9

  def classifyAbc(code: Int, text: String): (String, Int) =
    if code != 0 then ("UNKNOWN", 3)
    else if "\\bProperty proved\\b".r.findFirstIn(text).isDefined then ("PROVED", 0)
    else if "(?i)Output \\d+ of miter .* was asserted|counter-example".r.findFirstIn(text).isDefined then ("NOT PROVED", 2)
    else ("UNKNOWN", 3)

  def runAbc(abc: String, directory: Path, deadline: Double, out: Out): (String, Int) =
    val solved = Proc.run(List(abc, "-c", "read_aiger model.aig; scleanup; dc2; pdr; print_status; write_cex -n cex.txt"),
      Some(math.max(.001, deadline - now())), cwd = Some(directory))
    out.eprint(solved.stdout + solved.stderr)
    classifyAbc(solved.code, solved.stdout + solved.stderr)

  /** Decode ABC's counterexample (write_cex -n) into a word: one frame per
    * position, the symbol index bit-blasted over the inputs (absent inputs are
    * 0), the symbol table in the AIGER comment section. */
  def abcWitness(directory: Path): Option[List[String]] =
    val cex = directory.resolve("cex.txt")
    if !Files.isRegularFile(cex) then return None
    val data = Files.readAllBytes(directory.resolve("model.aig"))
    val marker = "\nc\n".getBytes(UTF_8)
    val at = data.indices.find(i => i + marker.length <= data.length && marker.indices.forall(k => data(i + k) == marker(k)))
    val comment = at.fold(data)(i => data.drop(i + marker.length))
    val text = String(comment.map(b => if b >= 0 then b.toChar else '�'))
    val table = mutable.HashMap.empty[Int, String]
    val entry = "symbol = (\\d+) represents input symbol '(.*)' ".r
    for line <- splitlines(text) do
      entry.findPrefixMatchOf(line).foreach(m => table(m.group(1).toInt) = m.group(2))
    var length: Option[Int] = None
    val bits = mutable.HashMap.empty[Int, Int]
    for line <- splitlines(Files.readString(cex)) do
      "# COUNTEREXAMPLE LENGTH: (\\d+)".r.findPrefixMatchOf(line).foreach(m => length = Some(m.group(1).toInt))
      "pi(\\d+)@(\\d+)=([01])".r.findPrefixMatchOf(line).foreach { m =>
        if m.group(3) == "1" then
          val (bit, frame) = (m.group(1).toInt, m.group(2).toInt)
          bits(frame) = bits.getOrElse(frame, 0) | (1 << bit)
      }
    if length.isEmpty || table.isEmpty then None
    else
      val word = (0 until length.get).map(f => table.get(bits.getOrElse(f, 0))).toList
      if word.contains(None) then None else Some(word.flatten)

  def classifyBaseline(record: Json): (String, Int) =
    record.get("status").filterNot(_.isNull).map(_.str) match
      case Some("empty")                                     => ("PROVED", 0)
      case Some("nonempty")                                  => ("NOT PROVED", 2)
      case None                                              => ("ERROR", 1)
      case Some(s) if s == "error" || s.startsWith("export") => ("ERROR", 1)
      case _                                                 => ("UNKNOWN", 3)

  /** One of the B-RASP baseline drivers on the bad-language program. */
  def runBaseline(a: VerifyArgs, bad: Path, directory: Path, deadline: Double, out: Out): (String, Int) =
    val remaining = math.max(1.0, deadline - now())
    val jar = braspJar(out)
    val record =
      try
        if a.route == "aalta" then
          Drivers.aalta(bad, jar, Root.resolve("aaltaf/aaltaf"), remaining)
        else if LtlfRoutes.contains(a.route) then
          Drivers.ltlf(bad, a.route, jar, Drivers.DefaultBin, Root.resolve("aaltaf/aaltaf"), remaining)
        else if NusmvCircuitRoutes.contains(a.route) then
          val local = Root.resolve("nusmv/bin/NuSMV")
          val nusmv = if Files.isRegularFile(local) then local else Drivers.nusmvDefault(Root)
          Drivers.nusmvCircuit(bad, a.route.stripPrefix("nusmv-circuit-"), jar, nusmv, remaining)
        else
          val r = Drivers.nusmv(bad, a.route.stripPrefix("nusmv-"), jar, Drivers.nusmvDefault(Root), remaining,
            directory.resolve("artifacts"))
          r("task") = Json.str(Drivers.stem(bad))
          r
      catch
        case e: TimeoutExpired => throw e
        case e: Exception =>
          out.eprintln(s"${e.getClass.getSimpleName}: ${e.getMessage}")
          return ("ERROR", 1)
    record.remove("log") // the circuit driver keeps NuSMV's transcript in a log file, not in the record
    val json = Drivers.json(record)
    out.eprintln(Json.dumps(json))
    json.get("witness").filterNot(_.isNull).map(_.arr.map(_.str)).foreach { w =>
      out.eprintln("witness: " + (if w.isEmpty then "(empty word)" else w.mkString(" ")))
    }
    classifyBaseline(json)

  def verifyBrasp(a: VerifyArgs, out: Out = Out.std): Verdict =
    val deadline = now() + a.timeout
    val usesAbc = a.route == "circuit" || CircuitRoutes.contains(a.route)
    val abc = if usesAbc then Proc.which(a.abc) else None
    if usesAbc && abc.isEmpty then throw RuntimeException("ABC not found; pass --abc /path/to/abc or set ABC_BIN")
    val cp = classpath("brasp", out = out)
    // Every route decides the bad language over NONEMPTY words (acceptance at the
    // last ordinary position), while B-RASP evaluation also accepts or rejects the
    // empty word at BOS: VerificationModel decides the empty word in the JVM that
    // compiles the model, so a difference there is never reported as PROVED.
    val directory = Files.createTempDirectory("rasp-verify-")
    try
      // A fixed relative file name keeps user paths out of ABC's command language.
      val model = directory.resolve("model.aig").toString
      val target = if a.route == "circuit" then model else directory.resolve("bad.brasp").toString
      val compileCmd = List(javaBin, "-Xss16m", "-cp", cp, "brasp.synthesis.VerificationModel", a.relation, a.input,
        a.other.getOrElse("-"), target) ++ (if a.nonempty then List("--nonempty") else Nil)
      val compiled = Proc.run(compileCmd, Some(math.max(.001, deadline - now())), capture = false)
      if compiled.code == EmptyWordCounterexample then
        // Decided by the evaluator: no backend sees the empty word.
        out.eprintln("counterexample: the empty word")
        out.println("NOT PROVED")
        return Verdict(2, Some(Nil))
      if compiled.code != 0 then return Verdict(1)
      if CircuitRoutes.contains(a.route) then
        val encoded = Proc.run(List(javaBin, "-Xss16m", "-cp", cp, "brasp.CircuitStudy", target, a.route, model),
          Some(math.max(.001, deadline - now())))
        out.eprint(encoded.stdout + encoded.stderr)
        if encoded.code != 0 then return Verdict(1)
      var witness: Option[List[String]] = None
      val (verdict, code) =
        if usesAbc then
          val (v, c) = runAbc(abc.get, directory, deadline, out)
          if c == 2 && a.route == "circuit" then
            abcWitness(directory).foreach { w =>
              witness = Some(w)
              out.eprintln("counterexample: " + (if w.isEmpty then "(empty word)" else w.mkString(" ")))
            }
          (v, c)
        else runBaseline(a, Path.of(target), directory, deadline, out)
      out.println(verdict)
      Verdict(code, witness)
    finally Drivers.deleteTree(directory)

  // -- C-RASP verification -----------------------------------------------------

  def craspLustre(a: VerifyArgs): String =
    if a.relation == "check" then Properties.craspToLustre(Path.of(a.input), a.outputRule)
    else Properties.compareToLustre(Path.of(a.input), a.outputRule, Path.of(a.other.get), a.otherOutputRule,
      Comparison.of(a.relation))

  def craspProperty(a: VerifyArgs): LustreProperty =
    if a.relation == "check" then Properties.check(Parser.parseFile(Path.of(a.input)), a.outputRule)
    else Properties.compare(Parser.parseFile(Path.of(a.input)), a.outputRule, Parser.parseFile(Path.of(a.other.get)),
      a.otherOutputRule, Comparison.of(a.relation))

  /** Kind2's XML answer, read with ElementTree's semantics. */
  object Xml:
    import org.w3c.dom.{Element, Node}
    def parse(text: String): Option[Element] =
      try
        val f = javax.xml.parsers.DocumentBuilderFactory.newInstance()
        f.setExpandEntityReferences(false)
        f.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true)
        val b = f.newDocumentBuilder()
        b.setErrorHandler(new org.xml.sax.helpers.DefaultHandler {
          override def error(e: org.xml.sax.SAXParseException): Unit = throw e
          override def fatalError(e: org.xml.sax.SAXParseException): Unit = throw e
          override def warning(e: org.xml.sax.SAXParseException): Unit = ()
        })
        Some(b.parse(org.xml.sax.InputSource(java.io.StringReader(text))).getDocumentElement)
      catch case _: Exception => None
    def descendants(e: Element, tag: String): List[Element] =
      val nodes = e.getElementsByTagName(tag)
      (0 until nodes.getLength).map(nodes.item(_).asInstanceOf[Element]).toList
    def children(e: Element, tag: String): List[Element] =
      val nodes = e.getChildNodes
      (0 until nodes.getLength).map(nodes.item).collect { case c: Element if c.getTagName == tag => c }.toList
    /** ElementTree's .text: the character data before the first child element. */
    def text(e: Element): String =
      val sb = StringBuilder()
      val nodes = e.getChildNodes
      var i = 0
      while i < nodes.getLength && nodes.item(i).getNodeType != Node.ELEMENT_NODE do
        val n = nodes.item(i)
        if n.getNodeType == Node.TEXT_NODE || n.getNodeType == Node.CDATA_SECTION_NODE then sb.append(n.getNodeValue)
        i += 1
      sb.toString
    def findtext(e: Element, tag: String): Option[String] = children(e, tag).headOption.map(text)
    def answer(p: Element): String = findtext(p, "Answer").getOrElse("").strip.toLowerCase
    def properties(root: Element): List[Element] =
      descendants(root, "Property").filter(_.getAttribute("isCandidate") != "true")
    def values(stream: Element): List[(Int, Int)] =
      children(stream, "Value").map(v => (v.getAttribute("instant").strip.toInt, text(v).strip.toInt)).sorted

  /** The input stream of Kind2's falsified property as a word (up to EOS). */
  def kind2Witness(text: String, prop: LustreProperty): Option[List[String]] =
    Xml.parse(text).flatMap { root =>
      boundary {
        for p <- Xml.properties(root) if Xml.answer(p) == "falsifiable" do
          for stream <- Xml.descendants(p, "Stream")
              if stream.getAttribute("name") == prop.inputVar && stream.getAttribute("class") == "input" do
            val word = mutable.ArrayBuffer.empty[String]
            val codes = Xml.values(stream).map(_._2).takeWhile(c => c != prop.eos && c != prop.eternity)
            for code <- codes do
              if !prop.alphabetMap.contains(code) then break(None)
              word += prop.alphabetMap(code)
            break(Some(word.toList))
        None
      }
    }

  def classifyKind2(code: Int, text: String): (String, Int) =
    // --exit_code_mode only_errors makes any nonzero exit a backend failure.
    if code != 0 then ("UNKNOWN", 3)
    else Xml.parse(text) match
      case None => ("UNKNOWN", 3)
      case Some(root) =>
        val answers = Xml.properties(root).map(Xml.answer)
        if answers.contains("falsifiable") then ("NOT PROVED", 2)
        else if answers.nonEmpty && answers.forall(_ == "valid") then ("PROVED", 0)
        else ("UNKNOWN", 3)

  /** Steps Kind2's BMC checked without a counterexample for every undecided
    * property (<TrueFor>k</TrueFor>: every word of length < k was checked).
    * A bounded result, never a proof. */
  def kind2BoundedDepth(text: String): Option[Int] =
    Xml.parse(text).flatMap { root =>
      boundary {
        val depths = mutable.ArrayBuffer.empty[Int]
        for p <- Xml.descendants(root, "Property")
            if p.getAttribute("isCandidate") != "true" && Xml.answer(p) != "valid" do
          val trueFor = Xml.findtext(p, "TrueFor").getOrElse("").strip
          if trueFor.isEmpty || !trueFor.forall(_.isDigit) then break(None)
          depths += trueFor.toInt
        depths.minOption
      }
    }

  /** The word of a falsified property of the kind2-ts node: its input stream S
    * holds one symbol index per instant, up to the violating prefix. */
  def kind2SymbolWitness(text: String, alphabet: IndexedSeq[String]): Option[List[String]] =
    Xml.parse(text).flatMap { root =>
      boundary {
        for p <- Xml.properties(root) if Xml.answer(p) == "falsifiable" do
          for stream <- Xml.descendants(p, "Stream")
              if stream.getAttribute("name") == "S" && stream.getAttribute("class") == "input" do
            val values = Xml.values(stream)
            if values.forall((_, x) => 0 <= x && x < alphabet.length) then break(Some(values.map((_, x) => alphabet(x))))
        None
      }
    }

  def chcExecutable(a: VerifyArgs, solver: String): String =
    if solver == "eldarica" then
      val local = Root.resolve("eldarica/eld")
      a.eldarica.filter(_.nonEmpty).getOrElse(sys.env.getOrElse("ELDARICA_BIN",
        if Files.isRegularFile(local) then local.toString else "eld"))
    else a.z3.filter(_.nonEmpty).getOrElse(sys.env.getOrElse("Z3_BIN", "z3"))

  private def parseOther(a: VerifyArgs) =
    if a.relation != "check" then Some(Parser.parseFile(Path.of(a.other.get))) else None

  /** Constrained Horn clauses: sat is an inductive invariant of the lockstep
    * product, so PROVED; unsat is NOT PROVED. */
  def verifyCraspChc(a: VerifyArgs, out: Out = Out.std): Verdict =
    val left = Parser.parseFile(Path.of(a.input))
    val right = parseOther(a)
    val (encoder, clauses) =
      try
        val encoder = Chc.Encoder(left, right, a.outputRule, a.otherOutputRule)
        // Equalities between counters, mined from sample runs and proved inductive
        // with Z3, spare the solvers the hardest part of the invariant.
        val lemmas = Chc.linearLemmas(encoder, Some(chcExecutable(a, "z3")))
        (encoder, encoder.smtlib(a.relation, lemmas))
      catch case e: ChcError => throw RuntimeException(s"outside the Horn-clause encoding: ${e.getMessage}", e)
    val solvers = if a.route == "chc" then List("z3", "eldarica") else List(a.route)
    val commands = solvers.map(s => s -> Chc.solverCommand(s, a.timeout, Some(chcExecutable(a, s))))
    val (solver, solved) = Proc.race(commands, a.timeout + 5.0, clauses, stdout => Chc.classify(stdout) != "UNKNOWN")
    out.eprint(s"$solver:\n" + solved.stdout + solved.stderr)
    val verdict = Chc.classify(solved.stdout)
    val code = verdict match
      case "PROVED"     => 0
      case "NOT PROVED" => 2
      case _            => 3
    var witness: Option[List[String]] = None
    if code == 2 && a.operation == "verify" then
      // Eldarica's derivation fixes the word; Z3 gives none, so search short words.
      witness = if solver == "eldarica" then Chc.witness(encoder, solved.stdout, a.relation) else None
      if witness.isEmpty then
        witness = Chc.shortestViolation(left, right, a.relation, a.outputRule, a.otherOutputRule, maxLength = 8,
          limit = 100000)
      if witness.isEmpty && solver != "eldarica" then
        try // a longer word: ask Eldarica for the derivation
          val traced = Proc.run(Chc.solverCommand("eldarica", a.timeout, Some(chcExecutable(a, "eldarica"))),
            Some(a.timeout + 5.0), Some(clauses))
          if Chc.classify(traced.stdout) == "NOT PROVED" then witness = Chc.witness(encoder, traced.stdout, a.relation)
        catch case _: RuntimeException | _: java.io.IOException | _: TimeoutExpired => ()
      witness.foreach(w => out.eprintln("counterexample: " + w.mkString(" ")))
    out.println(verdict)
    Verdict(code, witness)

  /** The `kind2_executable` entry of a Kind2 TOML configuration. */
  def tomlKind2Executable(path: String): Option[String] =
    val entry = """^\s*kind2_executable\s*=\s*(?:"((?:[^"\\]|\\.)*)"|'([^']*)')\s*(?:#.*)?$""".r
    splitlines(Files.readString(Path.of(path))).collectFirst { case entry(d, s) =>
      if d != null then d.replace("\\\"", "\"").replace("\\\\", "\\") else s
    }

  def verifyCrasp(a: VerifyArgs, out: Out = Out.std): Verdict =
    if a.route != "kind2" && a.route != "kind2-ts" then return verifyCraspChc(a, out)
    val configured = a.config.flatMap(tomlKind2Executable)
    val local = Root.resolve("kind2/bin/kind2")
    val default = if Files.isRegularFile(local) then local.toString else "kind2"
    val executable = Proc.which(a.kind2.filter(_.nonEmpty).orElse(configured.filter(_.nonEmpty))
      .getOrElse(sys.env.getOrElse("KIND2_BIN", default)))
      .getOrElse(throw RuntimeException("Kind2 not found; pass --kind2 /path/to/kind2, --config FILE, or set KIND2_BIN"))
    var encoder: Chc.Encoder = null
    val lustre =
      if a.route == "kind2-ts" then
        try
          encoder = Chc.Encoder(Parser.parseFile(Path.of(a.input)), parseOther(a), a.outputRule, a.otherOutputRule)
          Chc.lustre(encoder, a.relation, Chc.linearLemmas(encoder, Some(chcExecutable(a, "z3"))))
        catch case e: ChcError => throw RuntimeException(s"outside the transition-system encoding: ${e.getMessage}", e)
      else craspLustre(a)
    val solved = Proc.run(List(executable, "-xml", "--exit_code_mode", "only_errors", "--timeout", a.timeout.toString),
      Some(a.timeout + 2.0), Some(lustre))
    // Preserve raw diagnostics and counterexamples on stderr.
    out.eprint(solved.stdout + solved.stderr)
    val (verdict, code) = classifyKind2(solved.code, solved.stdout)
    var witness: Option[List[String]] = None
    if code == 2 && a.operation == "verify" then
      witness =
        try
          if a.route == "kind2-ts" then kind2SymbolWitness(solved.stdout, encoder.alphabet)
          else kind2Witness(solved.stdout, craspProperty(a))
        catch case _: Exception => None // decoding is best effort; the verdict stands
      witness.foreach(w => out.eprintln("counterexample: " + (if w.isEmpty then "(empty word)" else w.mkString(" "))))
    val depth = if verdict == "UNKNOWN" then kind2BoundedDepth(solved.stdout) else None
    depth.filter(_ != 0).foreach(d => out.eprintln(s"bounded: no counterexample on words of length < $d (not a proof)"))
    out.println(verdict)
    Verdict(code, witness)

  // -- compilation ---------------------------------------------------------------

  private def pyList(xs: Seq[Int]): String = xs.mkString("[", ", ", "]")

  /** Compile a C-RASP program into a softmax transformer and check it against
    * the Scala evaluator: 0 when they agree on every checked word, 2 on a
    * disagreement (the word is printed), 1 when the program is outside the
    * compiled fragment. */
  def compileCrasp(input: String, outFile: Option[String], outputRule: String, checkLength: Int, randomWords: Int,
      maxLength: Int, seed: Int): Int =
    val program = Parser.parseFile(Path.of(input))
    val model =
      try Transformer.compile(program, outputRule)
      catch case e: CompileError =>
        System.err.println(s"cannot compile: ${e.getMessage}")
        println("UNSUPPORTED")
        return 1
    val periods = model.periods.map(_._1).sorted
    System.err.println(s"transformer: d_model ${model.dModel}, ${model.blocks.length} blocks, ${model.heads.sum} " +
      s"attention heads (${model.relativeOffsetHeads} with a relative position bias), FFN widths " +
      s"${pyList(model.ffnHidden)}, periodic encodings ${if periods.isEmpty then "none" else pyList(periods)}, " +
      s"${model.parameters} parameters")
    outFile.foreach { f =>
      val path = Path.of(f)
      Option(path.getParent).foreach(Files.createDirectories(_))
      model.save(path)
      System.err.println(s"saved $f")
    }
    val alphabet = program.alphabet.toVector.sorted(using PyOrdering)
    val words = mutable.ArrayBuffer.empty[String]
    for n <- 0 to checkLength do
      var level = List("")
      for _ <- 0 until n do level = for w <- level; s <- alphabet.toList yield w + s
      words ++= level
    val rng = PyRandom(seed)
    val longest = math.max(checkLength + 1, maxLength)
    for _ <- 0 until randomWords do
      val n = rng.randint(checkLength + 1, longest)
      words += (0 until n).map(_ => rng.choice(alphabet)).mkString
    val result = withWordsFile(words.toList) { file =>
      Proc.run(jvm("crasp", "cli.EvaluateWords", List(input, outputRule, file)), cwd = Some(Root.resolve("crasp")),
        stderrToParent = true)
    }
    val answers = result.stdout.split("\\s+").filter(_.nonEmpty).toList
    if result.code != 0 || answers.length != words.length || answers.exists(a => a != "true" && a != "false") then
      throw RuntimeException("the C-RASP evaluator failed")
    val disagreement = words.zip(answers).find((word, answer) => model.accepts(word.map(_.toString)) != (answer == "true"))
    for (word, answer) <- disagreement do
      System.err.println(s"disagreement on ${if word.isEmpty then "(empty word)" else word}: evaluator $answer")
      println("DISAGREES")
    if disagreement.isDefined then return 2
    System.err.println(s"agrees with the evaluator on all ${words.length - randomWords} words up to length " +
      s"$checkLength and $randomWords random words up to length $longest")
    println("AGREES")
    0

  // -- synthesis -----------------------------------------------------------------

  /** Evaluate a program on a word of single-character symbols. */
  def accepts(language: String, program: String, word: Seq[String]): Boolean =
    val text = word.mkString
    val command =
      if language == "brasp" then jvm("brasp", "brasp.Translator", List(program, "--word", text))
      else jvm("crasp", "cli.Evaluate", List(program, "Out", text))
    val result = Proc.run(command, cwd = Some(Root.resolve(language)))
    val answer = if result.code == 0 then splitlines(result.stdout.strip).takeRight(1) else Nil
    if answer != List("true") && answer != List("false") then
      throw RuntimeException(s"cannot evaluate '$text' on $program: ${result.stderr.strip.takeRight(200)}")
    answer == List("true")

  final case class SynthArgs(language: String, data: String, alphabet: String, reference: String, out: String,
      rounds: Int, log: Option[String], seed: Int, iters: Int, restarts: Int, timeout: Int, unknownRetries: Int,
      noCounterexamples: Boolean, slots: Int = 6, depth: Int = 2, balanced: Boolean = true, threads: Int = 1,
      nonempty: Boolean = false, bools: Int = 4, counts: Int = 3, route: String = "kind2",
      allowPastRecursion: Boolean = false)

  /** Counterexample-guided learning: learn, verify against the reference, add
    * the counterexample with its reference label to the samples, repeat.
    *
    * Each round uses the next seed. A counterexample that is already in the
    * samples (the learner did not fit them) is not added again. After an
    * UNKNOWN verdict the round is repeated with the next seed and the same
    * samples, at most --unknown-retries times. Exit 0 when a learned program
    * is PROVED equivalent to the reference, 2 when the rounds run out, 3 when
    * verification stays inconclusive, 1 on errors. */
  def synthesize(s: SynthArgs): Int =
    val language = s.language
    if s.alphabet.split(",", -1).exists(a => a.codePointCount(0, a.length) != 1) then
      throw IllegalArgumentException("synthesize requires single-character symbols")
    val rows = mutable.ArrayBuffer.from(splitlines(Files.readString(Path.of(s.data))).map(_.strip).filter(_.nonEmpty))
    if language == "crasp" then rows.filterInPlace(r => r != "+," && r != "-,") // C-RASP learns over nonempty words
    val log = s.log.map(f => Files.newBufferedWriter(Path.of(f), UTF_8))
    val added = mutable.ArrayBuffer.empty[String]
    var unknown = 0
    val work = Files.createTempDirectory("rasp-synth-")
    try
      val data = work.resolve("data.csv")
      var round = 0
      while round < s.rounds do
        round += 1
        Files.writeString(data, rows.mkString("\n") + "\n")
        val learnArgs = LearnArgs(language, data.toString, s.alphabet, s.out, s.seed + round - 1, s.iters, s.restarts,
          s.slots, s.depth, false, s.threads, s.balanced, s.bools, s.counts, s.allowPastRecursion)
        var start = now()
        val learned = Proc.run(learnCommand(learnArgs), cwd = Some(Root.resolve(language)))
        val learnSeconds = now() - start
        val status = learned.code match
          case 0 => "fits"
          case 2 => "exhausted"
          case _ => "error"
        val record = mutable.LinkedHashMap[String, Json]("round" -> Json.num(round.toLong),
          "samples" -> Json.num(rows.length.toLong), "learn" -> Json.str(status),
          "learn_seconds" -> Json.num(Drivers.round(learnSeconds, 2)))
        if status == "error" then
          System.err.print(learned.stderr); System.err.flush()
          throw RuntimeException(s"learner failed in round $round")
        val verify =
          if language == "brasp" then
            VerifyArgs(language, "equivalent", s.reference, Some(s.out), s.timeout, "circuit", abc = defaultAbc,
              nonempty = s.nonempty)
          else VerifyArgs(language, "equivalent", s.reference, Some(s.out), s.timeout, s.route)
        start = now()
        // Keep solver transcripts out of the synthesis log.
        val Verdict(code, decoded) =
          if language == "brasp" then verifyBrasp(verify, Out.quiet) else verifyCrasp(verify, Out.quiet)
        val verdict = code match
          case 0 => "PROVED"
          case 2 => "NOT PROVED"
          case _ => "UNKNOWN"
        record("verify") = Json.str(verdict)
        record("verify_seconds") = Json.num(Drivers.round(now() - start, 2))
        var witness = decoded
        var label = false
        if code == 2 && witness.isDefined then
          label = accepts(language, s.reference, witness.get)
          if accepts(language, s.out, witness.get) == label then
            witness = None // decoded word does not separate the programs; do not trust it
          else
            record("counterexample") = Json.str(witness.get.mkString)
            record("label") = Json.str(if label then "+" else "-")
        val shown = witness.map(_.mkString).map(w => if w.isEmpty then "(empty word)" else w)
        System.err.println(s"round $round: ${rows.length} samples, learn $status (${fixed(learnSeconds, 1)}s), $verdict" +
          (if record.contains("counterexample") then s", counterexample ${shown.get} (${record("label").str})" else ""))
        log.foreach { w =>
          w.write(Json.dumps(Json.Obj(scala.collection.immutable.ListMap.from(record))) + "\n")
          w.flush()
        }
        if code == 0 then
          println(s"PROVED after $round round(s); added ${added.length} counterexample(s): " +
            (if added.isEmpty then "none" else added.map(w => if w.isEmpty then "(empty word)" else w).mkString(", ")))
          return 0
        if code != 2 then
          unknown += 1
          if unknown > s.unknownRetries || round == s.rounds then
            println(s"UNKNOWN: verification inconclusive in $unknown round(s)")
            return 3
          // otherwise: same samples, next seed
        else if !s.noCounterexamples then // the ablation logs the counterexample but never adds it
          if witness.isEmpty then
            throw RuntimeException("verification refuted the program but no counterexample word was recovered")
          val line = s"${if label then "+" else "-"},${witness.get.mkString}"
          // A word the learner already has but did not fit: learn again with the next seed.
          if !rows.contains(line) then
            rows += line
            added += witness.get.mkString
      println(s"NOT PROVED after ${s.rounds} round(s); added ${added.length} counterexample(s)")
      2
    finally
      log.foreach(_.close())
      Drivers.deleteTree(work)

  // -- entry point -------------------------------------------------------------------

  def main(argv: List[String]): Int =
    val p = parser()
    val ns =
      try p.parse(argv)
      catch case e: Args.Exit =>
        if e.toStderr then { System.err.print(e.text); System.err.flush() } else print(e.text)
        return e.code
    def str(k: String): String = ns(k).asInstanceOf[String]
    def opt(k: String): Option[String] = Option(ns.getOrElse(k, null)).map(_.asInstanceOf[String])
    def num(k: String, default: Int = 0): Int = ns.get(k).map(_.asInstanceOf[Int]).getOrElse(default)
    def bool(k: String, default: Boolean = false): Boolean = ns.get(k).map(_.asInstanceOf[Boolean]).getOrElse(default)
    try
      val action = str("action")
      if action == "build" || action == "test" then
        val languages = if str("language") == "all" then Languages else List(str("language"))
        if action == "build" then
          languages.foreach(classpath(_, force = true))
          return 0
        return languages.iterator
          .map(l => Proc.run(List("sbt", "-batch", "test"), cwd = Some(Root.resolve(l)), capture = false).code)
          .find(_ != 0).getOrElse(0)
      val language = action
      str("operation") match
        case "learn" =>
          val a = LearnArgs(language, str("data"), str("alphabet"), str("out"), num("seed"), num("iters"),
            num("restarts"), num("slots", 6), num("depth", 2), bool("tokens"), num("threads", 1),
            bool("balanced", true), num("bools", 4), num("counts", 3), bool("allow_past_recursion"))
          Proc.run(learnCommand(a), cwd = Some(Root.resolve(language)), capture = false).code
        case "synthesize" =>
          synthesize(SynthArgs(language, str("data"), str("alphabet"), str("reference"), str("out"), num("rounds"),
            opt("log"), num("seed"), num("iters"), num("restarts"), num("timeout"), num("unknown_retries"),
            bool("no_counterexamples"), num("slots", 6), num("depth", 2), bool("balanced", true), num("threads", 1),
            bool("nonempty"), num("bools", 4), num("counts", 3), opt("route").getOrElse("kind2"),
            bool("allow_past_recursion")))
        case "eval" =>
          val command =
            if language == "brasp" then jvm(language, "brasp.Translator", List(str("input"), "--word", str("word")))
            else jvm(language, "cli.Evaluate", List(str("input"), str("output_rule"), str("word")))
          Proc.run(command, cwd = Some(Root.resolve(language)), capture = false).code
        case "score" =>
          scoreDataset(language, str("input"), str("data"), opt("output_rule").getOrElse("Out"), bool("json"))
        case "compile" =>
          compileCrasp(str("input"), opt("out"), str("output_rule"), num("check_length"), num("random_words"),
            num("max_length"), num("seed"))
        case "translate" =>
          if language == "brasp" then
            Proc.run(jvm(language, "brasp.Translator", List(str("input"), "--ltl")), cwd = Some(Root.resolve(language)),
              capture = false).code
          else
            println(Properties.craspToLustre(Path.of(str("input")), str("output_rule")))
            0
        case _ => // verify
          val relation = str("relation")
          val binary = relation != "empty" && relation != "check"
          if binary != opt("other").isDefined then
            try p.error(if binary then "this relation requires two programs" else "this relation accepts only one program")
            catch case e: Args.Exit =>
              System.err.print(e.text); System.err.flush()
              return e.code
          if language == "brasp" then
            verifyBrasp(VerifyArgs(language, relation, str("input"), opt("other"), num("timeout"), str("route"),
              abc = str("abc"), nonempty = bool("nonempty"))).code
          else
            verifyCrasp(VerifyArgs(language, relation, str("input"), opt("other"), num("timeout"), str("route"),
              outputRule = str("output_rule"), otherOutputRule = str("other_output_rule"), config = opt("config"),
              kind2 = opt("kind2"), eldarica = opt("eldarica"), z3 = opt("z3"))).code
    catch
      case _: TimeoutExpired =>
        System.err.println("UNKNOWN: timeout")
        3
      case _: InterruptedException => 130
      case _: StackOverflowError =>
        System.err.println("rasp: stack overflow (rerun with a larger -Xss)")
        1
      case e: Exception =>
        System.err.println(s"rasp: ${Option(e.getMessage).getOrElse(e.getClass.getSimpleName)}")
        1
