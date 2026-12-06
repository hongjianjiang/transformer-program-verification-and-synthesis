package LS

import Crasp.*

/** A labelled sample encoded once for scoring many candidate programs:
  * every word is an array of symbol indices.
  */
final class EncodedSample private (
  val symbols: Map[String, Int],
  val words: Array[Array[Int]],
  val labels: Array[Boolean]
):
  def size: Int = words.length

object EncodedSample:
  def apply(examples: Seq[(Vector[String], Boolean)]): EncodedSample =
    val symbols = scala.collection.mutable.LinkedHashMap.empty[String, Int]
    val words = examples.iterator.map { (word, _) =>
      val encoded = new Array[Int](word.length)
      var i = 0
      while i < encoded.length do
        encoded(i) = symbols.getOrElseUpdate(word(i), symbols.size)
        i += 1
      encoded
    }.toArray
    new EncodedSample(symbols.toMap, words, examples.iterator.map(_._2).toArray)

/** Compiled evaluator for scoring a candidate on an [[EncodedSample]].
  *
  * It computes exactly what [[CRASPEvaluator.classifyWith]] computes (the
  * output rule at the last position; the empty word is rejected) for programs
  * without a same-position dependency cycle, which is the only kind the
  * learner scores ([[StaticCycles]]). The differences are in cost only:
  *
  *   - rule names and letters are resolved to indices once per program
  *     instead of at every reference;
  *   - a prefix count `#P` is extended by one position at a time and kept per
  *     word, so a word of length n costs O(n) per count instead of O(n^2);
  *   - memo tables are invalidated by a generation stamp, not cleared.
  *
  * Evaluation stays lazy and keeps the reference evaluator's order (`&`/`|`
  * short-circuit, conditionals evaluate one branch), so an unknown rule name
  * or a followed cycle raises IllegalArgumentException in the same cases.
  */
final class FastEvaluator(program: CRASP, outName: String, sample: EncodedSample):
  private val boolRules = program.boolRules.toArray
  private val countRules = program.countRules.toArray
  // Same name resolution as CRASPEvaluator: case-insensitive, the last duplicate wins.
  private val boolIndex = boolRules.map(_.name.toLowerCase).zipWithIndex.toMap
  private val countIndex = countRules.map(_.name.toLowerCase).zipWithIndex.toMap
  if !boolRules.exists(_.name == "Out") then
    throw new IllegalArgumentException("CRASP program has no BoolRule named 'Out'")

  private var word: Array[Int] = Array.emptyIntArray
  private var length = 0
  private var generation = 0
  private var capacity = 0
  // Per (rule, position): generation * 4 + state, state 1 = in progress, 2 = done.
  private var boolStamp = Array.emptyIntArray
  private var boolValue = Array.emptyBooleanArray
  private var countStamp = Array.emptyIntArray
  private var countValue = Array.emptyIntArray
  private val prefixNodes = scala.collection.mutable.ArrayBuffer.empty[PrefixCount]

  private abstract class B:
    def eval(pos: Int): Boolean
  private abstract class C:
    def eval(pos: Int): Int

  private final class And(l: B, r: B) extends B:
    def eval(pos: Int): Boolean = l.eval(pos) && r.eval(pos)
  private final class Or(l: B, r: B) extends B:
    def eval(pos: Int): Boolean = l.eval(pos) || r.eval(pos)
  private final class Not(e: B) extends B:
    def eval(pos: Int): Boolean = !e.eval(pos)
  private final class Letter(symbol: Int) extends B:
    def eval(pos: Int): Boolean = pos >= 0 && pos < length && word(pos) == symbol
  private final class Period(period: Int, offset: Int) extends B:
    def eval(pos: Int): Boolean = period > 0 && ((pos % period) + period) % period == offset
  private final class RunParity(symbol: Int) extends B:
    def eval(pos: Int): Boolean =
      if pos < 0 || pos >= length || word(pos) != symbol then false
      else
        var k = pos
        while k > 0 && word(k - 1) == symbol do k -= 1
        ((pos - k + 1) & 1) == 1
  private final class BoolRef(index: Int) extends B:
    def eval(pos: Int): Boolean = boolRule(index, pos)
  private final class UnknownBool(message: String) extends B:
    def eval(pos: Int): Boolean = throw new IllegalArgumentException(message)
  private final class Less(strict: Boolean, l: C, r: C) extends B:
    def eval(pos: Int): Boolean =
      val a = l.eval(pos)
      val b = r.eval(pos)
      if strict then a < b else a <= b
  private final class Equal(l: C, r: C) extends B:
    def eval(pos: Int): Boolean = l.eval(pos) == r.eval(pos)

  private final class Const(value: Int) extends C:
    def eval(pos: Int): Int = value
  private final class CountRef(index: Int) extends C:
    def eval(pos: Int): Int = countRule(index, pos)
  private final class UnknownCount(message: String) extends C:
    def eval(pos: Int): Int = throw new IllegalArgumentException(message)
  private final class Conditional(guard: B, t: C, e: C) extends C:
    def eval(pos: Int): Int = if guard.eval(pos) then t.eval(pos) else e.eval(pos)
  private final class Add(l: C, r: C) extends C:
    def eval(pos: Int): Int = l.eval(pos) + r.eval(pos)
  private final class Subtract(l: C, r: C) extends C:
    def eval(pos: Int): Int = l.eval(pos) - r.eval(pos)
  private final class Min(l: C, r: C) extends C:
    def eval(pos: Int): Int = math.min(l.eval(pos), r.eval(pos))
  private final class Max(l: C, r: C) extends C:
    def eval(pos: Int): Int = math.max(l.eval(pos), r.eval(pos))

  /** `#P`: positions 0..pos at which P holds, extended incrementally per word. */
  private final class PrefixCount(body: B) extends C:
    var counts = Array.emptyIntArray
    var filled = 0 // counts(0 until filled) are valid for the current word
    var stamp = -1
    def eval(pos: Int): Int =
      if length == 0 then 0
      else if pos < 0 then 0
      else
        if stamp != generation then
          stamp = generation
          filled = 0
        val end = math.min(length - 1, pos)
        while filled <= end do
          // `filled` advances only after body.eval returns, so an exception leaves the table consistent.
          val before = if filled == 0 then 0 else counts(filled - 1)
          val j = filled
          val here = if body.eval(j) then 1 else 0
          // A nested evaluation of this same atom may already have extended the table.
          if filled == j then
            counts(j) = before + here
            filled = j + 1
        counts(end)

  /** A count over a window relative to the current position (CRASPEvaluator's range rules). */
  private final class WindowCount(body: B, start: Option[Int], finish: Option[Int]) extends C:
    def eval(pos: Int): Int =
      if length == 0 then 0
      else
        val (lo0, hi0) = (start, finish) match
          case (Some(s), None) => (pos - s, pos - s)
          case (Some(s), Some(e)) => (pos - e, pos - s)
          case (None, Some(e)) => (pos - e, pos)
          case (None, None) => (0, pos)
        val lo = math.max(0, math.min(lo0, hi0))
        val hi = math.min(pos, math.max(lo0, hi0))
        if hi < 0 || lo >= length || lo > hi then 0
        else
          var c = 0
          var j = lo
          val end = math.min(length - 1, hi)
          while j <= end do
            if body.eval(j) then c += 1
            j += 1
          c

  private def compile(e: BoolExpr): B = e match
    case BoolExprAnd(l, r) => And(compile(l), compile(r))
    case BoolExprOr(l, r) => Or(compile(l), compile(r))
    case BoolExprNot(x) => Not(compile(x))
    case BoolAtomInitial(ch) => Letter(sample.symbols.getOrElse(ch, -1))
    case BoolAtomPositionPeriod(period, offset) => Period(period, offset)
    case BoolAtomRunParity(ch) => RunParity(sample.symbols.getOrElse(ch, -1))
    case BoolAtomBoolRule(name) => boolReference(name, s"Unknown bool rule: $name")
    case BoolAtomComparison(strict, l, r) => Less(strict, compile(l), compile(r))
    case BoolAtomEqual(l, r) => Equal(compile(l), compile(r))

  private def boolReference(name: String, message: String): B =
    boolIndex.get(name.toLowerCase) match
      case Some(index) => BoolRef(index)
      case None => UnknownBool(message)

  private def compile(e: CountExpr): C = e match
    case CountAtomConst(v) => Const(v)
    case CountAtomCountRule(name) =>
      countIndex.get(name.toLowerCase) match
        case Some(index) => CountRef(index)
        case None => UnknownCount(s"Unknown count rule: $name")
    case CountAtomCounting(body, None, None) =>
      val node = PrefixCount(compile(body))
      prefixNodes += node
      node
    case CountAtomCounting(body, start, finish) => WindowCount(compile(body), start, finish)
    case CountExprConditional(guard, t, f) =>
      Conditional(boolReference(guard, s"Unknown bool guard rule: $guard"), compile(t), compile(f))
    case CountExprAdd(l, r) => Add(compile(l), compile(r))
    case CountExprSubtract(l, r) => Subtract(compile(l), compile(r))
    case CountExprMin(l, r) => Min(compile(l), compile(r))
    case CountExprMax(l, r) => Max(compile(l), compile(r))

  private val boolBodies: Array[B] = boolRules.map(r => compile(r.body))
  private val countBodies: Array[C] = countRules.map(r => compile(r.body))
  private val output: B = boolReference(outName, s"Unknown output bool rule: $outName")

  private def boolRule(index: Int, pos: Int): Boolean =
    if pos < 0 || pos >= length then false
    else
      val slot = index * capacity + pos
      val stamp = boolStamp(slot)
      if stamp == generation * 4 + 2 then boolValue(slot)
      else if stamp == generation * 4 + 1 then
        throw new IllegalArgumentException(s"Cyclic bool rule dependency: '${boolRules(index).name}' at pos=$pos")
      else
        boolStamp(slot) = generation * 4 + 1
        val v = boolBodies(index).eval(pos)
        boolValue(slot) = v
        boolStamp(slot) = generation * 4 + 2
        v

  private def countRule(index: Int, pos: Int): Int =
    if pos < 0 || pos >= length then 0
    else
      val slot = index * capacity + pos
      val stamp = countStamp(slot)
      if stamp == generation * 4 + 2 then countValue(slot)
      else if stamp == generation * 4 + 1 then
        throw new IllegalArgumentException(s"Cyclic count rule dependency: '${countRules(index).name}' at pos=$pos")
      else
        countStamp(slot) = generation * 4 + 1
        val v = countBodies(index).eval(pos)
        countValue(slot) = v
        countStamp(slot) = generation * 4 + 2
        v

  private def prepare(w: Array[Int]): Unit =
    if w.length > capacity then
      capacity = math.max(w.length, capacity * 2 + 16)
      boolStamp = new Array[Int](boolRules.length * capacity)
      boolValue = new Array[Boolean](boolRules.length * capacity)
      countStamp = new Array[Int](countRules.length * capacity)
      countValue = new Array[Int](countRules.length * capacity)
      prefixNodes.foreach(n => n.counts = new Array[Int](capacity))
    generation += 1
    word = w
    length = w.length

  /** The output rule at the last position of sample word `i`; false for the empty word. */
  def classify(i: Int): Boolean =
    val w = sample.words(i)
    if w.isEmpty then false
    else
      prepare(w)
      output.eval(w.length - 1)

  /** Number of sample words whose classification differs from their label. */
  def misclassified(): Int =
    var bad = 0
    var i = 0
    while i < sample.size do
      if classify(i) != sample.labels(i) then bad += 1
      i += 1
    bad
