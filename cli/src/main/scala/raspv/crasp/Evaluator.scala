package raspv.crasp

import scala.collection.mutable

final class CompileError(message: String) extends IllegalArgumentException(message)

/** Reference semantics of C-RASP (rasptranslation.transformer.Evaluator,
  * mirroring crasp/src/main/scala/Crasp/Core.scala): the output rule at the
  * last position; the empty word is rejected. 0-based positions,
  * case-insensitive rule names, the last of duplicate definitions wins. */
final class Evaluator(program: CRASP):
  private val bools = mutable.LinkedHashMap.empty[String, BoolExpr]
  private val counts = mutable.LinkedHashMap.empty[String, CountExpr]
  program.boolRules.foreach(r => bools(r.name.toLowerCase) = r.body)
  program.countRules.foreach(r => counts(r.name.toLowerCase) = r.body)

  def accepts(word: Seq[String], output: String = "Out"): Boolean =
    if word.isEmpty then false
    else Semantics(word.toIndexedSeq).ruleB(output, word.length - 1)

  def semantics(word: Seq[String]): Semantics = Semantics(word.toIndexedSeq)

  final class Semantics(word: IndexedSeq[String]):
    private val memoB = mutable.HashMap.empty[(String, Int), Boolean]
    private val memoC = mutable.HashMap.empty[(String, Int), Int]
    private val n = word.length

    def ruleB(name: String, i: Int): Boolean =
      if i < 0 || i >= n then false
      else
        val key = (name.toLowerCase, i)
        memoB.get(key) match
          case Some(v) => v
          case None =>
            val body = bools.getOrElse(key._1, throw java.util.NoSuchElementException(s"'${key._1}'"))
            val v = exprB(body, i)
            memoB(key) = v
            v

    def ruleC(name: String, i: Int): Int =
      if i < 0 || i >= n then 0
      else
        val key = (name.toLowerCase, i)
        memoC.get(key) match
          case Some(v) => v
          case None =>
            val body = counts.getOrElse(key._1, throw java.util.NoSuchElementException(s"'${key._1}'"))
            val v = exprC(body, i)
            memoC(key) = v
            v

    def exprB(e: BoolExpr, i: Int): Boolean = e match
      case BoolExprAnd(l, r)  => exprB(l, i) && exprB(r, i)
      case BoolExprOr(l, r)   => exprB(l, i) || exprB(r, i)
      case BoolExprNot(x)     => !exprB(x, i)
      case BoolAtomInitial(c) => 0 <= i && i < n && word(i) == c
      case BoolAtomPositionPeriod(p, o) => p > 0 && Math.floorMod(i, p) == o
      case BoolAtomBoolRule(r) => ruleB(r, i)
      case BoolAtomComparison(strict, l, r) =>
        val (a, b) = (exprC(l, i), exprC(r, i))
        if strict then a < b else a <= b
      case BoolAtomEqual(l, r) => exprC(l, i) == exprC(r, i)

    def exprC(e: CountExpr, i: Int): Int = e match
      case c: CountAtomConst      => c.intValue
      case CountAtomCountRule(r)  => ruleC(r, i)
      case c @ CountAtomCounting(b, _, _) =>
        val (lo0, hi0) = Ast.window(c, i)
        val lo = math.max(0, lo0)
        val hi = math.min(math.min(i, hi0), n - 1)
        var s = 0
        var j = lo
        while j <= hi do { if exprB(b, j) then s += 1; j += 1 }
        s
      case CountExprConditional(b, t, f) => if ruleB(b, i) then exprC(t, i) else exprC(f, i)
      case CountExprAdd(l, r)      => exprC(l, i) + exprC(r, i)
      case CountExprSubtract(l, r) => exprC(l, i) - exprC(r, i)
      case CountExprMin(l, r)      => math.min(exprC(l, i), exprC(r, i))
      case CountExprMax(l, r)      => math.max(exprC(l, i), exprC(r, i))
