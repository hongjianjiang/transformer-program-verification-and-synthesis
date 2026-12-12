package raspv

import java.io.{ByteArrayOutputStream, PrintStream}
import java.nio.file.{Files, Path}
import java.nio.file.attribute.PosixFilePermissions
import raspv.util.{Json, Proc, TimeoutExpired}

/** The command line, after tests/test_cli.py. A temporary repository with
  * cached classpaths stands in for brasp/ and crasp/, and small shell
  * scripts stand in for java and the solvers. */
class CliSuite extends munit.FunSuite:
  // Before anything reads Cli.Root.
  val root: Path = Files.createTempDirectory("raspv-cli-test-")
  sys.props("raspv.root") = root.toString
  for language <- List("brasp", "crasp") do
    val project = root.resolve(language)
    Files.createDirectories(project.resolve("target"))
    Files.writeString(project.resolve("build.sbt"), "// test")
    val stamp = Json.Arr(Cli.sourceStamp(project).map((p, m, s) => Json.Arr(List(Json.str(p), Json.num(m), Json.num(s)))))
    Files.writeString(project.resolve("target/rasp-cli-classpath.json"),
      Json.dumps(Json.obj("stamp" -> stamp, "classpath" -> Json.str("/"))))
  val bin: Path = Files.createDirectories(root.resolve("bin"))

  def script(name: String, body: String): String =
    val f = bin.resolve(name)
    Files.writeString(f, "#!/bin/sh\n" + body + "\n")
    Files.setPosixFilePermissions(f, PosixFilePermissions.fromString("rwxr-xr-x"))
    f.toString

  def withJava[A](fake: String)(body: => A): A =
    sys.props("raspv.java") = fake
    try body finally sys.props.remove("raspv.java")

  def captured(): (Cli.Out, () => String, () => String) =
    val (o, e) = (ByteArrayOutputStream(), ByteArrayOutputStream())
    (Cli.Out(PrintStream(o, true), PrintStream(e, true)), () => o.toString, () => e.toString)

  def stdout(body: => Int): (Int, String) =
    val o = ByteArrayOutputStream()
    val code = Console.withOut(PrintStream(o, true))(body)
    (code, o.toString)

  def parse(args: String*): Args.Ns = Cli.parser().parse(args.toList)

  def write(name: String, text: String): Path =
    val f = root.resolve(name)
    Files.writeString(f, text)
    f

  val equalCounts = "ALPHABET: a b\nOut = CA = CB\nCA = #a\nCB = #b\n"
  val atMost = "ALPHABET: a b\nOut = CA <= CB\nCA = #a\nCB = #b\n"

  test("learning dispatch preserves paths and arguments") {
    for language <- Cli.Languages do
      val ns = parse(language, "learn", "--data", "data with spaces.csv", "--alphabet", "a,b", "--out",
        s"output file.$language", "--seed", "42", "--iters", "10")
      val command = Cli.learnCommand(Cli.LearnArgs(language, ns("data").toString, "a,b", ns("out").toString,
        42, 10, 4))
      assert(command.contains(Path.of("data with spaces.csv").toAbsolutePath.toString), command)
      assert(command.contains(Path.of(s"output file.$language").toAbsolutePath.toString), command)
      assert(command.contains("42") && command.contains("10"))
      assert(command.contains(if language == "brasp" then "brasp.synthesis.RunSynthesis" else "cli.DatasetLearning"))
  }

  test("balanced search is the default and can be disabled") {
    val base = List("brasp", "learn", "--data", "d.csv", "--alphabet", "a,b", "--out", "o.brasp")
    assertEquals(Cli.parser().parse(base)("balanced"), true)
    assertEquals(Cli.parser().parse(base :+ "--no-balanced")("balanced"), false)
    val a = Cli.LearnArgs("brasp", "d", "a,b", "o", 0, 1, 1)
    assert(!Cli.learnCommand(a).contains("--no-balanced"))
    assert(Cli.learnCommand(a.copy(balanced = false)).contains("--no-balanced"))
  }

  test("C-RASP past recursion is forbidden unless allowed") {
    val a = Cli.LearnArgs("crasp", "d", "a,b", "o", 0, 1, 1)
    assert(!Cli.learnCommand(a).contains("--allow-past-recursion"))
    assertEquals(Cli.learnCommand(a.copy(allowPastRecursion = true)).last, "--allow-past-recursion")
  }

  test("argument errors mirror argparse") {
    def error(args: String*): Args.Exit = intercept[Args.Exit](Cli.parser().parse(args.toList))
    assertEquals(error("brasp", "learn", "--data", "x", "--alphabet", "a", "--out", "y", "--restarts", "0").text
      .linesIterator.toList.last, "rasp brasp learn: error: argument --restarts: must be positive")
    assert(error("brasp", "learn", "--data", "x", "--alphabet", "a", "--out", "y", "--s", "1").text
      .contains("ambiguous option: --s could match --seed, --slots"))
    assert(error("brasp", "verify", "foo", "a").text.contains(
      "argument relation: invalid choice: 'foo' (choose from 'empty', 'equivalent', 'subset')"))
    assert(error("crasp", "verify", "check", "a", "--zork").text.contains("rasp: error: unrecognized arguments: --zork"))
    assert(error("brasp", "learn", "--data", "x").text.contains("the following arguments are required: --alphabet, --out"))
    assertEquals(error("brasp", "learn", "--data", "x").code, 2)
    assertEquals(intercept[Args.Exit](Cli.parser().parse(List("crasp", "verify", "-h"))).code, 0)
  }

  test("binary relations are validated before any backend runs") {
    assertEquals(Cli.main(List("brasp", "verify", "subset", "left.brasp")), 2)
    assertEquals(Cli.main(List("crasp", "verify", "check", "a.crasp", "b.crasp")), 2)
  }

  test("routes default to circuit and kind2") {
    assertEquals(parse("brasp", "verify", "empty", "p.brasp")("route"), "circuit")
    for route <- Cli.BraspRoutes do
      assertEquals(parse("brasp", "verify", "empty", "p.brasp", "--route", route)("route"), route)
    assertEquals(parse("crasp", "verify", "equivalent", "a.crasp", "b.crasp")("route"), "kind2")
    for route <- List("chc", "eldarica", "z3", "kind2-ts") do
      assertEquals(parse("crasp", "verify", "check", "a.crasp", "--route", route)("route"), route)
  }

  test("ABC needs an explicit PDR result") {
    assertEquals(Cli.classifyAbc(0, "Error: cannot open file"), ("UNKNOWN", 3))
    assertEquals(Cli.classifyAbc(1, "Property proved."), ("UNKNOWN", 3))
    assertEquals(Cli.classifyAbc(0, "Property proved. Time = 0.1"), ("PROVED", 0))
    assertEquals(Cli.classifyAbc(0, "Output 0 of miter \"model\" was asserted in frame 2."), ("NOT PROVED", 2))
  }

  test("the empty-word counterexample is NOT PROVED on every route, with no backend run") {
    val java = script("java-empty-word", "exit 2")
    val marker = root.resolve("abc-ran")
    val abc = script("abc", s"touch $marker")
    withJava(java) {
      for route <- Cli.BraspRoutes do
        val (out, o, _) = captured()
        val v = Cli.verifyBrasp(Cli.VerifyArgs("brasp", "equivalent", "a.brasp", Some("b.brasp"), 30, route, abc = abc), out)
        assertEquals(v, Cli.Verdict(2, Some(Nil)), route)
        assertEquals(o().strip, "NOT PROVED", route)
    }
    assert(!Files.exists(marker))
  }

  test("--nonempty reaches the compiler") {
    val log = root.resolve("java-args")
    val java = script("java-args", s"""echo "$$@" > $log; exit 1""")
    withJava(java) {
      val (out, _, _) = captured()
      Cli.verifyBrasp(Cli.VerifyArgs("brasp", "equivalent", "a.brasp", Some("b.brasp"), 30, "circuit",
        abc = script("abc-unused", "exit 0"), nonempty = true), out)
    }
    assert(Files.readString(log).strip.endsWith("--nonempty"))
  }

  test("baseline verdicts need a decided status") {
    def c(status: Option[String]) = Cli.classifyBaseline(Json.Obj(collection.immutable.ListMap.from(
      status.map(s => "status" -> Json.str(s)).toList)))
    assertEquals(c(Some("empty")), ("PROVED", 0))
    assertEquals(c(Some("nonempty")), ("NOT PROVED", 2))
    for s <- List("timeout", "unknown", "bound_limit", "size_limit") do assertEquals(c(Some(s)), ("UNKNOWN", 3))
    assertEquals(c(Some("error")), ("ERROR", 1))
    assertEquals(c(Some("export_failed")), ("ERROR", 1))
    assertEquals(c(None), ("ERROR", 1))
  }

  test("Kind2 needs explicit property answers") {
    def xml(answer: String) = s"<Results><Property><Answer>$answer</Answer></Property></Results>"
    assertEquals(Cli.classifyKind2(0, xml("valid")), ("PROVED", 0))
    assertEquals(Cli.classifyKind2(0, xml("falsifiable")), ("NOT PROVED", 2))
    assertEquals(Cli.classifyKind2(0, xml("unknown")), ("UNKNOWN", 3))
    assertEquals(Cli.classifyKind2(0, "<Results/>"), ("UNKNOWN", 3))
    assertEquals(Cli.classifyKind2(0, "not XML"), ("UNKNOWN", 3))
    assertEquals(Cli.classifyKind2(1, xml("valid")), ("UNKNOWN", 3))
    assertEquals(Cli.classifyKind2(0,
      "<Results><Property isCandidate=\"true\"><Answer>valid</Answer></Property></Results>"), ("UNKNOWN", 3))
  }

  test("Kind2's bounded depth is reported only for undecided properties") {
    def prop(answer: String, trueFor: Option[Int] = None, candidate: Boolean = false) =
      s"<Property name=\"p\"${if candidate then " isCandidate=\"true\"" else ""}><Answer>$answer</Answer>" +
        trueFor.fold("")(t => s"<TrueFor>$t</TrueFor>") + "</Property>"
    def xml(ps: String*) = "<Results>" + ps.mkString + "</Results>"
    assertEquals(Cli.kind2BoundedDepth(xml(prop("unknown", Some(16)), prop("valid"))), Some(16))
    assertEquals(Cli.kind2BoundedDepth(xml(prop("unknown", Some(16)), prop("unknown", Some(9)))), Some(9))
    assertEquals(Cli.kind2BoundedDepth(xml(prop("unknown", Some(16)), prop("unknown", Some(3), true))), Some(16))
    assertEquals(Cli.kind2BoundedDepth(xml(prop("unknown"))), None)
    assertEquals(Cli.kind2BoundedDepth("not xml"), None)
    assertEquals(Cli.classifyKind2(0, xml(prop("unknown", Some(1000)))), ("UNKNOWN", 3))
  }

  test("score summary counts errors and length buckets") {
    val rows = List(("", true), ("a", false), ("ab", true), ("abc", true), ("abcd", false))
    val s = Cli.summarizeScores(rows, List(true, true, true, false, false))
    assertEquals((s("correct").int, s("false_positives").int, s("false_negatives").int), (3, 1, 1))
    assertEquals(s("by_length").obj.keys.toList, List("0", "1-1", "2-3", "4-7"))
    assertEquals(Json.dumps(s("by_length")("2-3")), """{"words": 2, "accuracy": 0.5}""")
    intercept[RuntimeException](Cli.summarizeScores(rows, List(true)))
    assertEquals(Cli.fixed(0.03125, 4), "0.0312") // Python rounds the exact value half to even
  }

  test("the dataset reader keeps the empty word and rejects bad lines") {
    val d = write("d.csv", "+,\n\n-,ab\n")
    assertEquals(Cli.readDataset(d.toString), List(("", true), ("ab", false)))
    write("d.csv", "ab\n")
    intercept[IllegalArgumentException](Cli.readDataset(d.toString))
  }

  test("the learner's exit code is preserved") {
    withJava(script("java-exit-2", "exit 2")) {
      assertEquals(Cli.main(List("crasp", "learn", "--data", "x", "--alphabet", "a", "--out", "y")), 2)
    }
  }

  test("the source stamp detects deletion and ignores build outputs") {
    val project = Files.createDirectories(root.resolve("stamp"))
    Files.writeString(project.resolve("build.sbt"), "settings")
    val source = project.resolve("src/main/scala/Main.scala")
    Files.createDirectories(source.getParent)
    Files.writeString(source, "object Main")
    val first = Cli.sourceStamp(project)
    val generated = project.resolve("project/target/generated.scala")
    Files.createDirectories(generated.getParent)
    Files.writeString(generated, "generated")
    assertEquals(Cli.sourceStamp(project), first)
    Files.delete(source)
    assertNotEquals(Cli.sourceStamp(project), first)
  }

  test("a timeout kills the processes the child started") {
    val pidfile = root.resolve("pid")
    intercept[TimeoutExpired](Proc.run(List("sh", "-c", s"sleep 60 & echo $$! > $pidfile; wait"), Some(2.0)))
    val grandchild = Files.readString(pidfile).strip.toLong
    val gone = (0 until 50).exists { _ =>
      val alive = java.lang.ProcessHandle.of(grandchild).map(_.isAlive).orElse(false)
      if alive then Thread.sleep(100)
      !alive
    }
    assert(gone, "grandchild survived the timeout")
  }

  test("run returns output and exit code") {
    val done = Proc.run(List("sh", "-c", "cat; exit 3"), Some(30.0), Some("hello"))
    assertEquals((done.code, done.stdout.strip), (3, "hello"))
  }

  test("the race returns the first decided answer and stops the rest") {
    val slowSat = List("sh", "-c", "sleep 1; echo sat")
    val fastUnknown = List("sh", "-c", "echo unknown")
    val (name, done) = Proc.race(List("u" -> fastUnknown, "s" -> slowSat), 30, "", _.split("\\s+").contains("sat"))
    assertEquals((name, done.stdout.strip), ("s", "sat"))
    val hang = List("sh", "-c", "sleep 60")
    val start = System.nanoTime()
    assertEquals(Proc.race(List("h" -> hang, "s" -> List("sh", "-c", "echo sat")), 30, "", _.contains("sat"))._1, "s")
    assert((System.nanoTime() - start) / 1e9 < 20)
    assertEquals(Proc.race(List("u" -> fastUnknown), 30, "", _ => false)._2.stdout.strip, "unknown")
    intercept[TimeoutExpired](Proc.race(List("h" -> hang), 1, "", _ => true))
  }

  test("synthesis retries the next seed after UNKNOWN") {
    val ref = write("ref.crasp", equalCounts)
    val seeds = root.resolve("seeds")
    val verdicts = root.resolve("verdicts")
    val learner = script("java-learner", s"""cp $ref "$$7"; echo "$$8" >> $seeds; exit 0""")
    Files.createDirectories(root.resolve("kind2/bin"))
    val kind2 = root.resolve("kind2/bin/kind2")
    Files.writeString(kind2, "#!/bin/sh\ncat > /dev/null\n" +
      s"v=$$(head -n 1 $verdicts); tail -n +2 $verdicts > $verdicts.tmp; mv $verdicts.tmp $verdicts\n" +
      "echo \"<Results><Property name=\\\"P\\\"><Answer>$v</Answer></Property></Results>\"\n")
    Files.setPosixFilePermissions(kind2, PosixFilePermissions.fromString("rwxr-xr-x"))
    def run(answers: List[String], retries: Int, rounds: Int = 5): (Int, Int, List[String], String) =
      Files.writeString(verdicts, answers.mkString("\n") + "\n")
      Files.deleteIfExists(seeds)
      val data = write("d.csv", "+,a\n-,b\n")
      val (code, text) = stdout(withJava(learner)(Cli.synthesize(Cli.SynthArgs("crasp", data.toString, "a,b",
        ref.toString, root.resolve("o.crasp").toString, rounds, None, 0, 10, 1, 30, retries, false))))
      val used = Files.readString(seeds).linesIterator.toList
      val left = Files.readString(verdicts).linesIterator.count(_.nonEmpty)
      (code, answers.length - left, used, text)
    assertEquals(run(List("unknown", "unknown", "valid"), 2).take(3), (0, 3, List("0", "1", "2")))
    val (code, calls, _, text) = run(List("unknown", "unknown", "unknown", "valid"), 2)
    assertEquals((code, calls), (3, 3))
    assert(text.contains("UNKNOWN"))
    assertEquals(run(List("unknown", "valid"), 0).take(2), (3, 1))
    assertEquals(run(List("unknown", "unknown"), 5, rounds = 2).take(2), (3, 2))
  }

  test("compile checks the transformer against the evaluator") {
    val program = write("p.crasp", equalCounts)
    val npz = root.resolve("model.npz")
    // cli.EvaluateWords stand-in: Out = (#a = #b) on nonempty words; flip answer 6 in the second run.
    def evaluator(flip: Boolean) = script(s"java-eval-$flip",
      """awk '{ n = gsub(/a/, "a"); m = gsub(/b/, "b"); r = (length($0) > 0 && n == m) ? "true" : "false";""" +
        (if flip then """ if (NR == 6) r = (r == "true") ? "false" : "true";""" else "") +
        """ print r }' "$7"""")
    for (flip, expected) <- List((false, 0), (true, 2)) do
      val (code, text) = stdout(withJava(evaluator(flip))(Cli.compileCrasp(program.toString, Some(npz.toString),
        "Out", 4, 3, 40, 0)))
      assertEquals(code, expected)
      assertEquals(text.strip, if expected == 0 then "AGREES" else "DISAGREES")
    assert(Files.isRegularFile(npz))
  }

  test("compile rejects recursion through the past") {
    val program = write("rec.crasp", "ALPHABET: a b\nB1 = a | 1 <= C2\nOut = B1\nC2 = #<(1) B1\n")
    assertEquals(stdout(Cli.compileCrasp(program.toString, None, "Out", 8, 50, 300, 0)), (1, "UNSUPPORTED\n"))
  }

  test("the Horn-clause route races Z3 and Eldarica and decodes Eldarica's witness") {
    val (a, b) = (write("a.crasp", equalCounts), write("b.crasp", atMost))
    def solver(name: String, output: String) = script(name, s"cat > /dev/null; printf '$output'")
    val cases = List(
      (solver("z3-sat", "sat\\n"), solver("eld-slow", "unknown\\n"), 0, "PROVED"),
      (solver("z3-unknown", "unknown\\n"), solver("eld-unknown", "unknown\\n"), 3, "UNKNOWN"),
      // State (len, #b) after the empty prefix; the query step reads b.
      (solver("z3-unknown2", "unknown\\n"), solver("eld-unsat", "unsat\\n\\n0: FALSE -> 1\\n1: Inv(0, 0)\\n"), 2,
        "NOT PROVED"))
    var witness: Option[List[String]] = None
    for (z3, eld, code, verdict) <- cases do
      val (out, o, _) = captured()
      val v = Cli.verifyCrasp(Cli.VerifyArgs("crasp", "equivalent", a.toString, Some(b.toString), 30, "chc",
        z3 = Some(z3), eldarica = Some(eld)), out)
      assertEquals(v.code, code)
      assertEquals(o().strip, verdict)
      witness = v.witness
    assertEquals(witness, Some(List("b")))
  }

  test("the kind2-ts route sends one Lustre node and decodes the symbol stream") {
    val (a, b) = (write("a.crasp", equalCounts), write("b.crasp", atMost))
    val input = root.resolve("kind2-input")
    val xml = "<Results><Property name=\\\"P\\\"><Answer>falsifiable</Answer><CounterExample><Node name=\\\"top\\\">" +
      "<Stream name=\\\"S\\\" type=\\\"int\\\" class=\\\"input\\\"><Value instant=\\\"0\\\">0</Value>" +
      "<Value instant=\\\"1\\\">1</Value><Value instant=\\\"2\\\">1</Value></Stream></Node></CounterExample>" +
      "</Property></Results>"
    val kind2 = script("kind2-ts", s"""cat > $input; echo "$xml"""")
    val (out, o, _) = captured()
    val v = Cli.verifyCrasp(Cli.VerifyArgs("crasp", "equivalent", a.toString, Some(b.toString), 30, "kind2-ts",
      kind2 = Some(kind2), z3 = Some("/nonexistent/z3")), out)
    assertEquals(v, Cli.Verdict(2, Some(List("a", "b", "b"))))
    assert(Files.readString(input).contains("node top (S: int)"))
    assertEquals(o().strip, "NOT PROVED")
  }
