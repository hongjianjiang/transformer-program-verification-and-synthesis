package raspv.crasp

import scala.collection.mutable
import raspv.util.{Proc, PyRandom, TimeoutExpired}

/** The programs cannot be encoded (unknown rule, same-position cycle, ...). */
final class ChcError(message: String) extends IllegalArgumentException(message)

/** C-RASP verification as constrained Horn clauses (rasptranslation/chc.py).
  *
  * The two programs read the same word in lockstep. A predicate Inv over the
  * joint state holds after every prefix, and the query asks for one more step
  * at which the outputs violate the relation. The clauses are satisfiable (an
  * inductive invariant exists) exactly when the relation holds on every
  * nonempty word.
  *
  * The state after reading w is len = |w|, the number of occurrences of every
  * symbol but the first, one counter for every other prefix count #P (shared
  * between the programs when P depends on the symbol and the position only),
  * and for every body P of a windowed count its values at the last K
  * positions. Counts that the state already determines are not stored again.
  * Each rule value at the new position is an auxiliary variable of the step
  * clause; div and mod by constants become linear constraints. Same-position
  * dependency cycles are rejected. */
object Chc:
  type Table = Set[(Int, Int)] // (symbol index, position mod L) where a body holds

  final class Prog(val tag: String, val program: CRASP, output0: String):
    val bools = mutable.LinkedHashMap.empty[String, BoolExpr]
    val counts = mutable.LinkedHashMap.empty[String, CountExpr]
    program.boolRules.foreach(r => bools(r.name.toLowerCase) = r.body)
    program.countRules.foreach(r => counts(r.name.toLowerCase) = r.body)
    val output: String = output0.toLowerCase
    if !bools.contains(output) then throw ChcError(s"program $tag has no Boolean rule $output0")

  enum HKey:
    case Pure(table: Table)
    case Of(tag: String, body: String)

  def validPeriod(e: BoolAtomPositionPeriod): Boolean = e.period > 0 && 0 <= e.offset && e.offset < e.period

  def sym(name: String): String = name.replaceAll("[^A-Za-z0-9_]", "_")

  private val primedName = "(?<![|A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)'".r

  /** Quote primed names for SMT-LIB: x' becomes |x'|. */
  def bar(t: String): String = primedName.replaceAllIn(t, m => java.util.regex.Matcher.quoteReplacement(s"|${m.group(1)}'|"))

  private def lcm(a: Int, b: Int): Int = (BigInt(a) * b / BigInt(a).gcd(b)).toInt

  final class Encoder(a: CRASP, b: Option[CRASP] = None, outputA: String = "Out", outputB: String = "Out"):
    val progs: List[Prog] = Prog("a", a, outputA) :: b.map(Prog("b", _, outputB)).toList
    val alphabet: Vector[String] =
      (a.alphabet ++ b.map(_.alphabet).getOrElse(Set.empty)).toVector.sorted(using PyOrdering)
    if alphabet.isEmpty then throw ChcError("empty alphabet")
    val index: Map[String, Int] = alphabet.zipWithIndex.toMap
    private val periods = mutable.LinkedHashSet.empty[Int]
    for p <- progs do
      checkCycles(p)
      for e <- p.bools.values.toList ++ p.counts.values.toList do periods ++= periodsOf(e)
    val modulus: Int = if periods.isEmpty then 1 else periods.reduce(lcm)
    private val tables = mutable.HashMap.empty[(String, String), Option[Table]]
    var usesLetters = false
    var usesLen: Boolean = periods.nonEmpty
    val mixed = mutable.LinkedHashMap.empty[Table, String]
    val counters = mutable.LinkedHashMap.empty[(String, String), String]
    val counterBody = mutable.LinkedHashMap.empty[String, (Prog, BoolExpr)]
    val history = mutable.LinkedHashMap.empty[HKey, (String, Int, Prog, BoolExpr)]
    val moduli = mutable.Set.empty[Int]
    for p <- progs; e <- p.bools.values.toList ++ p.counts.values.toList do collect(p, e)
    val derived: Set[HKey] = history.collect { case (k, (_, _, p, body)) if derivable(p, body, Set.empty) => k }.toSet
    val oldModuli = mutable.Set.empty[Int]
    val oldRules = mutable.LinkedHashMap.empty[String, (Prog, String, String)]

    // -- analysis ---------------------------------------------------------

    private def periodsOf(e: Syntax): List[Int] =
      (e match
        case pp: BoolAtomPositionPeriod if validPeriod(pp) => List(pp.period)
        case _ => Nil
      ) ++ Ast.children(e).flatMap(periodsOf)

    private def name(p: Prog, kind: String, n: String): String =
      val table = if kind == "b" then p.bools else p.counts
      if !table.contains(n.toLowerCase) then
        throw ChcError(s"unknown ${if kind == "b" then "Boolean" else "count"} rule $n in program ${p.tag}")
      n.toLowerCase

    /** Rules e reads at the same position. */
    def deps(p: Prog, e: Syntax): List[(String, String)] =
      val own = e match
        case BoolAtomBoolRule(n)           => List(("b", name(p, "b", n)))
        case CountAtomCountRule(n)         => List(("c", name(p, "c", n)))
        case CountExprConditional(n, _, _) => List(("b", name(p, "b", n)))
        case _                             => Nil
      val stop = e match
        case c: CountAtomCounting => Ast.offsets(c).exists(ks => !ks.contains(0))
        case _                    => false
      if stop then own else own ++ Ast.children(e).flatMap(deps(p, _))

    private def checkCycles(p: Prog): Unit =
      val graph = mutable.LinkedHashMap.empty[(String, String), List[(String, String)]]
      for (n, e) <- p.bools do graph(("b", n)) = deps(p, e)
      for (n, e) <- p.counts do graph(("c", n)) = deps(p, e)
      val state = mutable.HashMap.empty[(String, String), Int]
      def visit(node: (String, String)): Unit =
        state(node) = 1
        for target <- graph(node) do
          if state.get(target).contains(1) then
            throw ChcError(s"same-position dependency cycle through ${target._2} in program ${p.tag}")
          if !state.contains(target) then visit(target)
        state(node) = 2
      for node <- graph.keys do if !state.contains(node) then visit(node)

    /** Where e holds as a function of (symbol, position mod L), if it depends
      * on nothing else (Boolean rules are inlined); None otherwise. */
    def table(p: Prog, e: BoolExpr): Option[Table] =
      val key = (p.tag, e.repr)
      tables.get(key) match
        case Some(t) => t
        case None =>
          tables(key) = None
          if local(p, e, Set.empty) then
            val t = (for s <- alphabet.indices; r <- 0 until modulus if holds(p, e, s, r) yield (s, r)).toSet
            tables(key) = Some(t)
          tables(key)

    private def local(p: Prog, e: BoolExpr, seen: Set[String]): Boolean = e match
      case BoolExprAnd(l, r) => local(p, l, seen) && local(p, r, seen)
      case BoolExprOr(l, r)  => local(p, l, seen) && local(p, r, seen)
      case BoolExprNot(x)    => local(p, x, seen)
      case BoolAtomBoolRule(r) =>
        val n = name(p, "b", r)
        !seen.contains(n) && local(p, p.bools(n), seen + n)
      case _: BoolAtomInitial | _: BoolAtomPositionPeriod => true
      case _ => false

    private def holds(p: Prog, e: BoolExpr, s: Int, r: Int): Boolean = e match
      case BoolExprAnd(l, x) => holds(p, l, s, r) && holds(p, x, s, r)
      case BoolExprOr(l, x)  => holds(p, l, s, r) || holds(p, x, s, r)
      case BoolExprNot(x)    => !holds(p, x, s, r)
      case BoolAtomBoolRule(n) => holds(p, p.bools(n.toLowerCase), s, r)
      case BoolAtomInitial(c)  => index.get(c).contains(s)
      case pp: BoolAtomPositionPeriod => validPeriod(pp) && r % pp.period == pp.offset
      case other => throw AssertionError(other)

    def kind(t: Table): String =
      val symbols = alphabet.indices; val phases = 0 until modulus
      if symbols.forall(s => phases.forall(r => t.contains((s, r)) == t.contains((s, 0)))) then "letters"
      else if symbols.forall(s => phases.forall(r => t.contains((s, r)) == t.contains((0, r)))) then "periodic"
      else "mixed"

    /** e at a position follows from the prefix counts up to it and the
      * position: it reads no symbol and no windowed count. */
    private def derivable(p: Prog, e: Syntax, seen: Set[(String, String)]): Boolean = e match
      case _: BoolAtomInitial   => false
      case c: CountAtomCounting => Ast.offsets(c).isEmpty
      case _ =>
        val ok = e match
          case _: BoolAtomBoolRule | _: CountAtomCountRule | _: CountExprConditional =>
            val (k, n) = deps(p, e).head
            if seen.contains((k, n)) then true
            else
              val body: Syntax = if k == "b" then p.bools(n) else p.counts(n)
              derivable(p, body, seen + ((k, n)))
          case _ => true
        ok && Ast.children(e).forall(derivable(p, _, seen))

    private def historyKey(p: Prog, body: BoolExpr): HKey = table(p, body) match
      case Some(t) => HKey.Pure(t)
      case None    => HKey.Of(p.tag, body.repr)

    private def collect(p: Prog, e: Syntax): Unit =
      Ast.children(e).foreach(collect(p, _))
      e match
        case c: CountAtomCounting =>
          val t = table(p, c.boolExpr)
          Ast.offsets(c) match
            case None =>
              usesLen = true
              t match
                case None =>
                  val key = (p.tag, c.boolExpr.repr)
                  if !counters.contains(key) then
                    val n = s"${p.tag}_n${counters.size}"
                    counters(key) = n
                    counterBody(n) = (p, c.boolExpr)
                case Some(tb) if kind(tb) == "letters" => usesLetters = true
                case Some(tb) if kind(tb) == "mixed" && !mixed.contains(tb) => mixed(tb) = s"s_n${mixed.size}"
                case _ =>
            case Some(ks) =>
              val key = historyKey(p, c.boolExpr)
              val depth = (ks :+ 0).max
              val (stem, old, _, _) = history.getOrElse(key, (s"h${history.size}", 0, p, c.boolExpr))
              history(key) = (stem, math.max(old, depth), p, c.boolExpr)
        case _ =>

    // -- state ------------------------------------------------------------

    /** (name, sort) of every state variable, in predicate argument order. */
    def state(): List[(String, String)] =
      val vs = mutable.ArrayBuffer.empty[(String, String)]
      if usesLen || usesLetters then vs += (("len", "Int"))
      if usesLetters then vs ++= (1 until alphabet.length).map(i => (s"l$i", "Int"))
      vs ++= mixed.values.map((_, "Int"))
      vs ++= counters.values.map((_, "Int"))
      for (key, (stem, depth, _, _)) <- history do
        val first = if derived.contains(key) then 2 else 1
        vs ++= (first to depth).map(k => (s"${stem}_$k", "Bool"))
      if vs.isEmpty then List(("z", "Int")) else vs.toList

    // -- terms at the new position ------------------------------------------

    private def phase(rs: Seq[Int]): String =
      moduli += modulus
      val ph = rs.map(r => s"(= len_r$modulus $r)")
      if ph.length == 1 then ph.head else s"(or ${ph.mkString(" ")})"

    /** The body with this table at the new position (symbol sym, position len). */
    def tableTerm(t: Table): String =
      val cases = mutable.ArrayBuffer.empty[String]
      for s <- alphabet.indices do
        val rs = (0 until modulus).filter(r => t.contains((s, r)))
        if rs.length == modulus then cases += s"(= sym $s)"
        else if rs.nonEmpty then cases += s"(and (= sym $s) ${phase(rs)})"
      if cases.isEmpty then "false" else if cases.length == 1 then cases.head else s"(or ${cases.mkString(" ")})"

    private def letterCount(i: Int, old: Boolean = false): String =
      val (q, n) = if old then ("", "len") else ("'", "(+ len 1)")
      if i > 0 then s"l$i$q"
      else
        val rest = (1 until alphabet.length).map(j => s"l$j$q").mkString(" ")
        if rest.nonEmpty then s"(- $n $rest)" else n

    /** #body over positions 0..len (old: 0..len-1). */
    private def prefixTerm(p: Prog, body: BoolExpr, old: Boolean = false): String =
      val q = if old then "" else "'"
      table(p, body) match
        case None => counters((p.tag, body.repr)) + q
        case Some(t) =>
          kind(t) match
            case "letters" =>
              val terms = alphabet.indices.filter(s => t.contains((s, 0))).map(letterCount(_, old))
              if terms.isEmpty then "0" else if terms.length == 1 then terms.head else s"(+ ${terms.mkString(" ")})"
            case "periodic" =>
              val L = modulus
              val R = (0 until L).filter(r => t.contains((0, r)))
              if R.isEmpty then "0"
              else if L == 1 then (if old then "len" else "(+ len 1)")
              else
                moduli += L
                val n = if old then "len" else "len1"
                val parts = s"(* ${R.length} ${n}_d$L)" +: R.map(r => s"(ite (< $r ${n}_r$L) 1 0)")
                s"(+ ${parts.mkString(" ")})"
            case _ => mixed(t) + q

    private def rule(p: Prog, kind: String, n0: String, old: Boolean): String =
      val n = name(p, kind, n0)
      if !old then s"${p.tag}_${kind}_${sym(n)}"
      else
        val v = s"${p.tag}_o${kind}_${sym(n)}"
        if !oldRules.contains(v) then oldRules(v) = (p, kind, n)
        v

    /** A derivable body at the previous position (false before the word). */
    private def back(p: Prog, body: BoolExpr): String = s"(and (<= 1 len) ${bterm(p, body, true)})"

    /** e at the new position len (old: at len - 1, derivable bodies only). */
    def bterm(p: Prog, e: BoolExpr, old: Boolean = false): String = e match
      case BoolExprAnd(l, r) => s"(and ${bterm(p, l, old)} ${bterm(p, r, old)})"
      case BoolExprOr(l, r)  => s"(or ${bterm(p, l, old)} ${bterm(p, r, old)})"
      case BoolExprNot(x)    => s"(not ${bterm(p, x, old)})"
      case BoolAtomInitial(c) =>
        assert(!old)
        index.get(c).fold("false")(i => s"(= sym $i)")
      case pp @ BoolAtomPositionPeriod(period, offset) =>
        if !validPeriod(pp) then "false"
        else if period == 1 then "true"
        else if old then { oldModuli += period; s"(= lenm1_r$period $offset)" }
        else { moduli += period; s"(= len_r$period $offset)" }
      case BoolAtomBoolRule(n) => rule(p, "b", n, old)
      case BoolAtomComparison(strict, l, r) =>
        val ls = cterm(p, l, old); val rs = cterm(p, r, old)
        s"(${if strict then "<" else "<="} $ls $rs)"
      case BoolAtomEqual(l, r) =>
        val ls = cterm(p, l, old); val rs = cterm(p, r, old)
        s"(= $ls $rs)"

    def cterm(p: Prog, e: CountExpr, old: Boolean = false): String = e match
      case c: CountAtomConst =>
        val v = c.intValue
        if v >= 0 then v.toString else s"(- ${-v})"
      case CountAtomCountRule(n) => rule(p, "c", n, old)
      case c: CountAtomCounting =>
        Ast.offsets(c) match
          case None => prefixTerm(p, c.boolExpr, old)
          case Some(ks) =>
            assert(!old)
            val key = historyKey(p, c.boolExpr)
            val stem = history(key)._1
            def at(k: Int): String =
              if k == 0 then bterm(p, c.boolExpr)
              else if k == 1 && derived.contains(key) then back(p, c.boolExpr)
              else s"${stem}_$k"
            val terms = ks.map(k => s"(ite ${at(k)} 1 0)")
            if terms.isEmpty then "0" else if terms.length == 1 then terms.head else s"(+ ${terms.mkString(" ")})"
      case CountExprConditional(g, t, f) =>
        val guard = rule(p, "b", g, old)
        val ts = cterm(p, t, old); val fs = cterm(p, f, old)
        s"(ite $guard $ts $fs)"
      case CountExprAdd(l, r) =>
        val ls = cterm(p, l, old); val rs = cterm(p, r, old)
        s"(+ $ls $rs)"
      case CountExprSubtract(l, r) =>
        val ls = cterm(p, l, old); val rs = cterm(p, r, old)
        s"(- $ls $rs)"
      case CountExprMin(l, r) =>
        val ls = cterm(p, l, old); val rs = cterm(p, r, old)
        s"(ite (<= $ls $rs) $ls $rs)"
      case CountExprMax(l, r) =>
        val ls = cterm(p, l, old); val rs = cterm(p, r, old)
        s"(ite (>= $ls $rs) $ls $rs)"

    // -- clauses ------------------------------------------------------------

    /** Auxiliary variables and constraints of one step (primed: after it). */
    def step(): (List[(String, String)], List[String]) =
      val st = state()
      val aux = mutable.ArrayBuffer[(String, String)](("sym", "Int"))
      val defs = mutable.ArrayBuffer("(<= 0 sym)", s"(< sym ${alphabet.length})")
      for p <- progs do
        for (n, e) <- p.bools do
          aux += ((s"${p.tag}_b_${sym(n)}", "Bool"))
          defs += s"(= ${p.tag}_b_${sym(n)} ${bterm(p, e)})"
        for (n, e) <- p.counts do
          aux += ((s"${p.tag}_c_${sym(n)}", "Int"))
          defs += s"(= ${p.tag}_c_${sym(n)} ${cterm(p, e)})"
      val names = st.map(_._1)
      if names.contains("len") then defs += "(= len' (+ len 1))"
      if names.contains("z") then defs += "(= z' 0)"
      if usesLetters then
        for i <- 1 until alphabet.length do defs += s"(= l$i' (+ l$i (ite (= sym $i) 1 0)))"
      for (t, v) <- mixed do defs += s"(= $v' (+ $v (ite ${tableTerm(t)} 1 0)))"
      for (v, (p, body)) <- counterBody do defs += s"(= $v' (+ $v (ite ${bterm(p, body)} 1 0)))"
      for (key, (stem, depth, p, body)) <- history do
        val first =
          if derived.contains(key) then
            if depth >= 2 then defs += s"(= ${stem}_2' ${back(p, body)})"
            3
          else
            if depth >= 1 then defs += s"(= ${stem}_1' ${bterm(p, body)})"
            2
        for k <- first to depth do defs += s"(= ${stem}_$k' ${stem}_${k - 1})"
      // Rule values at the previous position, for the derived windowed bodies.
      val done = mutable.Set.empty[String]
      while done.size < oldRules.size do
        val v = oldRules.keys.find(x => !done.contains(x)).get
        done += v
        val (p, kind, n) = oldRules(v)
        aux += ((v, if kind == "b" then "Bool" else "Int"))
        val rhs = if kind == "b" then bterm(p, p.bools(n), true) else cterm(p, p.counts(n), true)
        defs += s"(= $v $rhs)"
      for m <- oldModuli.toList.sorted do
        aux ++= List((s"lenm1_d$m", "Int"), (s"lenm1_r$m", "Int"))
        defs ++= List(s"(= (- len 1) (+ (* $m lenm1_d$m) lenm1_r$m))", s"(<= 0 lenm1_r$m)", s"(< lenm1_r$m $m)")
      // Division and remainder of the position by constants, as linear constraints.
      for m <- moduli.toList.filter(_ > 1).sorted do
        aux ++= List((s"len_d$m", "Int"), (s"len_r$m", "Int"), (s"len1_d$m", "Int"), (s"len1_r$m", "Int"))
        defs ++= List(s"(= len (+ (* $m len_d$m) len_r$m))", s"(<= 0 len_r$m)", s"(< len_r$m $m)",
          s"(= (+ len 1) (+ (* $m len1_d$m) len1_r$m))", s"(<= 0 len1_r$m)", s"(< len1_r$m $m)")
      (aux.toList, defs.toList.map(bar))

    def outputVar(i: Int): String = s"${progs(i).tag}_b_${sym(progs(i).output)}"

    /** Clauses that are satisfiable iff the relation holds on all nonempty
      * words: equivalent, subset (a implies b), disjoint, or check (a accepts
      * every nonempty word). Lemmas are facts about the state proved inductive
      * beforehand, assumed before each step. */
    def smtlib(relation: String = "equivalent", lemmas: Seq[String] = Nil): String =
      if (relation == "check") != (progs.length == 1) then
        throw ChcError(s"relation $relation takes ${if relation == "check" then "one program" else "two programs"}")
      val st = state()
      val (aux, defs0) = step()
      val defs = lemmas.toList ++ defs0
      def decl(vs: List[(String, String)]) =
        vs.map((v, s) => if v.contains("'") then s"(|$v| $s)" else s"($v $s)").mkString(" ")
      val old = st.map(_._1).mkString(" ")
      val nw = st.map((v, _) => s"|$v'|").mkString(" ")
      val sorts = st.map(_._2).mkString(" ")
      val primed = st.map((v, s) => (v + "'", s))
      val init = st.map((v, s) => s"(= $v ${if s == "Bool" then "false" else "0"})").mkString(" ")
      val outA = outputVar(0)
      val outB = if progs.length > 1 then outputVar(1) else "None"
      val violation = relation match
        case "equivalent" => s"(not (= $outA $outB))"
        case "subset"     => s"(and $outA (not $outB))"
        case "disjoint"   => s"(and $outA $outB)"
        case "check"      => s"(not $outA)"
        case other        => throw java.util.NoSuchElementException(s"'$other'")
      val stepLines = defs.map(d => s"           $d")
      val lines = List(
        "(set-logic HORN)",
        "; C-RASP equivalence: Inv holds after every prefix; no step reaches different outputs.",
        s"; symbols: ${alphabet.indices.map(i => s"$i=${alphabet(i)}").mkString(" ")}",
        s"; relation: $relation",
        s"(declare-fun Inv ($sorts) Bool)",
        s"(assert (forall (${decl(st)}) (=> (and $init true) (Inv $old))))",
        s"(assert (forall (${decl(st ++ primed ++ aux)})",
        s"  (=> (and (Inv $old)",
      ) ++ stepLines ++ List(
        s"      ) (Inv $nw))))",
        s"(assert (forall (${decl(st ++ primed ++ aux)})",
        s"  (=> (and (Inv $old)",
      ) ++ stepLines ++ List(
        s"           $violation",
        "      ) false)))",
        "(check-sat)",
      )
      lines.mkString("\n") + "\n"

  // ----------------------------------------------------------------------------
  // The same transition system as a Lustre node, for Kind2
  // ----------------------------------------------------------------------------

  sealed trait Sexp
  final case class Atom(s: String) extends Sexp
  final case class SList(items: List[Sexp]) extends Sexp

  private val sexpToken = """\(|\)|\|[^|]*\||[^\s()]+""".r

  def sexp(text: String): Sexp =
    val tokens = sexpToken.findAllIn(text).toVector
    var pos = 0
    def parse(): Sexp =
      val tok = tokens(pos)
      pos += 1
      if tok != "(" then Atom(tok)
      else
        val items = mutable.ArrayBuffer.empty[Sexp]
        while tokens(pos) != ")" do items += parse()
        pos += 1
        SList(items.toList)
    parse()

  private val lustreOps = Map("and" -> "and", "or" -> "or", "=" -> "=", "<=" -> "<=", "<" -> "<", ">=" -> ">=",
    ">" -> ">", "+" -> "+", "*" -> "*")

  private def stripBars(s: String) = s.dropWhile(_ == '|').reverse.dropWhile(_ == '|').reverse

  private def lustreTerm(e: Sexp, rename: String => String): String = e match
    case Atom(s) =>
      val n = stripBars(s)
      if n.matches("-?\\d+") || n == "true" || n == "false" then n else rename(n)
    case SList(items) =>
      val op = items.head match { case Atom(s) => s; case l => lustreTerm(l, rename) }
      val args = items.tail.map(lustreTerm(_, rename))
      op match
        case "not" => s"(not ${args(0)})"
        case "ite" => s"(if ${args(0)} then ${args(1)} else ${args(2)})"
        case "-"   => if args.length == 1 then s"(- ${args(0)})" else "(" + args.mkString(" - ") + ")"
        case "=" if args.length == 2 => s"(${args(0)} = ${args(1)})"
        case o if lustreOps.contains(o) => "(" + args.mkString(s" ${lustreOps(o)} ") + ")"
        case o => throw ChcError(s"no Lustre form for $o")

  private val divMod = "(len|len1|lenm1)_([dr])(\\d+)".r

  /** The lockstep product as one Lustre node over the symbol stream S (one
    * symbol per instant, every prefix a word). Each state variable x is the
    * pair x (before the step) and x_n (after it); the property is checked
    * after every prefix, and the lemmas are extra checks on the state. */
  def lustre(encoder: Encoder, relation: String = "equivalent", lemmas: Seq[String] = Nil): String =
    if (relation == "check") != (encoder.progs.length == 1) then
      throw ChcError(s"relation $relation takes ${if relation == "check" then "one program" else "two programs"}")
    val st = encoder.state()
    val (aux, defs) = encoder.step()
    val names = st.map(_._1).toSet
    val auxNames = aux.map(_._1).toSet
    def rename(n: String): String =
      if n.endsWith("'") then n.dropRight(1) + "_n" else if n == "sym" then "S" else n
    val sort = Map("Int" -> "int", "Bool" -> "bool")
    val equations = mutable.ArrayBuffer.empty[String]
    val defined = mutable.Set.empty[String]
    for d <- defs do
      sexp(d) match
        case SList(Atom("=") :: Atom(t0) :: rhs :: _) =>
          val target = stripBars(t0)
          if target.endsWith("'") || auxNames.contains(target) then
            equations += s"  ${rename(target)} = ${lustreTerm(rhs, rename)};"
            defined += target
        case _ =>
    for (v, _) <- aux do
      v match
        case divMod(base, dr, m) =>
          val b = Map("len" -> "len", "len1" -> "(len + 1)", "lenm1" -> "(len - 1)")(base)
          equations += s"  $v = $b ${if dr == "d" then "div" else "mod"} $m;"
          defined += v
        case _ =>
    val missing = aux.map(_._1).filter(v => !defined.contains(v) && v != "sym") ++
      st.map(_._1).filter(v => !defined.contains(v + "'"))
    if missing.nonEmpty then throw ChcError(s"undefined in the Lustre node: ${missing.map(m => s"'$m'").mkString("[", ", ", "]")}")
    for (v, s) <- st do equations += s"  $v = ${if s == "Bool" then "false" else "0"} -> pre(${v}_n);"
    val outA = encoder.outputVar(0)
    val outB = if encoder.progs.length > 1 then encoder.outputVar(1) else "None"
    val good = relation match
      case "equivalent" => s"$outA = $outB"
      case "subset"     => s"(not $outA) or $outB"
      case "disjoint"   => s"(not $outA) or (not $outB)"
      case "check"      => outA
      case other        => throw java.util.NoSuchElementException(s"'$other'")
    val local = st.map((v, s) => s"$v: ${sort(s)};") ++ st.map((v, s) => s"${v}_n: ${sort(s)};") ++
      aux.filter(_._1 != "sym").map((v, s) => s"$v: ${sort(s)};")
    val checks = lemmas.map(l => s"  check ${lustreTerm(sexp(l), rename)};") :+ s"  check $good;"
    val alphabet = encoder.alphabet
    (List(
      s"-- C-RASP $relation as a transition system: symbols ${alphabet.indices.map(i => s"$i=${alphabet(i)}").mkString(" ")}",
      "node top (S: int) returns ();",
      s"(*@contract assume 0 <= S and S < ${alphabet.length}; *)",
      "var") ++ local.map("  " + _) ++ List("let") ++ equations ++ checks ++ List("tel", "")).mkString("\n")

  // ----------------------------------------------------------------------------
  // Linear lemmas: equalities between counters, mined from runs and proved inductive
  // ----------------------------------------------------------------------------

  /** The integer state variables after every prefix of word (empty first). */
  def stateValues(encoder: Encoder, word: IndexedSeq[String]): List[Map[String, Int]] =
    val exprB = encoder.progs.map(p => p.tag -> Evaluator(p.program).semantics(word)).toMap
    val names = encoder.state().filter(_._2 == "Int").map(_._1)
    val holds = mutable.HashMap.empty[String, IndexedSeq[Boolean]]
    for (t, v) <- encoder.mixed do
      holds(v) = word.indices.map(j => t.contains((encoder.index(word(j)), j % encoder.modulus)))
    for (v, (p, body)) <- encoder.counterBody do holds(v) = word.indices.map(j => exprB(p.tag).exprB(body, j))
    for i <- 1 until encoder.alphabet.length do holds(s"l$i") = word.map(c => encoder.index(c) == i)
    (0 to word.length).toList.map { t =>
      names.map(v => v -> (if v == "len" then t else if v == "z" then 0 else holds(v).take(t).count(identity))).toMap
    }

  /** Exact rationals for the null space. */
  final case class Q(n: BigInt, d: BigInt):
    def isZero: Boolean = n == 0
    def +(o: Q): Q = Q.of(n * o.d + o.n * d, d * o.d)
    def -(o: Q): Q = Q.of(n * o.d - o.n * d, d * o.d)
    def *(o: Q): Q = Q.of(n * o.n, d * o.d)
    def /(o: Q): Q = Q.of(n * o.d, d * o.n)
    def unary_- : Q = Q(-n, d)
  object Q:
    def of(n: BigInt, d: BigInt): Q =
      val g = n.gcd(d)
      val s = if d < 0 then -1 else 1
      if g == 0 then Q(0, 1) else Q(s * n / g, s * d / g)
    def apply(i: Int): Q = Q(BigInt(i), BigInt(1))

  /** Integer coefficients (key "1": the constant) of every equality
    * sum c[v] * v + c["1"] = 0 that all rows satisfy: the null space of the rows. */
  def affineEqualities(names: List[String], rows: List[Map[String, Int]]): List[List[(String, BigInt)]] =
    val cols = names :+ "1"
    val m = rows.map(r => (names.map(v => Q(r(v))) :+ Q(1)).toArray).toArray
    val pivots = mutable.ArrayBuffer.empty[Int]
    var rank = 0
    for c <- cols.indices do
      (rank until m.length).find(i => !m(i)(c).isZero) match
        case None =>
        case Some(pr) =>
          val tmp = m(rank); m(rank) = m(pr); m(pr) = tmp
          val piv = m(rank)(c)
          m(rank) = m(rank).map(_ / piv)
          for i <- m.indices if i != rank && !m(i)(c).isZero do
            val f = m(i)(c)
            m(i) = m(i).zip(m(rank)).map((x, y) => x - f * y)
          pivots += c
          rank += 1
    val result = mutable.ArrayBuffer.empty[List[(String, BigInt)]]
    for free <- cols.indices if !pivots.contains(free) do
      val vec = Array.fill(cols.length)(Q(0))
      vec(free) = Q(1)
      for (pc, i) <- pivots.zipWithIndex do vec(pc) = -m(i)(free)
      val scale = vec.map(_.d).foldLeft(BigInt(1))((a, b) => a * b / a.gcd(b))
      val ints = vec.map(x => x.n * (scale / x.d))
      val g = ints.foldLeft(BigInt(0))(_.gcd(_))
      result += cols.indices.toList.collect { case k if ints(k) != 0 => (cols(k), ints(k) / g) }
    result.toList

  /** An equation c over the state (sum = 0), or >= 0 when ge is set. */
  def term(eq: List[(String, BigInt)], ge: Boolean, primed: Boolean): String =
    val op = if ge then ">=" else "="
    val parts = eq.map { (v, c) =>
      var atom = if v == "1" then c.abs.toString else if primed then s"$v'" else v
      if v != "1" && c.abs != 1 then atom = s"(* ${c.abs} $atom)"
      if c > 0 then atom else s"(- $atom)"
    }
    bar(if parts.length > 1 then s"($op (+ ${parts.mkString(" ")} 0) 0)" else s"($op ${parts.head} 0)")

  /** Equalities between the integer state variables (and their lower bound 0)
    * that hold after every prefix and are inductive: mined from random words,
    * then filtered with Z3 until each follows from all of them across one step
    * (Houdini). SMT-LIB terms over the state before a step; Nil when Z3 is not
    * found. */
  def linearLemmas(encoder: Encoder, z3: Option[String] = None, words: Int = 60, length: Int = 10,
      seed: Int = 0, timeout: Int = 20): List[String] =
    val exe = Proc.which(z3.getOrElse("z3"))
    val names = encoder.state().filter(_._2 == "Int").map(_._1)
    if exe.isEmpty || names.length < 2 then return Nil
    val rng = PyRandom(seed)
    val rows = mutable.ArrayBuffer.empty[Map[String, Int]]
    for _ <- 0 until words do
      val n = rng.randint(1, length)
      val word = (0 until n).map(_ => rng.choice(encoder.alphabet))
      rows ++= stateValues(encoder, word)
    // Every integer state variable is a count; equalities need those bounds.
    var candidates: List[(List[(String, BigInt)], Boolean)] =
      names.map(v => (List((v, BigInt(1))), true)) ++
        affineEqualities(names, rows.toList).filter(_.length > 1).map((_, false))
    val st = encoder.state()
    val (aux, defs) = encoder.step()
    val decls = st.map((v, s) => s"(declare-const $v $s)") ++ st.map((v, s) => s"(declare-const |$v'| $s)") ++
      aux.map((v, s) => s"(declare-const $v $s)")
    while candidates.nonEmpty do
      val old = candidates.map((eq, ge) => term(eq, ge, false))
      val checks = candidates.map((eq, ge) => s"(push) (assert (not ${term(eq, ge, true)})) (check-sat) (pop)")
      val text = (decls ++ defs.map(d => s"(assert $d)") ++ old.map(t => s"(assert $t)") ++ checks).mkString("\n") + "\n"
      val done =
        try Proc.run(List(exe.get, "-in", s"-T:$timeout"), Some(timeout + 5.0), Some(text))
        catch case _: TimeoutExpired | _: java.io.IOException => return Nil
      val answers = done.stdout.linesIterator.map(_.strip).filter(l => l == "sat" || l == "unsat" || l == "unknown").toList
      if answers.length != candidates.length then return Nil
      val kept = candidates.zip(answers).collect { case (c, "unsat") => c }
      if kept.length == candidates.length then return old
      candidates = kept
    Nil

  // ----------------------------------------------------------------------------
  // Solving
  // ----------------------------------------------------------------------------

  val Solvers: List[String] = List("eldarica", "z3")

  /** The command line that reads the clauses on stdin. Eldarica prints a
    * counterexample derivation (-cex) after unsat, which `witness` decodes. */
  def solverCommand(solver: String, timeout: Int, executable: Option[String] = None): List[String] =
    val default = solver match
      case "eldarica" => "eld"
      case "z3"       => "z3"
      case _          => throw IllegalArgumentException(s"unknown CHC solver $solver")
    val exe = Proc.which(executable.getOrElse(default)).getOrElse(throw RuntimeException(s"$solver not found: " +
      (if solver == "eldarica" then "pass --eldarica PATH or set ELDARICA_BIN" else "pass --z3 PATH or set Z3_BIN")))
    if solver == "eldarica" then List(exe, "-in", "-cex", s"-t:$timeout") else List(exe, "-in", s"-T:$timeout")

  /** sat (an inductive invariant exists) is PROVED, unsat is NOT PROVED. */
  def classify(stdout: String): String =
    stdout.linesIterator.map(_.strip).find(l => l == "sat" || l == "unsat" || l == "unknown") match
      case Some("sat")   => "PROVED"
      case Some("unsat") => "NOT PROVED"
      case _             => "UNKNOWN"

  def violates(relation: String, outA: Boolean, outB: Option[Boolean]): Boolean = relation match
    case "equivalent" => !outB.contains(outA)
    case "subset"     => outA && !outB.getOrElse(false)
    case "disjoint"   => outA && outB.getOrElse(false)
    case "check"      => !outA
    case other        => throw java.util.NoSuchElementException(s"'$other'")

  private val invLine = """(?m)^\s*(\d+): Inv\((.*)\)""".r
  private val invStart = """(?m)^\s*\d+: Inv\(""".r

  /** Length of the word behind an Eldarica counterexample. */
  def cexLength(output: String): Option[Int] =
    val n = invStart.findAllIn(output).length
    Option.when(n > 0)(n)

  /** The Inv states of an Eldarica counterexample (-cex), first prefix first. */
  def cexStates(output: String): List[List[String]] =
    invLine.findAllMatchIn(output).map(m => (m.group(1).toInt, m.group(2))).toList
      .sortBy(-_._1).map(_._2.split(",", -1).map(_.strip).toList)

  /** All tuples of the cartesian product, last coordinate fastest. */
  private def product[A](lists: List[List[A]]): Iterator[List[A]] = lists match
    case Nil => Iterator(Nil)
    case h :: t => h.iterator.flatMap(x => product(t).map(x :: _))

  /** A word that violates the relation, read off an Eldarica counterexample
    * and confirmed with the reference evaluator. */
  def witness(encoder: Encoder, output: String, relation: String = "equivalent", limit: Int = 200000): Option[List[String]] =
    val states = cexStates(output)
    if states.isEmpty then return None
    val names = encoder.state().map(_._1)
    val k = encoder.alphabet.length
    val candidates = mutable.ArrayBuffer.empty[List[Int]]
    for (before, after) <- states.zip(states.tail) do
      if encoder.usesLetters then
        val diffs = (1 until k).map(i => after(names.indexOf(s"l$i")).toInt - before(names.indexOf(s"l$i")).toInt)
        candidates += (if diffs.contains(1) then List(diffs.indexOf(1) + 1) else List(0))
      else candidates += (0 until k).toList
    candidates += (0 until k).toList
    val progs = encoder.progs
    val ea = Evaluator(progs(0).program)
    val eb = progs.lift(1).map(p => Evaluator(p.program))
    var n = 0
    val it = product(candidates.toList)
    while it.hasNext do
      if n >= limit then return None
      val word = it.next().map(encoder.alphabet)
      if violates(relation, ea.accepts(word, progs(0).output), eb.map(_.accepts(word, progs(1).output))) then
        return Some(word)
      n += 1
    None

  /** The shortest word of length >= minLength that violates the relation, by
    * breadth-first search with the reference evaluator. */
  def shortestViolation(a: CRASP, b: Option[CRASP] = None, relation: String = "equivalent", outputA: String = "Out",
      outputB: String = "Out", minLength: Int = 1, maxLength: Int = 12, limit: Int = 2000000): Option[List[String]] =
    val ea = Evaluator(a)
    val eb = b.map(Evaluator(_))
    val alphabet = (a.alphabet ++ b.map(_.alphabet).getOrElse(Set.empty)).toList.sorted(using PyOrdering)
    var seen = 0
    var n = math.max(1, minLength)
    while n <= maxLength do
      val it = product(List.fill(n)(alphabet))
      while it.hasNext do
        val word = it.next()
        if violates(relation, ea.accepts(word, outputA), eb.map(_.accepts(word, outputB))) then return Some(word)
        seen += 1
        if seen >= limit then return None
      n += 1
    None
