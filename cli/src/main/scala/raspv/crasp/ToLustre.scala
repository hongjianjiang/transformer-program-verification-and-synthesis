package raspv.crasp

import raspv.lustre.*
import raspv.lustre.{BinaryOperator as Op}

/** C-RASP to Lustre (rasptranslation/translation/crasp_translator.py): one
  * stream per rule, the input stream carries one letter code per instant. */
final class ToLustre(mainFunName: String, inputName: String, outputBoolRuleName: String, alphabetMap: Map[String, Int]):
  import ToLustre.*

  def translate(prog: CRASP): Program =
    val aux = scala.collection.mutable.ArrayBuffer.empty[Node]
    val vars = scala.collection.mutable.ArrayBuffer.empty[Parameter]
    val eqs = scala.collection.mutable.ArrayBuffer.empty[Equation]
    val inVar = Parameter(inputName, LustreType.Int)
    val outVar = Parameter(outputBoolRuleName, LustreType.Bool)
    if hasPositionPeriods(prog) then
      vars += Parameter(PositionVar, LustreType.Int)
      eqs += Equation(PositionVar, BinaryOp(Op.Arrow, IntLiteral(0),
        BinaryOp(Op.Add, Pre(Variable(PositionVar)), IntLiteral(1))))
    if prog.boolRules.exists(_.name == inputName) || prog.countRules.exists(_.name == inputName) then
      throw IllegalArgumentException("Input name {self.input_name} should not be the name of a " +
        "rule in the CRASP program. It should be unique.")
    if !prog.boolRules.exists(_.name == outputBoolRuleName) then
      throw IllegalArgumentException(s"Output bool rule $outputBoolRuleName not found in CRASP program supplied.")
    for r <- prog.boolRules do
      vars += Parameter(r.name, LustreType.Bool)
      eqs += Equation(r.name, boolExpr(r.body))
    aux += oneIfFun
    aux += Lustre.genericCountFun(CountTrueFun)
    for r <- prog.countRules do
      vars += Parameter(r.name, LustreType.Int)
      eqs += Equation(r.name, countExpr(r.body))
    val locals = vars.filterNot(v => v == inVar || v == outVar).toList
    aux += Node(mainFunName, List(inVar), List(outVar), locals, Nil, eqs.toList, Nil)
    Program(aux.toList)

  def boolExpr(e: BoolExpr): Expr = e match
    case BoolExprAnd(l, r)   => BinaryOp(Op.And, boolExpr(l), boolExpr(r))
    case BoolExprOr(l, r)    => BinaryOp(Op.Or, boolExpr(l), boolExpr(r))
    case BoolExprNot(x)      => Not(boolExpr(x))
    case BoolAtomBoolRule(n) => Variable(n)
    case BoolAtomInitial(c)  =>
      BinaryOp(Op.Eq, Variable(inputName), IntLiteral(alphabetMap.getOrElse(c,
        throw java.util.NoSuchElementException(s"'$c'"))))
    case BoolAtomComparison(strict, l, r) =>
      BinaryOp(if strict then Op.Lt else Op.Le, countExpr(l), countExpr(r))
    case BoolAtomEqual(l, r) => BinaryOp(Op.Eq, countExpr(l), countExpr(r))
    case BoolAtomPositionPeriod(p, o) =>
      BinaryOp(Op.Eq, IntLiteral(o), BinaryOp(Op.Mod, Variable(PositionVar), IntLiteral(p)))

  /** pre^k(e), with false before the start of the stream. */
  private def pre(count: Int, e: Expr): Expr =
    if count <= 0 then e else BinaryOp(Op.Arrow, BoolLiteral(false), Pre(pre(count - 1, e)))

  private def counting(e: CountAtomCounting): Expr = e.rangeStart match
    case None => Application(CountTrueFun, List(boolExpr(e.boolExpr)))
    case Some(start) =>
      if start <= 0 then
        throw IllegalArgumentException(
          s"Local counting constraints must start at least 1 step in the past. $start is not valid.")
      // Python's `range_end or range_start`: an end of 0 falls back to the start.
      val end = e.rangeEnd.filter(_ != 0).getOrElse(start)
      if end < start then
        throw IllegalArgumentException(
          s"In local counting constraint, range end must be >= range start. ($start, $end) is not valid.")
      var count: Expr = Application(OneIfFun, List(pre(start, boolExpr(e.boolExpr))))
      for offset <- start + 1 to end do
        count = BinaryOp(Op.Add, count, Application(OneIfFun, List(pre(offset, boolExpr(e.boolExpr)))))
      count

  def countExpr(e: CountExpr): Expr = e match
    case c: CountAtomCounting  => counting(c)
    case CountAtomCountRule(n) => Variable(n)
    case CountExprConditional(b, t, f) => IfThenElse(Variable(b), countExpr(t), countExpr(f))
    case CountExprAdd(l, r)      => BinaryOp(Op.Add, countExpr(l), countExpr(r))
    case CountExprSubtract(l, r) => BinaryOp(Op.Sub, countExpr(l), countExpr(r))
    case CountExprMin(l, r) =>
      IfThenElse(BinaryOp(Op.Le, countExpr(l), countExpr(r)), countExpr(l), countExpr(r))
    case CountExprMax(l, r) =>
      IfThenElse(BinaryOp(Op.Le, countExpr(l), countExpr(r)), countExpr(r), countExpr(l))
    case CountAtomConst(v) => IntLiteral(v)

  private def oneIfFun: Node =
    Node(OneIfFun, List(Parameter("B", LustreType.Bool)), List(Parameter("V", LustreType.Int)), Nil, Nil,
      List(Equation("V", IfThenElse(Variable("B"), IntLiteral(1), IntLiteral(0)))), Nil)

object ToLustre:
  val CountTrueFun = "__COUNT_TRUE__"
  val PositionVar = "__POS__"
  val OneIfFun = "__ONE_IF__"

  def hasPositionPeriods(prog: CRASP): Boolean =
    def has(e: Syntax): Boolean = e match
      case _: BoolAtomPositionPeriod => true
      case other                     => Ast.children(other).exists(has)
    prog.boolRules.exists(r => has(r.body)) || prog.countRules.exists(r => has(r.body))

  /** Letters to codes in sorted order. */
  def alphabetMap(alphabet: Set[String]): Map[String, Int] =
    alphabet.toList.sorted(using PyOrdering).zipWithIndex.toMap

  def translate(prog: CRASP, mainFunName: String, inputName: String, output: String,
      alphabetMap: Option[Map[String, Int]] = None): Program =
    ToLustre(mainFunName, inputName, output, alphabetMap.getOrElse(this.alphabetMap(prog.alphabet))).translate(prog)

/** Python's string order: by code point (Java compares UTF-16 units). */
object PyOrdering extends Ordering[String]:
  def compare(a: String, b: String): Int =
    val ia = a.codePoints().toArray; val ib = b.codePoints().toArray
    var i = 0
    while i < ia.length && i < ib.length do
      if ia(i) != ib(i) then return Integer.compare(ia(i), ib(i))
      i += 1
    Integer.compare(ia.length, ib.length)
