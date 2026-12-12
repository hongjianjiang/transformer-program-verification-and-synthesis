package raspv.golden

import java.nio.file.{Files, Path, Paths}
import scala.jdk.CollectionConverters.*
import raspv.crasp.*

/** The Scala side of cli/golden/make_golden.py: the same files, for diff -r.
  * Run from the repository root (or set -Dgolden.root): GoldenDump OUTDIR [kinds...]. */
object GoldenDump:
  val Skip = List("/target/", "/.git/", "/node_modules/")

  def main(args: Array[String]): Unit =
    val out = Paths.get(args(0))
    val kinds = args.drop(1).toSet
    def want(k: String) = kinds.isEmpty || kinds.contains(k)
    val root = Paths.get(sys.props.getOrElse("golden.root", ".")).toAbsolutePath.normalize
    val files = Files.walk(root).iterator.asScala
      .filter(p => p.toString.endsWith(".crasp") && Files.isRegularFile(p))
      .map(p => root.relativize(p).toString)
      .filterNot(f => Skip.exists(s => ("/" + f).contains(s)))
      .toList.sorted(using PyOrdering)
    def write(kind: String, name: String, text: String): Unit =
      val d = out.resolve(kind)
      Files.createDirectories(d)
      Files.writeString(d.resolve(name), text)
    def err(e: Throwable) = s"ERROR ${e.getClass.getSimpleName}: ${e.getMessage}\n"
    val programs = scala.collection.mutable.Map.empty[String, CRASP]
    for f <- files do
      val k = f.replace("/", "__")
      try
        val p = Parser.parseFile(root.resolve(f))
        programs(f) = p
        if want("parse") then
          val lines = List("alphabet: " + p.alphabet.toList.sorted(using PyOrdering).mkString(" ")) ++
            p.boolRules.map(r => s"B ${r.name} = ${r.body.repr}") ++ p.countRules.map(r => s"C ${r.name} = ${r.body.repr}")
          write("parse", k, lines.mkString("\n") + "\n")
        if p.boolRules.exists(_.name == "Out") then
          if want("lustre-check") then
            try write("lustre-check", k, Properties.craspToLustre(p, "Out"))
            catch case e: Exception => write("lustre-check", k, err(e))
          Extra.perProgram(p, k, write, err, want)
      catch case e: Exception => if want("parse") then write("parse", k, err(e))
    for (a, b, rel) <- pairs(root) do
      val k = sha1(s"$a|$b|$rel").take(16)
      val header = s"$a\n$b\n$rel\n"
      if !programs.contains(a) || !programs.contains(b) then
        if want("pair") then write("pair", k, header + "unparsed\n")
      else
        if want("pair") then write("pair", k, header)
        val (pa, pb) = (programs(a), programs(b))
        if want("lustre-pair") then
          try write("lustre-pair", k, Properties.compareToLustre(pa, "Out", pb, "Out", Comparison.of(rel)))
          catch case e: Exception => write("lustre-pair", k, err(e))
        Extra.perPair(pa, pb, rel, k, write, err, want)

  def sha1(s: String): String =
    java.security.MessageDigest.getInstance("SHA-1").digest(s.getBytes("UTF-8")).map(b => f"${b & 0xff}%02x").mkString

  def pairs(root: Path): List[(String, String, String)] =
    import raspv.util.Json
    val found = scala.collection.mutable.ArrayBuffer.empty[(String, String, String)]
    for jl <- List("benchmarks/learning/results/chc-20261206b/learned.jsonl",
        "benchmarks/learning/results/chc-20261206b/synth.jsonl",
        "benchmarks/literature/results/chc-20261206.jsonl") do
      for line <- Files.readAllLines(root.resolve(jl)).asScala if line.trim.nonEmpty do
        val r = Json.parse(line).obj
        found += ((r("reference").str, r("program").str, "equivalent"))
    for line <- Files.readAllLines(root.resolve("benchmarks/literature/results/pairs.jsonl")).asScala if line.trim.nonEmpty do
      val r = Json.parse(line).obj
      if r.get("language").map(_.str).contains("crasp") then
        val a = s"benchmarks/literature/programs/crasp/${r("left").str}.crasp"
        val b = s"benchmarks/literature/programs/crasp/${r("right").str}.crasp"
        if Files.exists(root.resolve(a)) && Files.exists(root.resolve(b)) then found += ((a, b, r("relation").str))
    found.distinct.toList
