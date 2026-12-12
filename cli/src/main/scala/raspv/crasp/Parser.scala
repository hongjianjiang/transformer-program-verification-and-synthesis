package raspv.crasp

import scala.collection.mutable

final class CraspSyntaxError(message: String) extends Exception(message)

/** Parser for the C-RASP syntax of the translator (rasptranslation/rasp/parsers.py).
  *
  * Free-form: whitespace and newlines are insignificant, comments are `/* */`
  * and `//`. A rule ends where the next `NAME =` begins. The Python grammar
  * was ambiguous and resolved by the Earley parser; this parser fixes the
  * precedences that resolution produced:
  *
  *   - Boolean: `|` < `&` < `!`, both binary operators left associative;
  *     comparisons are atoms.
  *   - Count: conditional `B ? x : y` < `+` < `-`, left associative (so
  *     `a + b - c` is a + (b - c), the same value); a conditional may also
  *     stand as the right operand of `+`/`-`.
  *   - `#P`, `#<(k) P`, `#<(s,e) P` take a single atom, negation or
  *     parenthesized expression; only if a rule does not parse that way is
  *     `#` given the longest Boolean operand (no comparisons inside), e.g.
  *     `C = #a & b` counts a & b.
  *
  * A rule body is Boolean if it parses as one, otherwise a count. The program
  * is then validated as by CRASPValidator: Boolean rules are defined before
  * they are used, count rules used in Boolean rules exist, and count rules are
  * defined before other count rules use them. */
object Parser:

  enum Tok:
    case UName(s: String)
    case LName(s: String)
    case IntLit(s: String)
    case Sym(s: String) // | & ! ( ) <= < = % #<( # ? : + - max( min( ,
    case Alphabet
    case Eof

  import Tok.*

  def tokenize(text: String): Vector[(Tok, Int, Int)] =
    val out = mutable.ArrayBuffer.empty[(Tok, Int, Int)]
    var i = 0
    var line = 1
    var col0 = 0
    def isWs(c: Char) = c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\u000b'
    while i < text.length do
      val c = text.charAt(i)
      if isWs(c) then
        if c == '\n' then { line += 1; col0 = i + 1 }
        i += 1
      else if text.startsWith("/*", i) then
        val end = text.indexOf("*/", i + 2)
        if end < 0 then throw CraspSyntaxError(s"Unterminated comment at line $line")
        line += text.substring(i, end).count(_ == '\n')
        i = end + 2
      else if text.startsWith("//", i) then
        while i < text.length && text.charAt(i) != '\n' do i += 1
      else
        val col = i - col0 + 1
        def add(t: Tok, n: Int): Unit = { out += ((t, line, col)); i += n }
        if text.startsWith("ALPHABET:", i) then add(Alphabet, 9)
        else if text.startsWith("#<(", i) then add(Sym("#<("), 3)
        else if text.startsWith("max(", i) then add(Sym("max("), 4)
        else if text.startsWith("min(", i) then add(Sym("min("), 4)
        else if text.startsWith("<=", i) then add(Sym("<="), 2)
        else if "|&!()<=%#?:+-,".indexOf(c) >= 0 then add(Sym(c.toString), 1)
        else if c.isDigit && c < 128 then
          var j = i
          while j < text.length && text.charAt(j).isDigit && text.charAt(j) < 128 do j += 1
          add(IntLit(text.substring(i, j)), j - i)
        else if c == '_' || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') then
          var j = i + 1
          def word(ch: Char) = ch == '_' || (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9')
          if c >= 'a' && c <= 'z' then
            // LNAME: lowercase letters, digits and underscores only.
            while j < text.length && (text.charAt(j) == '_' || (text.charAt(j) >= 'a' && text.charAt(j) <= 'z') ||
                (text.charAt(j) >= '0' && text.charAt(j) <= '9')) do j += 1
            add(LName(text.substring(i, j)), j - i)
          else
            while j < text.length && word(text.charAt(j)) do j += 1
            val s = text.substring(i, j)
            if c == '_' && !s.exists(ch => ch >= 'A' && ch <= 'Z') then add(LName(s), j - i)
            else add(UName(s), j - i)
        else throw CraspSyntaxError(s"No terminal matches '${c}' at line $line col $col")
    out += ((Eof, line, i - col0 + 1))
    out.toVector

  private final class Fail extends Exception(null, null, false, false)
  private val fail = new Fail

  private final class P(toks: Vector[(Tok, Int, Int)], greedyHash: Boolean, letters: Set[String]):
    var pos = 0
    def peek: Tok = toks(pos)._1
    def peek2: Tok = if pos + 1 < toks.length then toks(pos + 1)._1 else Eof
    def next(): Tok = { val t = toks(pos)._1; pos += 1; t }
    def is(s: String): Boolean = peek == Sym(s)
    def expect(s: String): Unit = if is(s) then pos += 1 else throw fail
    def atRuleEnd: Boolean = peek match
      case Eof      => true
      case UName(_) => peek2 == Sym("=")
      case LName(s) => s.startsWith("_") && peek2 == Sym("=")
      case _        => false

    def attempt[A](f: => A): Option[A] =
      val save = pos
      try Some(f)
      catch case _: Fail => { pos = save; None }

    // -- Boolean -------------------------------------------------------------
    def boolExpr(): BoolExpr =
      var l = boolAnd()
      while is("|") do { next(); l = BoolExprOr(l, boolAnd()) }
      l

    def boolAnd(): BoolExpr =
      var l = boolUnary()
      while is("&") do { next(); l = BoolExprAnd(l, boolUnary()) }
      l

    def boolUnary(): BoolExpr =
      if is("!") then { next(); BoolExprNot(boolUnary()) } else boolPrimary(comparisons = true)

    def boolPrimary(comparisons: Boolean): BoolExpr =
      val cmp = if comparisons then attempt(comparison()) else None
      cmp.getOrElse {
        peek match
          case Sym("(") =>
            next(); val e = boolExpr(); expect(")"); e
          case Sym("%") =>
            next()
            val p = int(); expect("="); val o = int()
            BoolAtomPositionPeriod(p, o)
          case UName(s) => next(); BoolAtomBoolRule(s)
          case LName(s) if s.startsWith("_") && !letters.contains(s) => next(); BoolAtomBoolRule(s)
          case LName(s) => next(); BoolAtomInitial(s)
          case _ => throw fail
      }

    def comparison(): BoolExpr =
      val l = countExpr()
      peek match
        case Sym("<=") => next(); BoolAtomComparison(false, l, countExpr())
        case Sym("<")  => next(); BoolAtomComparison(true, l, countExpr())
        case Sym("=")  => next(); BoolAtomEqual(l, countExpr())
        case _ => throw fail

    def int(): Int = peek match
      case IntLit(s) => next(); s.toInt
      case _         => throw fail

    // -- Count ---------------------------------------------------------------
    def countExpr(): CountExpr = peek match
      case UName(b) if peek2 == Sym("?") => conditional()
      case _ =>
        var l = countSub()
        while is("+") do { next(); l = CountExprAdd(l, countSubOrCond()) }
        l

    def conditional(): CountExpr =
      val b = next() match { case UName(s) => s; case _ => throw fail }
      expect("?")
      val t = countExpr()
      expect(":")
      CountExprConditional(b, t, countExpr())

    def countSubOrCond(): CountExpr = peek match
      case UName(_) if peek2 == Sym("?") => conditional()
      case _                             => countSub()

    def countSub(): CountExpr =
      var l = countTerm()
      while is("-") do
        next()
        val r = peek match
          case UName(_) if peek2 == Sym("?") => conditional()
          case _                             => countTerm()
        l = CountExprSubtract(l, r)
      l

    def hashOperand(): BoolExpr =
      if greedyHash then
        // Longest Boolean operand without comparisons.
        def or(): BoolExpr =
          var l = and()
          while is("|") do { next(); l = BoolExprOr(l, and()) }
          l
        def and(): BoolExpr =
          var l = unary()
          while is("&") do { next(); l = BoolExprAnd(l, unary()) }
          l
        def unary(): BoolExpr =
          if is("!") then { next(); BoolExprNot(unary()) } else boolPrimary(comparisons = false)
        or()
      else if is("!") then { next(); BoolExprNot(hashOperand()) }
      else boolPrimary(comparisons = false)

    def countTerm(): CountExpr = peek match
      case Sym("#") =>
        next(); CountAtomCounting(hashOperand(), None, None)
      case Sym("#<(") =>
        next()
        val s = int()
        if is(",") then
          next(); val e = int(); expect(")")
          CountAtomCounting(hashOperand(), Some(s), Some(e))
        else
          expect(")")
          CountAtomCounting(hashOperand(), Some(s), None)
      case Sym("max(") =>
        next(); val a = countExpr(); expect(","); val b = countExpr(); expect(")"); CountExprMax(a, b)
      case Sym("min(") =>
        next(); val a = countExpr(); expect(","); val b = countExpr(); expect(")"); CountExprMin(a, b)
      case Sym("(") =>
        next(); val e = countExpr(); expect(")"); e
      case IntLit(s) => next(); CountAtomConst(s)
      case UName(s)  => next(); CountAtomCountRule(s)
      case LName(s) if s.startsWith("_") && !letters.contains(s) => next(); CountAtomCountRule(s)
      case _ => throw fail

    def ruleBody(): Either[BoolExpr, CountExpr] =
      def whole[A](f: => A): Option[A] = attempt { val e = f; if atRuleEnd then e else throw fail }
      whole(boolExpr()).map(Left(_)).orElse(whole(countExpr()).map(Right(_))).getOrElse(throw fail)

  def parse(text: String): CRASP =
    val toks = tokenize(text)
    var pos = 0
    def where(p: Int) = s"line ${toks(p)._2} col ${toks(p)._3}"
    if toks(0)._1 != Alphabet then throw CraspSyntaxError(s"Expected 'ALPHABET:' at ${where(0)}")
    pos = 1
    val letters = mutable.LinkedHashSet.empty[String]
    while (toks(pos)._1 match { case LName(s) => !(s.startsWith("_") && toks(pos + 1)._1 == Sym("=")); case _ => false }) do
      letters += (toks(pos)._1 match { case LName(s) => s; case _ => "" })
      pos += 1
    val alphabet = letters.toSet
    val boolRules = mutable.ArrayBuffer.empty[BoolRule]
    val countRules = mutable.ArrayBuffer.empty[CountRule]
    while toks(pos)._1 != Eof do
      val name = toks(pos)._1 match
        case UName(s)                      => s
        case LName(s) if s.startsWith("_") => s
        case other => throw CraspSyntaxError(s"Unexpected token at ${where(pos)}: expected a rule name")
      if toks(pos + 1)._1 != Sym("=") then throw CraspSyntaxError(s"Expected '=' at ${where(pos + 1)}")
      val start = pos + 2
      def tryWith(greedy: Boolean): Option[(Either[BoolExpr, CountExpr], Int)] =
        val p = new P(toks, greedy, alphabet)
        p.pos = start
        try Some((p.ruleBody(), p.pos)) catch case _: Fail => None
      val (body, end) = tryWith(false).orElse(tryWith(true)).getOrElse(
        throw CraspSyntaxError(s"Cannot parse the rule $name at ${where(start)}"))
      body match
        case Left(b)  => boolRules += BoolRule(name, b)
        case Right(c) => countRules += CountRule(name, c)
      pos = end
    val program = CRASP(alphabet, boolRules.toList, countRules.toList)
    validate(program)
    program

  /** CRASPValidator: the walk visits Boolean rules, then count rules, each
    * body before its name. */
  def validate(p: CRASP): Unit =
    val definedBool = mutable.Set.empty[String]
    val requiredCount = mutable.LinkedHashSet.empty[String]
    val definedCount = mutable.Set.empty[String]
    var inCountRules = false
    def useBool(n: String): Unit =
      if !definedBool.contains(n) then throw CraspSyntaxError(s"Rule $n used before defined.")
    def useCount(n: String): Unit =
      if inCountRules then
        if !definedCount.contains(n) then throw CraspSyntaxError(s"Rule $n used before defined.")
      else requiredCount += n
    def walk(e: Syntax): Unit =
      e match
        case BoolAtomBoolRule(n)          => useBool(n)
        case CountAtomCountRule(n)        => useCount(n)
        case CountExprConditional(n, _, _) => useBool(n)
        case _                            =>
      Ast.children(e).foreach(walk)
    p.boolRules.foreach { r => walk(r.body); definedBool += r.name }
    p.countRules.foreach { r => walk(r.body); inCountRules = true; definedCount += r.name }
    val undefined = requiredCount.filterNot(definedCount.contains)
    if undefined.nonEmpty then
      throw CraspSyntaxError(s"Undefined count rules ${undefined.map(n => s"'$n'").mkString("{", ", ", "}")} used.")

  def parseFile(path: java.nio.file.Path): CRASP = parse(java.nio.file.Files.readString(path))
