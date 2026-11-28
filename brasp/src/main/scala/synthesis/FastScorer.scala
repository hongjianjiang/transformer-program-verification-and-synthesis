package brasp.synthesis

import brasp.*
import brasp.BooleanExpression.*
import brasp.Subprogram.*
import java.util.concurrent.{Callable, ExecutorService, Executors, ThreadFactory}

/** Sample scoring for `LocalSearch`, equivalent to `Brasp.accepts` on every
  * example but much faster:
  *
  *  - compiled: words are symbol-index arrays, subprograms are numbered, and
  *    each node's values over a word are one `Array[Boolean]`; attention scans
  *    stop at the first (leftmost) or last (rightmost) matching position
  *    instead of collecting every candidate;
  *  - incremental: a candidate that differs from the current program in one
  *    node reuses the current program's arrays for every node that does not
  *    depend on the changed one, and only live nodes are ever computed;
  *  - parallel: words are scored in independent chunks on `threads` workers.
  *
  * Scores are exact, so the search trajectory (and the learned program) for a
  * given seed is the same as with `Brasp.accepts`.
  */
final class FastScorer(
    names: Vector[String],
    alphabet: Vector[String],
    data: Vector[LocalSearch.Example],
    threads: Int,
):
  import FastScorer.*

  private val index: Map[String, Int] = names.zipWithIndex.toMap
  private val symbolIndex: Map[String, Int] = alphabet.zipWithIndex.toMap
  private val words: Array[Array[Int]] = data.map(_.word.map(symbolIndex).toArray).toArray
  private val labels: Array[Boolean] = data.map(_.accepted).toArray
  private val chunks: Vector[(Int, Int)] =
    val parts = math.max(1, math.min(threads, data.size))
    val size = (data.size + parts - 1) / parts
    (0 until data.size by size).map(s => (s, math.min(data.size, s + size))).toVector
  private val pool: Option[ExecutorService] =
    if chunks.size <= 1 then None
    else Some(Executors.newFixedThreadPool(chunks.size, new ThreadFactory:
      def newThread(r: Runnable): Thread =
        val t = new Thread(r, "brasp-scorer")
        t.setDaemon(true)
        t))

  def close(): Unit = pool.foreach(_.shutdownNow())

  private def compileExpr(e: BooleanExpression): Expr = e match
    case Const(v) => if v then True else False
    case Ref(name, position) => RefE(index(name), position == Position.J)
    case Not(x) => NotE(compileExpr(x))
    case And(xs) => AndE(xs.map(compileExpr).toArray)
    case Or(xs) => OrE(xs.map(compileExpr).toArray)

  private def compile(s: Subprogram): Node = s match
    case Bos(_) => BosN
    case SymbolNode(_, sym) => SymN(symbolIndex.getOrElse(sym, -1))
    case BooleanNode(_, e) => BoolN(compileExpr(e))
    case RightmostAttention(_, sc, v) => AttN(compileExpr(sc), compileExpr(v), rightmost = true)
    case LeftmostAttention(_, sc, v) => AttN(compileExpr(sc), compileExpr(v), rightmost = false)

  private def refs(e: Expr, out: java.util.BitSet): Unit = e match
    case RefE(i, _) => out.set(i)
    case NotE(x) => refs(x, out)
    case AndE(xs) => xs.foreach(refs(_, out))
    case OrE(xs) => xs.foreach(refs(_, out))
    case _ => ()

  private def nodeRefs(n: Node): java.util.BitSet =
    val out = new java.util.BitSet()
    n match
      case BoolN(e) => refs(e, out)
      case AttN(s, v, _) => refs(s, out); refs(v, out)
      case _ => ()
    out

  /** Live nodes (reachable from the output), as a mask over node indices. */
  private def live(nodes: Array[Node], output: Int): Array[Boolean] =
    val mask = new Array[Boolean](nodes.length)
    mask(output) = true
    var k = output
    while k >= 0 do
      if mask(k) then
        val r = nodeRefs(nodes(k))
        var j = r.nextSetBit(0)
        while j >= 0 do
          mask(j) = true
          j = r.nextSetBit(j + 1)
      k -= 1
    mask

  /** Nodes whose values may differ from `base` because node `changed` did. */
  private def dirty(nodes: Array[Node], changed: Int): Array[Boolean] =
    val mask = new Array[Boolean](nodes.length)
    if changed >= 0 then
      mask(changed) = true
      var k = changed + 1
      while k < nodes.length do
        val r = nodeRefs(nodes(k))
        var j = r.nextSetBit(0)
        while j >= 0 && !mask(k) do
          if mask(j) then mask(k) = true
          j = r.nextSetBit(j + 1)
        k += 1
    mask

  /** Score `program` from scratch. */
  def full(program: Program): State = evaluate(program, None, -1)

  /** Score `program`, which differs from `base.program` at most in node
    * `changed` (or only in its output when `changed` is -1). */
  def incremental(program: Program, base: State, changed: Int): State = evaluate(program, Some(base), changed)

  private def evaluate(program: Program, base: Option[State], changed: Int): State =
    val nodes = base match
      case Some(b) if changed < 0 => b.nodes
      case Some(b) =>
        val copy = b.nodes.clone()
        copy(changed) = compile(program.subprograms(changed))
        copy
      case None => program.subprograms.iterator.map(compile).toArray
    val output = index(program.output)
    val needed = live(nodes, output)
    val recompute = base match
      case Some(_) => dirty(nodes, changed)
      case None => Array.fill(nodes.length)(true)
    val values = new Array[Array[Array[Boolean]]](words.length)
    val accepted = new Array[Boolean](words.length)
    def run(from: Int, until: Int): Unit =
      var w = from
      while w < until do
        val word = words(w)
        val previous = base.map(_.values(w)).orNull
        val row = new Array[Array[Boolean]](nodes.length)
        var k = 0
        while k < nodes.length do
          if needed(k) then
            row(k) =
              if !recompute(k) && previous != null && previous(k) != null then previous(k)
              else evalNode(nodes(k), word, row)
          else if previous != null && !recompute(k) then row(k) = previous(k) // keep for later candidates
          k += 1
        values(w) = row
        accepted(w) = row(output)(word.length)
        w += 1
    pool match
      case None => run(0, words.length)
      case Some(p) =>
        val futures = chunks.map((s, e) => p.submit(new Callable[Unit] { def call(): Unit = run(s, e) }))
        futures.foreach(_.get())
    new State(program, nodes, values, accepted)

  /** Errors of a state: (weighted, raw). */
  def errors(state: State, posWeight: Double, negWeight: Double): (Double, Int) =
    var weighted = 0.0
    var raw = 0
    var w = 0
    while w < labels.length do
      if state.accepted(w) != labels(w) then
        raw += 1
        weighted += (if labels(w) then posWeight else negWeight)
      w += 1
    (weighted, raw)

object FastScorer:
  /** Per-program evaluation state: node arrays per word (null = not computed). */
  final class State private[FastScorer] (
      val program: Program,
      val nodes: Array[Node],
      val values: Array[Array[Array[Boolean]]],
      val accepted: Array[Boolean],
  )

  sealed trait Expr
  case object True extends Expr
  case object False extends Expr
  final case class RefE(node: Int, atJ: Boolean) extends Expr
  final case class NotE(x: Expr) extends Expr
  final case class AndE(xs: Array[Expr]) extends Expr
  final case class OrE(xs: Array[Expr]) extends Expr

  sealed trait Node
  case object BosN extends Node
  final case class SymN(symbol: Int) extends Node
  final case class BoolN(e: Expr) extends Node
  final case class AttN(score: Expr, value: Expr, rightmost: Boolean) extends Node

  private def eval(e: Expr, row: Array[Array[Boolean]], q: Int, w: Int): Boolean = e match
    case True => true
    case False => false
    case RefE(n, atJ) => row(n)(if atJ then w else q)
    case NotE(x) => !eval(x, row, q, w)
    case AndE(xs) =>
      var i = 0
      while i < xs.length do
        if !eval(xs(i), row, q, w) then return false
        i += 1
      true
    case OrE(xs) =>
      var i = 0
      while i < xs.length do
        if eval(xs(i), row, q, w) then return true
        i += 1
      false

  /** Values of one node at positions 0 (BOS) .. |word|, as in `Brasp.evaluate`. */
  private def evalNode(node: Node, word: Array[Int], row: Array[Array[Boolean]]): Array[Boolean] =
    val n = word.length
    val out = new Array[Boolean](n + 1)
    node match
      case BosN => out(0) = true
      case SymN(s) =>
        var q = 1
        while q <= n do
          out(q) = word(q - 1) == s
          q += 1
      case BoolN(e) =>
        var q = 0
        while q <= n do
          out(q) = eval(e, row, q, q)
          q += 1
      case AttN(score, value, rightmost) =>
        var q = 0
        while q <= n do
          // Strict past: candidates are 0 <= w < q; no candidate means false.
          var found = -1
          if rightmost then
            var w = q - 1
            while w >= 0 && found < 0 do
              if eval(score, row, q, w) then found = w
              w -= 1
          else
            var w = 0
            while w < q && found < 0 do
              if eval(score, row, q, w) then found = w
              w += 1
          out(q) = found >= 0 && eval(value, row, q, found)
          q += 1
    out
