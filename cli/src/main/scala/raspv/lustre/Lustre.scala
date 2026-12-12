package raspv.lustre

/** Lustre syntax, printer and helpers (rasptranslation/lustre). */
enum LustreType(val text: String):
  case Bool extends LustreType("bool")
  case Int extends LustreType("int")

enum BinaryOperator(val text: String):
  case Arrow extends BinaryOperator("->")
  case And extends BinaryOperator("and")
  case Or extends BinaryOperator("or")
  case Xor extends BinaryOperator("xor")
  case Add extends BinaryOperator("+")
  case Sub extends BinaryOperator("-")
  case Mul extends BinaryOperator("*")
  case Div extends BinaryOperator("/")
  case Mod extends BinaryOperator("mod")
  case Eq extends BinaryOperator("=")
  case Neq extends BinaryOperator("<>")
  case Lt extends BinaryOperator("<")
  case Le extends BinaryOperator("<=")
  case Gt extends BinaryOperator(">")
  case Ge extends BinaryOperator(">=")

sealed trait Expr
final case class Variable(name: String) extends Expr
/** An integer literal, printed as given (C-RASP constants keep their text). */
final case class IntLiteral(value: String) extends Expr
object IntLiteral:
  def apply(value: Int): IntLiteral = new IntLiteral(value.toString)
final case class BoolLiteral(value: Boolean) extends Expr
final case class Pre(expr: Expr) extends Expr
final case class Application(name: String, arguments: List[Expr]) extends Expr
final case class BinaryOp(op: BinaryOperator, left: Expr, right: Expr) extends Expr
final case class Not(expr: Expr) extends Expr
final case class IfThenElse(condition: Expr, thenExpr: Expr, elseExpr: Expr) extends Expr

final case class Equation(lhs: String, rhs: Expr)
final case class Check(name: String)
sealed trait Contract
final case class Require(expr: Expr) extends Contract
final case class ContractVar(name: String, tpe: LustreType, expr: Expr) extends Contract
final case class Parameter(name: String, tpe: LustreType)

final case class Node(
    name: String,
    inputs: List[Parameter] = Nil,
    outputs: List[Parameter] = Nil,
    variables: List[Parameter] = Nil,
    contracts: List[Contract] = Nil,
    equations: List[Equation] = Nil,
    checks: List[Check] = Nil,
)

final case class Program(nodes: List[Node])

object Printer:
  private val indent = "  "

  def program(p: Program): String = p.nodes.map(node).mkString("\n\n")

  def node(n: Node): String =
    val sb = StringBuilder()
    sb ++= s"node ${n.name} (${params(n.inputs)}) returns (${params(n.outputs)});\n"
    if n.contracts.nonEmpty then
      // As the Python printer: no line break after the closing "*)".
      sb ++= "(*@contract\n"
      sb ++= indent + n.contracts.map(contract).mkString(";\n" + indent) + ";\n"
      sb ++= "*)"
    if n.variables.nonEmpty then
      sb ++= "var\n"
      sb ++= indent + n.variables.map(parameter).mkString(";\n" + indent) + ";\n"
    val eqs = n.equations.map(e => indent + s"${e.lhs} = ${expr(e.rhs)};").mkString("\n")
    var checks = n.checks.map(c => indent + s"check ${c.name};").mkString("\n")
    if checks.nonEmpty then checks += "\n"
    sb ++= s"let\n$eqs\n${checks}tel"
    sb.toString

  def params(ps: List[Parameter]): String = ps.map(parameter).mkString("; ")
  def parameter(p: Parameter): String = s"${p.name}: ${p.tpe.text}"

  def contract(c: Contract): String = c match
    case Require(e)           => s"assume ${expr(e)}"
    case ContractVar(n, t, e) => s"var $n: ${t.text} = ${expr(e)}"

  def expr(e: Expr): String = e match
    case Variable(n)         => n
    case IntLiteral(v)       => v
    case BoolLiteral(v)      => if v then "true" else "false"
    case Pre(x)              => s"pre(${expr(x)})"
    case Not(x)              => s"not ${expr(x)}"
    case BinaryOp(op, l, r)  => s"(${expr(l)} ${op.text} ${expr(r)})"
    case IfThenElse(c, t, f) => s"if ${expr(c)} then ${expr(t)} else ${expr(f)}"
    case Application(n, as)  => s"$n(${as.map(expr).mkString(",")})"

object Lustre:
  /** Running count of the instants at which the Boolean input holds. */
  def genericCountFun(funName: String): Node =
    val in = "B"; val oneIf = "ONE_IF"; val sum = "S"
    Node(
      name = funName,
      inputs = List(Parameter(in, LustreType.Bool)),
      outputs = List(Parameter(sum, LustreType.Int)),
      variables = List(Parameter(oneIf, LustreType.Int)),
      equations = List(
        Equation(oneIf, IfThenElse(Variable(in), IntLiteral(1), IntLiteral(0))),
        Equation(sum, BinaryOp(BinaryOperator.Arrow, Variable(oneIf),
          BinaryOp(BinaryOperator.Add, Variable(oneIf), Pre(Variable("S"))))),
      ),
    )

  /** Rename every node, at its definition and at every application. */
  def renameNodes(p: Program, rename: String => String): Program =
    def ex(e: Expr): Expr = e match
      case Pre(x)              => Pre(ex(x))
      case Not(x)              => Not(ex(x))
      case BinaryOp(op, l, r)  => BinaryOp(op, ex(l), ex(r))
      case IfThenElse(c, t, f) => IfThenElse(ex(c), ex(t), ex(f))
      case Application(n, as)  => Application(rename(n), as.map(ex))
      case other               => other
    def ct(c: Contract): Contract = c match
      case Require(e)           => Require(ex(e))
      case ContractVar(n, t, e) => ContractVar(n, t, ex(e))
    Program(p.nodes.map(n => n.copy(
      name = rename(n.name),
      contracts = n.contracts.map(ct),
      equations = n.equations.map(e => Equation(e.lhs, ex(e.rhs))),
    )))

  /** The stream w(0), ..., w(n-1), eos, eternity, eternity, ...; letters equal
    * to eos or eternity are skipped. */
  def listToExpression(word: Seq[Int], eos: Int, eternity: Int): Expr =
    var stream: Expr = BinaryOp(BinaryOperator.Arrow, IntLiteral(eos), IntLiteral(eternity))
    for i <- word.reverse if i != eos && i != eternity do
      stream = BinaryOp(BinaryOperator.Arrow, IntLiteral(i), Pre(stream))
    stream
