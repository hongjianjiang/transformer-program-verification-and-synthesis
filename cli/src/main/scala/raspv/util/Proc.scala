package raspv.util

import java.io.{File, InputStream}
import java.nio.charset.StandardCharsets.UTF_8
import java.nio.file.{Files, Path, Paths}
import java.util.concurrent.TimeUnit
import scala.jdk.CollectionConverters.*

final case class Completed(command: List[String], code: Int, stdout: String, stderr: String)

final class TimeoutExpired(val command: List[String], val seconds: Double)
    extends Exception(s"Command '${command.mkString(" ")}' timed out after $seconds seconds")

/** Child processes: time limits that also stop every descendant (Kind2 and
  * the solver drivers start solvers of their own), and races. */
object Proc:

  /** shutil.which: a path with a slash if it is an executable file, otherwise
    * the first match on PATH. */
  def which(name: String): Option[String] =
    def ok(f: File) = f.isFile && f.canExecute
    if name.contains(File.separator) then Option.when(ok(File(name)))(name)
    else
      sys.env.getOrElse("PATH", "").split(File.pathSeparator).iterator
        .filter(_.nonEmpty).map(d => File(d, name)).find(ok).map(_.getPath)

  /** Kill a process and all its descendants. */
  def killTree(p: Process): Unit =
    val handles = p.descendants().iterator().asScala.toList :+ p.toHandle
    handles.foreach(h => try h.destroyForcibly() catch case _: Exception => ())

  private def drain(in: InputStream): java.util.concurrent.Future[String] =
    val task = java.util.concurrent.FutureTask[String](() => String(in.readAllBytes(), UTF_8))
    val t = Thread(task)
    t.setDaemon(true)
    t.start()
    task

  /** Start a process; stdout/stderr are captured unless inherit is set. */
  def start(command: List[String], cwd: Option[Path] = None, inherit: Boolean = false,
      inheritStderr: Boolean = false, stdinGiven: Boolean = false, env: Map[String, String] = Map.empty): Process =
    val pb = ProcessBuilder(command.asJava)
    cwd.foreach(d => pb.directory(d.toFile))
    env.foreach((k, v) => pb.environment().put(k, v))
    if inherit then pb.inheritIO()
    else if inheritStderr then pb.redirectError(ProcessBuilder.Redirect.INHERIT)
    if !stdinGiven && !inherit then pb.redirectInput(ProcessBuilder.Redirect.INHERIT)
    pb.start()

  /** subprocess.run with a time limit (seconds, None: no limit) that also stops
    * the descendants. Throws TimeoutExpired after killing them. With capture
    * off, the child writes to our stdout and stderr. */
  def run(command: List[String], timeout: Option[Double] = None, input: Option[String] = None,
      capture: Boolean = true, cwd: Option[Path] = None, stderrToParent: Boolean = false,
      env: Map[String, String] = Map.empty): Completed =
    val pb = ProcessBuilder(command.asJava)
    cwd.foreach(d => pb.directory(d.toFile))
    env.foreach((k, v) => pb.environment().put(k, v))
    if !capture then
      pb.redirectOutput(ProcessBuilder.Redirect.INHERIT)
      pb.redirectError(ProcessBuilder.Redirect.INHERIT)
    else if stderrToParent then pb.redirectError(ProcessBuilder.Redirect.INHERIT)
    if input.isEmpty then pb.redirectInput(ProcessBuilder.Redirect.INHERIT)
    val p = pb.start()
    val out = if capture then Some(drain(p.getInputStream)) else None
    val err = if capture && !stderrToParent then Some(drain(p.getErrorStream)) else None
    val writer = input.map { text =>
      val t = Thread(() =>
        try
          val os = p.getOutputStream
          os.write(text.getBytes(UTF_8)); os.close()
        catch case _: java.io.IOException => ()
      )
      t.setDaemon(true); t.start(); t
    }
    val hook = Thread(() => killTree(p))
    Runtime.getRuntime.addShutdownHook(hook)
    try
      val finished = timeout match
        case Some(s) => p.waitFor((s * 1000).toLong, TimeUnit.MILLISECONDS)
        case None    => p.waitFor(); true
      if !finished then
        killTree(p)
        p.waitFor()
        throw TimeoutExpired(command, timeout.get)
      writer.foreach(_.join())
      Completed(command, p.exitValue, out.map(_.get).getOrElse(""), err.map(_.get).getOrElse(""))
    catch
      case e: InterruptedException => killTree(p); throw e
    finally
      try Runtime.getRuntime.removeShutdownHook(hook) catch case _: IllegalStateException => ()

  /** Run the commands side by side on the same input; the (name, result) of the
    * first whose output `decided` accepts, else of the last to finish within
    * the time limit. TimeoutExpired if none finishes in time. The others are
    * stopped with everything they started. */
  def race(commands: List[(String, List[String])], timeout: Double, input: String,
      decided: String => Boolean): (String, Completed) =
    val queue = java.util.concurrent.LinkedBlockingQueue[(String, Completed)]()
    val procs = commands.map { (name, command) =>
      val p = ProcessBuilder(command.asJava).start()
      (name, command, p)
    }
    for (name, command, p) <- procs do
      val t = Thread(() =>
        val out = drain(p.getInputStream)
        val err = drain(p.getErrorStream)
        try { val os = p.getOutputStream; os.write(input.getBytes(UTF_8)); os.close() }
        catch case _: java.io.IOException => ()
        val code = p.waitFor()
        val (o, e) = try (out.get, err.get) catch case _: Exception => ("", "")
        queue.put((name, Completed(command, code, o, e)))
      )
      t.setDaemon(true); t.start()
    val deadline = System.nanoTime() + (timeout * 1e9).toLong
    var result: Option[(String, Completed)] = None
    try
      var n = 0
      var done = false
      while n < procs.length && !done do
        val left = math.max(0L, deadline - System.nanoTime())
        val r = queue.poll(left, TimeUnit.NANOSECONDS)
        if r == null then
          if result.isEmpty then throw TimeoutExpired(commands.flatMap(_._2), timeout)
          done = true
        else
          result = Some(r)
          n += 1
          if decided(r._2.stdout) then done = true
      result.get
    finally
      for (_, _, p) <- procs if p.isAlive do killTree(p)

  def readFile(p: Path): String = Files.readString(p)
