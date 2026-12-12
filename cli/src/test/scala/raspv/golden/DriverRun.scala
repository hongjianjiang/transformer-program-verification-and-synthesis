package raspv.golden

import java.nio.file.Path
import raspv.brasp.Drivers
import raspv.util.Json

/** Test harness: run one B-RASP baseline driver and print its record. */
object DriverRun:
  def main(args: Array[String]): Unit =
    val Array(route, input, jar, bin, timeout, work) = args
    val in = Path.of(input)
    val j = Path.of(jar)
    val b = Path.of(bin)
    val t = timeout.toDouble
    val record = route match
      case "aalta" => Drivers.aalta(in, j, b.resolve("aaltaf"), t)
      case "lisa" | "lydia" | "black" => Drivers.ltlf(in, route, j, b, b.resolve("aaltaf"), t)
      case r if r.startsWith("nusmv-circuit-") =>
        Drivers.nusmvCircuit(in, r.stripPrefix("nusmv-circuit-"), j, b.resolve("NuSMV"), t)
      case r => Drivers.nusmv(in, r.stripPrefix("nusmv-"), j, b.resolve("NuSMV"), t, Path.of(work))
    println(Json.dumps(Drivers.json(record)))
