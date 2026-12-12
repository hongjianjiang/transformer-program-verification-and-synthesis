package raspv.crasp

/** The C-RASP abstract syntax of the translator (rasptranslation.rasp.ast_nodes).
  *
  * Constants keep their source text, as the Python parser did: the Lustre
  * translation prints them verbatim. `repr` prints a node as Python's
  * dataclass repr; the transformer compiler names slots after it. */
sealed trait Syntax:
  def repr: String

sealed trait BoolExpr extends Syntax
sealed trait CountExpr extends Syntax

private def q(s: String): String =
  if s.contains("'") && !s.contains("\"") then "\"" + s + "\""
  else "'" + s.flatMap { case '\'' => "\\'"; case '\\' => "\\\\"; case c => c.toString } + "'"

private def opt(i: Option[Int]): String = i.fold("None")(_.toString)

final case class BoolExprAnd(left: BoolExpr, right: BoolExpr) extends BoolExpr:
  def repr = s"BoolExprAnd(left=${left.repr}, right=${right.repr})"
final case class BoolExprOr(left: BoolExpr, right: BoolExpr) extends BoolExpr:
  def repr = s"BoolExprOr(left=${left.repr}, right=${right.repr})"
final case class BoolExprNot(expr: BoolExpr) extends BoolExpr:
  def repr = s"BoolExprNot(expr=${expr.repr})"
final case class BoolAtomBoolRule(boolRuleName: String) extends BoolExpr:
  def repr = s"BoolAtomBoolRule(bool_rule_name=${q(boolRuleName)})"
final case class BoolAtomInitial(char: String) extends BoolExpr:
  def repr = s"BoolAtomInitial(char=${q(char)})"
final case class BoolAtomComparison(strict: Boolean, left: CountExpr, right: CountExpr) extends BoolExpr:
  def repr = s"BoolAtomComparison(strict=${if strict then "True" else "False"}, left=${left.repr}, right=${right.repr})"
final case class BoolAtomEqual(left: CountExpr, right: CountExpr) extends BoolExpr:
  def repr = s"BoolAtomEqual(left=${left.repr}, right=${right.repr})"
/** The current position i satisfies i % period == offset. */
final case class BoolAtomPositionPeriod(period: Int, offset: Int) extends BoolExpr:
  def repr = s"BoolAtomPositionPeriod(period=$period, offset=$offset)"

/** #P over all positions so far; with a start only, P at that many steps back;
  * with both, P over that window of earlier positions. */
final case class CountAtomCounting(boolExpr: BoolExpr, rangeStart: Option[Int] = None, rangeEnd: Option[Int] = None)
    extends CountExpr:
  def repr = s"CountAtomCounting(bool_expr=${boolExpr.repr}, range_start=${opt(rangeStart)}, range_end=${opt(rangeEnd)})"
final case class CountExprConditional(boolRuleName: String, exprThen: CountExpr, exprElse: CountExpr) extends CountExpr:
  def repr = s"CountExprConditional(bool_rule_name=${q(boolRuleName)}, expr_then=${exprThen.repr}, expr_else=${exprElse.repr})"
final case class CountExprAdd(left: CountExpr, right: CountExpr) extends CountExpr:
  def repr = s"CountExprAdd(left=${left.repr}, right=${right.repr})"
final case class CountExprSubtract(left: CountExpr, right: CountExpr) extends CountExpr:
  def repr = s"CountExprSubtract(left=${left.repr}, right=${right.repr})"
final case class CountExprMin(left: CountExpr, right: CountExpr) extends CountExpr:
  def repr = s"CountExprMin(left=${left.repr}, right=${right.repr})"
final case class CountExprMax(left: CountExpr, right: CountExpr) extends CountExpr:
  def repr = s"CountExprMax(left=${left.repr}, right=${right.repr})"
final case class CountAtomConst(value: String) extends CountExpr:
  def repr = s"CountAtomConst(value=${q(value)})"
  def intValue: Int = value.trim.toInt
final case class CountAtomCountRule(countRuleName: String) extends CountExpr:
  def repr = s"CountAtomCountRule(count_rule_name=${q(countRuleName)})"

final case class BoolRule(name: String, body: BoolExpr)
final case class CountRule(name: String, body: CountExpr)

final case class CRASP(alphabet: Set[String], boolRules: List[BoolRule], countRules: List[CountRule])

object Ast:
  /** Direct subexpressions, in field order. */
  def children(e: Syntax): List[Syntax] = e match
    case BoolExprAnd(l, r)           => List(l, r)
    case BoolExprOr(l, r)            => List(l, r)
    case BoolExprNot(x)              => List(x)
    case BoolAtomComparison(_, l, r) => List(l, r)
    case BoolAtomEqual(l, r)         => List(l, r)
    case CountAtomCounting(b, _, _)  => List(b)
    case CountExprConditional(_, t, f) => List(t, f)
    case CountExprAdd(l, r)          => List(l, r)
    case CountExprSubtract(l, r)     => List(l, r)
    case CountExprMin(l, r)          => List(l, r)
    case CountExprMax(l, r)          => List(l, r)
    case _                           => Nil

  /** Positions [lo, hi] a counting atom reads at position i (before clipping). */
  def window(e: CountAtomCounting, i: Int): (Int, Int) = (e.rangeStart, e.rangeEnd) match
    case (None, None)       => (0, i)
    case (Some(s), None)    => (i - s, i - s)
    case (None, Some(t))    => (i - t, i)
    case (Some(s), Some(t)) => (math.min(i - t, i - s), math.max(i - t, i - s))

  /** Offsets k >= 0 (position i - k) a windowed atom reads; None for a prefix count. */
  def offsets(e: CountAtomCounting): Option[List[Int]] =
    if e.rangeStart.isEmpty && e.rangeEnd.isEmpty then None
    else
      val (lo, hi) = window(e, 0)
      Some((lo to hi).filter(_ <= 0).map(p => -p).distinct.sorted.toList)
