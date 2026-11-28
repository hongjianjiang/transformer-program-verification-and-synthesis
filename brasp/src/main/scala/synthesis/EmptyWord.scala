package brasp.synthesis

import brasp.{Brasp, BraspText}
import java.nio.file.{Files, Path}
import scala.util.Try

/** Whether each program accepts the empty word (its output at BOS), for many
  * programs in one JVM. Reads one program path per line from FILE; prints
  * `path<TAB>true|false|error: message`. Used to audit equivalence results
  * from routes that decide nonempty words only.
  */
object EmptyWord:
  def main(args: Array[String]): Unit =
    require(args.length == 1, "Usage: brasp.synthesis.EmptyWord PATHS_FILE")
    val out = new java.io.PrintWriter(new java.io.BufferedWriter(new java.io.OutputStreamWriter(System.out)))
    for line <- Files.readAllLines(Path.of(args(0))).toArray(Array.empty[String]) if line.trim.nonEmpty do
      val answer = Try {
        val text = Files.readString(Path.of(line))
        val program = if line.endsWith(".json") then Brasp.fromJson(brasp.Json.parse(text)) else BraspText.parse(text)
        Brasp.accepts(program, Vector.empty).toString
      }.recover { case e => "error: " + Option(e.getMessage).getOrElse(e.toString).linesIterator.nextOption.getOrElse("") }.get
      out.println(s"$line\t$answer")
    out.flush()
