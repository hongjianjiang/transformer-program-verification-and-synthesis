package raspv.golden

import raspv.crasp.*

object Extra:
  type W = (String, String, String) => Unit

  /** Words in length-lexicographic order up to the budget (as make_golden.words). */
  def words(alphabet: List[String], budget: Int = 1500): List[List[String]] =
    var out = List(List.empty[String])
    var layer = List(List.empty[String])
    var n = 1
    while true do
      layer = layer.flatMap(w => alphabet.map(a => w :+ a))
      if out.length + layer.length > budget || n > 12 then return out
      out = out ++ layer
      n += 1
    out

  def perProgram(p: CRASP, k: String, write: W, err: Throwable => String, want: String => Boolean): Unit =
    if want("chc-check") then
      try write("chc-check", k, Chc.Encoder(p, None, "Out").smtlib("check"))
      catch case e: Exception => write("chc-check", k, err(e))
    val alphabet = p.alphabet.toList.sorted(using PyOrdering)
    val ws = words(alphabet)
    if want("eval") then
      try
        val ev = Evaluator(p)
        write("eval", k, ws.map(w => if ev.accepts(w, "Out") then "1" else "0").mkString + "\n")
      catch case e: Exception => write("eval", k, err(e))
    if want("compile") then CompileDump.dump(p, ws, k, write, err)

  def perPair(a: CRASP, b: CRASP, rel: String, k: String, write: W, err: Throwable => String,
      want: String => Boolean): Unit =
    if want("chc-pair") then
      try
        val enc = Chc.Encoder(a, Some(b), "Out", "Out")
        write("chc-pair", k, enc.smtlib(rel))
        val lemmas = Chc.linearLemmas(enc, Some(sys.env.getOrElse("Z3_BIN", "z3")))
        write("lemmas-pair", k, lemmas.map(_ + "\n").mkString)
        write("chc-pair-lemmas", k, enc.smtlib(rel, lemmas))
        write("kind2ts-pair", k, Chc.lustre(enc, rel, lemmas))
      catch case e: Exception => write("chc-pair", k, err(e))
    if want("violation-pair") then
      try
        val w = Chc.shortestViolation(a, Some(b), rel, "Out", "Out", maxLength = 7, limit = 20000)
        write("violation-pair", k, w.fold("none")(_.mkString(" ")) + "\n")
      catch case e: Exception => write("violation-pair", k, err(e))
