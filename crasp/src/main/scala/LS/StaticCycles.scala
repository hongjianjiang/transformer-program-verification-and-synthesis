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
  */
object StaticCycles:

  private def boolDeps(e: BoolExpr): Set[String] = e match
    case BoolExprAnd(l, r) => boolDeps(l) ++ boolDeps(r)
    case BoolExprOr(l, r) => boolDeps(l) ++ boolDeps(r)
    case BoolExprNot(x) => boolDeps(x)
    case BoolAtomBoolRule(name) => Set(name)
    case BoolAtomComparison(_, l, r) => countDeps(l) ++ countDeps(r)
    case BoolAtomEqual(l, r) => countDeps(l) ++ countDeps(r)
    case _ => Set.empty

  private def countDeps(e: CountExpr): Set[String] = e match
    case CountExprConditional(name, t, f) => Set(name) ++ countDeps(t) ++ countDeps(f)
    case CountExprAdd(l, r) => countDeps(l) ++ countDeps(r)
    case CountExprSubtract(l, r) => countDeps(l) ++ countDeps(r)
    case CountExprMin(l, r) => countDeps(l) ++ countDeps(r)
    case CountExprMax(l, r) => countDeps(l) ++ countDeps(r)
    case CountAtomCountRule(name) => Set(name)
    case CountAtomCounting(b, start, _) => if start.forall(_ <= 0) then boolDeps(b) else Set.empty
    case CountAtomConst(_) => Set.empty

  /** A rule name on a same-position cycle, if any. */
  def findCycle(p: CRASP): Option[String] =
    val deps: Map[String, Set[String]] =
      p.boolRules.map(r => r.name -> boolDeps(r.body)).toMap ++
        p.countRules.map(r => r.name -> countDeps(r.body)).toMap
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

  def hasCycle(p: CRASP): Boolean = findCycle(p).isDefined
