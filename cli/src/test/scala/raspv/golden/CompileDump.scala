package raspv.golden

import raspv.crasp.*
import raspv.util.Json

object CompileDump:
  def dump(p: CRASP, ws: List[List[String]], k: String, write: Extra.W, err: Throwable => String): Unit =
    try
      val m = Transformer.compile(p, "Out")
      val summary = Json.obj(
        "blocks" -> Json.num(m.blocks.length.toLong),
        "d_model" -> Json.num(m.dModel.toLong),
        "ffn_hidden" -> Json.Arr(m.ffnHidden.map(x => Json.num(x.toLong))),
        "heads" -> Json.Arr(m.heads.map(x => Json.num(x.toLong))),
        "parameters" -> Json.num(m.parameters),
        "periodic_encodings" -> Json.Arr(m.periods.map(_._1).sorted.map(x => Json.num(x.toLong))),
        "relative_offset_heads" -> Json.num(m.relativeOffsetHeads.toLong))
      val lines = List(
        Json.dumps(summary),
        "slots: " + Json.dumps(Json.strs(m.slots.sorted(using PyOrdering))),
        s"readout: ${m.slots(m.readout)}",
        "periods: " + Json.dumps(Json.Obj(scala.collection.immutable.ListMap.from(
          m.periods.sortBy(_._1).map((a, b) => a.toString -> Json.num(b.length.toLong))))),
        "offsets: " + Json.dumps(Json.Arr(m.blocks.flatMap(_.heads.flatMap(_.offset)).sorted.map(x => Json.num(x.toLong)))),
        "accepts: " + ws.take(400).map(w => if m.accepts(w) then "1" else "0").mkString)
      write("compile", k, lines.mkString("\n") + "\n")
    catch case e: Exception => write("compile", k, err(e))
