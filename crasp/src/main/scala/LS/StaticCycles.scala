package LS

import Crasp.*

/** Same-position dependency cycles.
  *
  * The evaluator only rejects a cycle that is actually followed at run time,
  * so a program such as `B2 = b & (... C3)` with `C3 -> ... -> B4 -> B2`
  * reached only under `a` evaluates fine. The Lustre translation, and Kind2,
  * reject any cycle among same-position definitions, so the learner must not
  * produce them. A counting atom whose window ends strictly before the current
  * position (`#<(k) P`, `#<(k, e) P` with k >= 1) reads earlier positions only
  * (`pre` in Lustre) and does not create a same-position dependency.
  *
  * With `throughPast = true` such reads count as dependencies too, so the
  * check also finds recursion through the past (`B1 = a | 1 <= #<(1) B1`).
  * Kind2 accepts those programs, but no fixed-depth transformer computes them
  * (the C-RASP construction of Yang and Chiang has no `#<`), so the learner
  * can be told to avoid them.
  */
object StaticCycles:

  private def boolDeps(e: BoolExpr, past: Boolean): Set[String] = e match
    case BoolExprAnd(l, r) => boolDeps(l, past) ++ boolDeps(r, past)
    case BoolExprOr(l, r) => boolDeps(l, past) ++ boolDeps(r, past)
    case BoolExprNot(x) => boolDeps(x, past)
    case BoolAtomBoolRule(name) => Set(name)
    case BoolAtomComparison(_, l, r) => countDeps(l, past) ++ countDeps(r, past)
    case BoolAtomEqual(l, r) => countDeps(l, past) ++ countDeps(r, past)
    case _ => Set.empty

  private def countDeps(e: CountExpr, past: Boolean): Set[String] = e match
    case CountExprConditional(name, t, f) => Set(name) ++ countDeps(t, past) ++ countDeps(f, past)
    case CountExprAdd(l, r) => countDeps(l, past) ++ countDeps(r, past)
    case CountExprSubtract(l, r) => countDeps(l, past) ++ countDeps(r, past)
    case CountExprMin(l, r) => countDeps(l, past) ++ countDeps(r, past)
    case CountExprMax(l, r) => countDeps(l, past) ++ countDeps(r, past)
    case CountAtomCountRule(name) => Set(name)
    case CountAtomCounting(b, start, _) => if past || start.forall(_ <= 0) then boolDeps(b, past) else Set.empty
    case CountAtomConst(_) => Set.empty

  /** A rule name on a same-position cycle (or, with `throughPast`, any cycle), if any. */
  def findCycle(p: CRASP, throughPast: Boolean = false): Option[String] =
    val deps: Map[String, Set[String]] =
      p.boolRules.map(r => r.name -> boolDeps(r.body, throughPast)).toMap ++
        p.countRules.map(r => r.name -> countDeps(r.body, throughPast)).toMap
    val state = scala.collection.mutable.Map.empty[String, Int] // 1 = on stack, 2 = done
    def visit(n: String): Option[String] =
      state.get(n) match
        case Some(1) => Some(n)
        case Some(_) => None
        case None =>
          state(n) = 1
          val found = deps.getOrElse(n, Set.empty).iterator.map(visit).collectFirst { case Some(x) => x }
          state(n) = 2
          found
    deps.keysIterator.map(visit).collectFirst { case Some(x) => x }

  def hasCycle(p: CRASP, throughPast: Boolean = false): Boolean = findCycle(p, throughPast).isDefined
