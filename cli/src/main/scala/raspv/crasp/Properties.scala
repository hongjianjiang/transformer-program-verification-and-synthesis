package raspv.crasp

import raspv.lustre.*
import raspv.lustre.{BinaryOperator as Op}

/** A C-RASP property encoded in Lustre, with what is needed to read Kind2's
  * answer: the letter of every code, the node holding the check, its input
  * stream and the codes of the end-of-stream and eternity markers. */
final case class LustreProperty(
    lustre: Program,
    alphabetMap: Map[Int, String],
    checkNode: String,
    inputVar: String,
    eos: Int,
    eternity: Int,
)

enum Comparison:
  case Equal, Subset, Disjoint

object Comparison:
  def of(relation: String): Comparison = relation match
    case "equivalent" => Equal
    case "subset"     => Subset
    case "disjoint"   => Disjoint
    case other        => throw IllegalArgumentException(s"unknown relation $other")

/** The property translations (rasptranslation/translation/properties_translators.py)
  * and the front end of rasptranslation/api.py. */
object Properties:
  val CheckNode = "__CHECK__"
  val CompareNode = "__COMPARE__"
  val MainFun = "MAIN"
  val InVar = "__I__"
  val WordVar = "__W__"
  val OutVar1 = "__O1__"
  val OutVar2 = "__O2__"
  val CheckVar = "__P__"
  val InDistanceVar = "__D__"
  val DistanceFun = "__DISTANCE_CHECK"
  val DistanceCountVar = "__DC__"
  val CountFunName = "__PROP_COUNT_TRUE__"
  val EndOfStream = "__eos__"
  val Eternity = "__eternity__"
  val SameEosVar = "__SAME_EOS"
  val GoodCharVar = "__GOOD_CHAR"
  val GoodCharsVar = "__GOOD_CHARS"
  val GoodEos = "__GOOD_EOS"

  private def reverse(m: Map[String, Int]): Map[Int, String] = m.map((k, v) => v -> k)
  private def fullMap(alphabet: Set[String]) = ToLustre.alphabetMap(alphabet ++ Set(EndOfStream, Eternity))

  private def property(lustre: Program, m: Map[String, Int], check: String) =
    LustreProperty(lustre, reverse(m), check, InVar, m(EndOfStream), m(Eternity))

  /** The program alone (no check node); codes as in the property translations. */
  def raw(crasp: CRASP, output: String): LustreProperty =
    val m = fullMap(crasp.alphabet)
    property(ToLustre.translate(crasp, MainFun, InVar, output, Some(m)), m, MainFun)

  /** The output holds after every nonempty prefix. */
  def check(crasp: CRASP, output: String): LustreProperty =
    val m = fullMap(crasp.alphabet)
    val lustre = ToLustre.translate(crasp, MainFun, InVar, output, Some(m))
    val checkNode = Node(
      name = CheckNode,
      inputs = List(Parameter(InVar, LustreType.Int)),
      outputs = Nil,
      contracts = inVarContracts(InVar, m),
      variables = List(Parameter(OutVar1, LustreType.Bool), Parameter(CheckVar, LustreType.Bool)),
      equations = List(
        Equation(OutVar1, Application(MainFun, List(Variable(InVar)))),
        Equation(CheckVar, checkEveryPrefix(InVar, m, Variable(OutVar1))),
      ),
      checks = List(Check(CheckVar)),
    )
    property(Program(lustre.nodes :+ checkNode), m, checkNode.name)

  /** Kind2 finds a counterexample exactly when the word is accepted. */
  def wordAcceptance(crasp: CRASP, output: String, word: Seq[String]): LustreProperty =
    val m = fullMap(crasp.alphabet)
    val lustre = ToLustre.translate(crasp, MainFun, InVar, output, Some(m))
    val eos = m(EndOfStream); val et = m(Eternity)
    val stream = Lustre.listToExpression(word.map(m), eos, et)
    val acceptAtEos = BinaryOp(Op.And, BinaryOp(Op.Eq, Variable(InVar), IntLiteral(eos)), Pre(Variable(OutVar1)))
    val checkNode = Node(
      name = CheckNode,
      variables = List(Parameter(InVar, LustreType.Int), Parameter(OutVar1, LustreType.Bool),
        Parameter(CheckVar, LustreType.Bool)),
      equations = List(
        Equation(InVar, stream),
        Equation(OutVar1, Application(MainFun, List(Variable(InVar)))),
        Equation(CheckVar, BinaryOp(Op.Arrow, BoolLiteral(true), Not(acceptAtEos))),
      ),
      checks = List(Check(CheckVar)),
    )
    property(Program(lustre.nodes :+ checkNode), m, CheckNode)

  /** A counterexample is a word within Hamming distance `distance` of `word`
    * that the program classifies differently. */
  def robust(crasp: CRASP, output: String, distance: Int, word: Seq[String]): LustreProperty =
    val m = fullMap(crasp.alphabet)
    val lustre = ToLustre.translate(crasp, MainFun, InVar, output, Some(m))
    val in = Variable(InVar); val w = Variable(WordVar)
    val eos = IntLiteral(m(EndOfStream)); val eternity = IntLiteral(m(Eternity))
    val equalEos = BinaryOp(Op.And,
      BinaryOp(Op.Eq, BinaryOp(Op.Eq, in, eos), BinaryOp(Op.Eq, w, eos)),
      BinaryOp(Op.Eq, BinaryOp(Op.Eq, in, eternity), BinaryOp(Op.Eq, w, eternity)))
    val preEqualOutputs = BinaryOp(Op.Eq, Pre(Variable(OutVar1)), Pre(Variable(OutVar2)))
    val invalidQuery = BinaryOp(Op.Or, Not(Variable(InDistanceVar)), Not(Variable(SameEosVar)))
    val dontCheck = BinaryOp(Op.Or, invalidQuery, BinaryOp(Op.Neq, in, eos))
    val stream = Lustre.listToExpression(word.map(m), m(EndOfStream), m(Eternity))
    val checkNode = Node(
      name = CheckNode,
      inputs = List(Parameter(InVar, LustreType.Int)),
      contracts = inVarContracts(InVar, m),
      variables = List(Parameter(WordVar, LustreType.Int), Parameter(InDistanceVar, LustreType.Bool),
        Parameter(SameEosVar, LustreType.Bool), Parameter(OutVar1, LustreType.Bool),
        Parameter(OutVar2, LustreType.Bool), Parameter(CheckVar, LustreType.Bool)),
      equations = List(
        Equation(WordVar, stream),
        Equation(InDistanceVar, Application(DistanceFun, List(Variable(InVar), Variable(WordVar)))),
        Equation(SameEosVar, BinaryOp(Op.Arrow, equalEos, BinaryOp(Op.And, Pre(Variable(SameEosVar)), equalEos))),
        Equation(OutVar1, Application(MainFun, List(Variable(WordVar)))),
        Equation(OutVar2, Application(MainFun, List(Variable(InVar)))),
        Equation(CheckVar, BinaryOp(Op.Arrow, BoolLiteral(true), BinaryOp(Op.Or, dontCheck, preEqualOutputs))),
      ),
      checks = List(Check(CheckVar)),
    )
    property(Program(lustre.nodes ++ List(checkNode) ++ hammingNodes(DistanceFun, distance)), m, CheckNode)

  /** Two programs over the same alphabet; a counterexample is a nonempty word
    * on which the comparison fails. */
  def compare(c1: CRASP, output1: String, c2: CRASP, output2: String, comparison: Comparison): LustreProperty =
    if c1.alphabet != c2.alphabet then
      // The message as the Python code builds it (including its slip on `extra1`).
      var extra1 = (c1.alphabet -- c2.alphabet).toList.sorted.mkString(",")
      if extra1.isEmpty then extra1 = "no"
      val extra2 = c2.alphabet -- c1.alphabet
      if extra2.isEmpty then extra1 = "no"
      val e2 = if extra2.isEmpty then "set()" else extra2.toList.sorted.map(x => s"'$x'").mkString("{", ", ", "}")
      throw IllegalArgumentException(s"Mismatched alphabets: first program has $extra1 extra and second has $e2 extra.")
    val m = fullMap(c1.alphabet)
    val l1 = Lustre.renameNodes(ToLustre.translate(c1, MainFun, InVar, output1, Some(m)), "left_" + _)
    val l2 = Lustre.renameNodes(ToLustre.translate(c2, MainFun, InVar, output2, Some(m)), "right_" + _)
    val comp = compareNode(comparison, Variable(InVar), "left_" + MainFun, "right_" + MainFun, m)
    property(Program(l1.nodes ++ l2.nodes :+ comp), m, comp.name)

  def compareNode(comparison: Comparison, in: Variable, main1: String, main2: String, m: Map[String, Int]): Node =
    val compareExpr = comparison match
      case Comparison.Equal    => BinaryOp(Op.Eq, Variable(OutVar1), Variable(OutVar2))
      case Comparison.Subset   => BinaryOp(Op.Or, Not(Variable(OutVar1)), Variable(OutVar2))
      case Comparison.Disjoint => BinaryOp(Op.Or, Not(Variable(OutVar1)), Not(Variable(OutVar2)))
    Node(
      name = CompareNode,
      inputs = List(Parameter(InVar, LustreType.Int)),
      variables = List(Parameter(OutVar1, LustreType.Bool), Parameter(OutVar2, LustreType.Bool),
        Parameter(CheckVar, LustreType.Bool)),
      contracts = inVarContracts(InVar, m),
      equations = List(
        Equation(OutVar1, Application(main1, List(in))),
        Equation(OutVar2, Application(main2, List(in))),
        Equation(CheckVar, checkEveryPrefix(InVar, m, compareExpr)),
      ),
      checks = List(Check(CheckVar)),
    )

  /** Inputs use the alphabet's codes and end with eos followed by eternity. */
  def inVarContracts(inVarName: String, m: Map[String, Int]): List[Contract] =
    val in = Variable(inVarName)
    var alphabetCheck: Expr = BoolLiteral(false)
    for v <- m.values.toList.sorted do alphabetCheck = BinaryOp(Op.Or, alphabetCheck, BinaryOp(Op.Eq, in, IntLiteral(v)))
    val isEos = BinaryOp(Op.Eq, in, IntLiteral(m(EndOfStream)))
    val isEternity = BinaryOp(Op.Eq, in, IntLiteral(m(Eternity)))
    val eosCheck = BinaryOp(Op.Arrow, Not(isEternity),
      BinaryOp(Op.Or, Not(Pre(BinaryOp(Op.Or, isEos, isEternity))), isEternity))
    List(
      ContractVar(GoodCharVar, LustreType.Bool, alphabetCheck),
      ContractVar(GoodCharsVar, LustreType.Bool, BinaryOp(Op.Arrow, Variable(GoodCharVar),
        BinaryOp(Op.And, Variable(GoodCharVar), Pre(Variable(GoodCharsVar))))),
      ContractVar(GoodEos, LustreType.Bool, eosCheck),
      Require(BinaryOp(Op.And, Variable(GoodCharsVar), Variable(GoodEos))),
    )

  def hammingNodes(nodeName: String, distance: Int): List[Node] =
    val check = Node(
      name = nodeName,
      inputs = List(Parameter(WordVar, LustreType.Int), Parameter(InVar, LustreType.Int)),
      outputs = List(Parameter(OutVar1, LustreType.Bool)),
      variables = List(Parameter(DistanceCountVar, LustreType.Int)),
      equations = List(
        Equation(DistanceCountVar, Application(CountFunName,
          List(BinaryOp(Op.Neq, Variable(WordVar), Variable(InVar))))),
        Equation(OutVar1, BinaryOp(Op.Le, Variable(DistanceCountVar), IntLiteral(distance))),
      ),
    )
    List(Lustre.genericCountFun(CountFunName), check)

  /** expr at every letter, i.e. on every nonempty prefix of the word. */
  def checkEveryPrefix(inVar: String, m: Map[String, Int], expr: Expr): Expr =
    val in = Variable(inVar)
    BinaryOp(Op.Or,
      BinaryOp(Op.Or, BinaryOp(Op.Eq, in, IntLiteral(m(EndOfStream))), BinaryOp(Op.Eq, in, IntLiteral(m(Eternity)))),
      expr)

  // -- api.py --------------------------------------------------------------

  def crasp(source: String | java.nio.file.Path | CRASP): CRASP = source match
    case c: CRASP              => c
    case p: java.nio.file.Path => Parser.parseFile(p)
    case s: String             => Parser.parse(s)

  def craspToLustre(source: String | java.nio.file.Path | CRASP, output: String): String =
    Printer.program(check(crasp(source), output).lustre)

  def compareToLustre(s1: String | java.nio.file.Path | CRASP, o1: String, s2: String | java.nio.file.Path | CRASP,
      o2: String, comparison: Comparison): String =
    Printer.program(compare(crasp(s1), o1, crasp(s2), o2, comparison).lustre)

  /** A word as a list of letters: space separated, or one character each. */
  def parseWord(word: String): List[String] =
    val w = word.strip
    if w.isEmpty then Nil
    else if w.contains(" ") then w.split(" ").filter(_.nonEmpty).toList
    else w.map(_.toString).toList
