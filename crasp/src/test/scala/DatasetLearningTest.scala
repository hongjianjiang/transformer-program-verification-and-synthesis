import Crasp.*
import LS.*

class DatasetLearningTest extends munit.FunSuite:
  test("printer orders shared Boolean and count dependencies before use") {
    val p = CRASP(Set("a", "b"), List(
      BoolRule("B1", BoolAtomComparison(true, CountAtomCountRule("C1"), CountAtomConst(2))),
      BoolRule("B2", BoolAtomInitial("a")),
      BoolRule("Out", BoolAtomBoolRule("B1"))),
      List(CountRule("C1", CountAtomCounting(BoolAtomBoolRule("B2"), None, None))))
    val order = GlobalOrder.makeRuleOrder(p.boolRules, p.countRules)
    assert(order.indexOf("B2") < order.indexOf("C1"))
    assert(order.indexOf("C1") < order.indexOf("B1"))
    assert(CRASPParser.parse(Printer.pretty(p), enforceOrder = false).isRight)
  }

  test("shared CLI search grammar produces parseable programs with the same sample labels") {
    val pos = List("a", "ab", "ba")
    val neg = List("", "b", "bb")
    val result = UniversalLearner.learn(pos, neg, UniversalLearnerConfig(
      numBoolVars = 2, numCountVars = 2, allowRunParity = false,
      sa = LocalSearchSA.SAConfig(iters = 200, continueAfterPerfect = false)), seed = 42,
      alphabetOverride = Some(Set("a", "b")))
    val text = Printer.pretty(result.program)
    assert(!text.contains("rp("))
    val parsed = CRASPParser.parse(text, enforceOrder = false).fold(fail(_), identity)
    val before = new CRASPEvaluator(result.program)
    val after = new CRASPEvaluator(parsed)
    (pos ++ neg).foreach { w =>
      assertEquals(after.classifyWith("Out", w.toVector.map(_.toString)), before.classifyWith("Out", w.toVector.map(_.toString)))
    }
  }

  test("compiled scorer agrees with the reference evaluator on searched programs") {
    // Programs visited by the search itself, on words that include the empty word.
    val rng = new scala.util.Random(7)
    val words = (List("") ++ List.fill(120)(List.fill(rng.nextInt(14))(if rng.nextBoolean() then "a" else "b").mkString)).distinct
    val examples = words.map(w => (w.toVector.map(_.toString), w.count(_ == 'a') == w.count(_ == 'b')))
    val sample = EncodedSample(examples)
    var programs = 0
    for seed <- 0 until 6 do
      val result = UniversalLearner.learn(words.filter(w => w.count(_ == 'a') == w.count(_ == 'b')),
        words.filterNot(w => w.count(_ == 'a') == w.count(_ == 'b')), UniversalLearnerConfig(
          numBoolVars = 3, numCountVars = 3, allowRunParity = seed % 2 == 0,
          sa = LocalSearchSA.SAConfig(iters = 150, continueAfterPerfect = false)), seed = seed,
        alphabetOverride = Some(Set("a", "b")))
      val reference = new CRASPEvaluator(result.program)
      val fast = new FastEvaluator(result.program, "Out", sample)
      examples.indices.foreach(i => assertEquals(fast.classify(i), reference.classifyWith("Out", examples(i)._1), (seed, words(i))))
      programs += 1
    assertEquals(programs, 6)
  }

  test("compiled scorer handles windows, conditionals, periods and run parity like the reference") {
    val dyck = CRASP(Set("a", "b"), List(
      BoolRule("Viol", BoolAtomComparison(true, CountAtomCountRule("Ca"), CountAtomCountRule("Cb"))),
      BoolRule("Out", BoolExprAnd(BoolAtomEqual(CountAtomCountRule("Ca"), CountAtomCountRule("Cb")),
        BoolAtomEqual(CountAtomCounting(BoolAtomBoolRule("Viol"), None, None), CountAtomConst(0))))),
      List(CountRule("Ca", CountAtomCounting(BoolAtomInitial("a"), None, None)),
        CountRule("Cb", CountAtomCounting(BoolAtomInitial("b"), None, None))))
    val handmade = CRASP(Set("a", "b"), List(
      BoolRule("A", BoolAtomInitial("a")),
      BoolRule("Odd", BoolAtomPositionPeriod(2, 1)),
      BoolRule("Run", BoolAtomRunParity("b")),
      BoolRule("Prev", BoolAtomComparison(true, CountAtomConst(0), CountAtomCounting(BoolAtomBoolRule("A"), Some(1), None))),
      BoolRule("Win", BoolAtomComparison(false, CountAtomConst(2), CountAtomCounting(BoolAtomInitial("b"), Some(0), Some(3)))),
      BoolRule("Suf", BoolAtomEqual(CountAtomCounting(BoolAtomBoolRule("Odd"), None, Some(2)), CountAtomConst(1))),
      BoolRule("Out", BoolExprOr(BoolExprAnd(BoolAtomBoolRule("Prev"), BoolExprNot(BoolAtomBoolRule("Run"))),
        BoolExprAnd(BoolAtomBoolRule("Win"), BoolAtomComparison(true, CountAtomCountRule("K"), CountAtomCountRule("M")))))),
      List(
        CountRule("K", CountExprConditional("Suf", CountAtomCounting(BoolAtomBoolRule("A"), None, None),
          CountExprSubtract(CountAtomCounting(BoolAtomBoolRule("Run"), None, None), CountAtomConst(1)))),
        CountRule("M", CountExprMax(CountExprMin(CountAtomCountRule("K"), CountAtomConst(3)),
          CountExprAdd(CountAtomCounting(BoolAtomBoolRule("Win"), None, None), CountAtomConst(-1))))))
    val words = (0 to 9).flatMap(n => (0 until (1 << n)).map(bits => Vector.tabulate(n)(i => if ((bits >> i) & 1) == 1 then "a" else "b")))
    val sample = EncodedSample(words.map(w => (w, false)))
    for program <- List(dyck, handmade); out <- program.boolRules.map(_.name) do
      val reference = new CRASPEvaluator(program)
      val fast = new FastEvaluator(program, out, sample)
      words.indices.foreach(i => assertEquals(fast.classify(i), reference.classifyWith(out, words(i)), (out, words(i).mkString)))
  }

  test("recursion through #< is a cycle only when asked for") {
    // B1 = a | 1 <= #<(1) B1: B1 holds from the first a on.
    val p = CRASP(Set("a", "b"), List(
      BoolRule("B1", BoolExprOr(BoolAtomInitial("a"),
        BoolAtomComparison(false, CountAtomConst(1), CountAtomCounting(BoolAtomBoolRule("B1"), Some(1), Some(1))))),
      BoolRule("Out", BoolAtomBoolRule("B1"))), Nil)
    assertEquals(StaticCycles.findCycle(p), None)
    assertEquals(StaticCycles.findCycle(p, throughPast = true), Some("B1"))
    // A #< read of a different rule is not recursion.
    val q = p.copy(boolRules = List(
      BoolRule("B2", BoolAtomInitial("a")),
      BoolRule("B1", BoolAtomComparison(false, CountAtomConst(1), CountAtomCounting(BoolAtomBoolRule("B2"), Some(1), Some(1)))),
      BoolRule("Out", BoolAtomBoolRule("B1"))))
    assertEquals(StaticCycles.findCycle(q, throughPast = true), None)
  }

  test("the learner avoids recursion through #< by default") {
    assert(LocalSearchSA.SAConfig().forbidPastRecursion)
    // "contains an a before the last b" invites B = a | #<(1) B.
    val rng = new scala.util.Random(3)
    val words = List.fill(150)(List.fill(1 + rng.nextInt(10))(if rng.nextBoolean() then "a" else "b").mkString).distinct
    def label(w: String) = w.endsWith("b") && w.dropRight(1).contains('a')
    for seed <- 0 until 6 do
      val result = UniversalLearner.learn(words.filter(label), words.filterNot(label), UniversalLearnerConfig(
        numBoolVars = 3, numCountVars = 3, allowRunParity = false,
        sa = LocalSearchSA.SAConfig(iters = 400, continueAfterPerfect = false)),
        seed = seed, alphabetOverride = Some(Set("a", "b")))
      assertEquals(StaticCycles.findCycle(result.program, throughPast = true), None, Printer.pretty(result.program))
  }
