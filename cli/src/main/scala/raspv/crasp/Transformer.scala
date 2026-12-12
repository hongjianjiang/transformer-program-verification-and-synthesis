package raspv.crasp

import scala.collection.mutable

/** Compile a C-RASP program into a softmax transformer
  * (rasptranslation/transformer.py).
  *
  * The construction follows Yang and Chiang, "Counting Like Transformers:
  * Compiling Temporal Counting Logic Into Softmax Transformers"
  * (arXiv:2404.04393), Section 5: a BOS token is prepended, every block is
  * post-norm, A' = LN(SA(A) + A), B(A) = LN(FFN(A') + A'), attention is
  * softmax over the positions j <= i, the FFN has one ReLU hidden layer, and
  * LN(x) = (x - mean(x)) / std(x) without gain or bias.
  *
  * Every quantity is stored as a coordinate pair (-x, +x), so every residual
  * vector has mean 0 and LN only rescales it by a positive factor; all weights
  * are bias-free and every FFN is positively homogeneous, so a Boolean is read
  * off as the sign of its + coordinate. A count #P is a uniform attention head;
  * a comparison is the FFN clamp(E + q/2, -q/2, q/2); Boolean combinations are
  * one FFN layer each (canonical DNF); +, -, constants, min, max and
  * conditionals are FFN layers. Two extensions: `% m = r` reads a periodic
  * position encoding, and `#<(k) P` and windows use attention heads with a
  * relative position bias. Programs with a cycle through `#<` or a
  * same-position cycle are rejected. */
object Transformer:
  val BosToken = "<bos>"
  val MaxDnfAtoms = 14

  /** A dense row-major matrix. */
  final class Mat(val rows: Int, val cols: Int):
    val a = new Array[Double](rows * cols)
    def apply(i: Int, j: Int): Double = a(i * cols + j)
    def update(i: Int, j: Int, v: Double): Unit = a(i * cols + j) = v
    def size: Int = rows * cols

  final case class Head(query: Mat, key: Mat, value: Mat, offset: Option[Int] = None)
  final case class Block(heads: List[Head], w1: Mat, w2: Mat)

  final case class Model(vocab: List[String], embedding: Mat, periods: List[(Int, List[Int])], blocks: List[Block],
      readout: Int, slots: List[String]):
    def dModel: Int = embedding.cols

    def embed(word: Seq[String]): Array[Array[Double]] =
      val tokens = BosToken +: word
      val index = vocab.zipWithIndex.toMap
      val x = tokens.map(t => Array.tabulate(dModel)(c => embedding(index(t), c))).toArray
      for (m, plus) <- periods; col <- tokens.indices do
        val hot = Math.floorMod(col - 1, m) // word position = column - 1
        for (p, r) <- plus.zipWithIndex do
          val sign = if r == hot then 1.0 else -1.0
          x(col)(p) += sign
          x(col)(p + 1) -= sign
      x

    private def layerNorm(x: Array[Array[Double]]): Array[Array[Double]] =
      x.map { row =>
        val mean = row.sum / row.length
        val c = row.map(_ - mean)
        val sd = math.sqrt(c.map(v => v * v).sum / c.length)
        c.map(_ / sd)
      }

    private def mulT(x: Array[Array[Double]], w: Mat): Array[Array[Double]] = // x @ w.T
      x.map(row => Array.tabulate(w.rows) { i =>
        var s = 0.0; var j = 0
        while j < w.cols do { s += row(j) * w(i, j); j += 1 }
        s
      })

    private def attention(h: Head, x: Array[Array[Double]]): Array[Array[Double]] =
      val n = x.length
      val q = mulT(x, h.query); val k = mulT(x, h.key)
      val scale = math.sqrt(math.max(1, h.query.rows).toDouble)
      val v = mulT(x, h.value)
      Array.tabulate(n) { i =>
        val allowed = (0 to i).filter(j => h.offset.forall(_ == i - j))
        val out = new Array[Double](x(0).length)
        if allowed.nonEmpty then
          val scores = allowed.map(j => q(i).zip(k(j)).map(_ * _).sum / scale)
          val mx = scores.max
          val w = scores.map(s => math.exp(s - mx))
          val total = w.sum
          for (j, wj) <- allowed.zip(w) do
            var c = 0
            while c < out.length do { out(c) += wj / total * v(j)(c); c += 1 }
        out
      }

    def forward(word: Seq[String]): Array[Array[Double]] =
      var x = embed(word)
      for block <- blocks do
        val attended = Array.fill(x.length)(new Array[Double](dModel))
        for h <- block.heads do
          val a = attention(h, x)
          for i <- x.indices; c <- 0 until dModel do attended(i)(c) += a(i)(c)
        x = layerNorm(Array.tabulate(x.length)(i => Array.tabulate(dModel)(c => attended(i)(c) + x(i)(c))))
        val hidden = mulT(x, block.w1).map(_.map(v => math.max(v, 0.0)))
        val ffn = mulT(hidden, block.w2)
        x = layerNorm(Array.tabulate(x.length)(i => Array.tabulate(dModel)(c => ffn(i)(c) + x(i)(c))))
      x

    def accepts(word: Seq[String]): Boolean = forward(word).last(readout) > 0

    def heads: List[Int] = blocks.map(_.heads.length)
    def relativeOffsetHeads: Int = blocks.map(_.heads.count(_.offset.isDefined)).sum
    def ffnHidden: List[Int] = blocks.map(_.w1.rows)
    def parameters: Long = embedding.size.toLong + blocks.map(b =>
      b.heads.map(h => h.query.size.toLong + h.key.size + h.value.size).sum + b.w1.size + b.w2.size).sum

    /** The weights as a .npz archive (numpy.savez_compressed layout): the
      * matrices, and the vocabulary, readout, slot names, periods and head
      * offsets as JSON in the uint8 array `meta`. */
    def save(path: java.nio.file.Path): Unit =
      import raspv.util.Json
      val arrays = mutable.LinkedHashMap[String, Either[Mat, Array[Byte]]]("embedding" -> Left(embedding))
      for (b, bi) <- blocks.zipWithIndex do
        arrays(s"b${bi}_w1") = Left(b.w1); arrays(s"b${bi}_w2") = Left(b.w2)
        for (h, hi) <- b.heads.zipWithIndex do
          arrays(s"b${bi}_h${hi}_q") = Left(h.query); arrays(s"b${bi}_h${hi}_k") = Left(h.key)
          arrays(s"b${bi}_h${hi}_v") = Left(h.value)
      val meta = Json.obj(
        "vocab" -> Json.strs(vocab), "readout" -> Json.num(readout.toLong), "slots" -> Json.strs(slots),
        "periods" -> Json.Obj(scala.collection.immutable.ListMap.from(periods.map((m, v) =>
          m.toString -> Json.Arr(v.map(x => Json.num(x.toLong)))))),
        "blocks" -> Json.Arr(blocks.map(b => Json.Arr(b.heads.map(_.offset.fold(Json.Null)(o => Json.num(o.toLong)))))))
      arrays("meta") = Right(Json.dumps(meta).getBytes("UTF-8"))
      val zip = java.util.zip.ZipOutputStream(java.io.BufferedOutputStream(java.nio.file.Files.newOutputStream(path)))
      try
        for (name, arr) <- arrays do
          zip.putNextEntry(java.util.zip.ZipEntry(name + ".npy"))
          zip.write(Npy.encode(arr))
          zip.closeEntry()
      finally zip.close()

  /** NPY format 1.0. */
  object Npy:
    def encode(arr: Either[Mat, Array[Byte]]): Array[Byte] =
      val (descr, shape, data) = arr match
        case Left(m) =>
          val bb = java.nio.ByteBuffer.allocate(8 * m.size).order(java.nio.ByteOrder.LITTLE_ENDIAN)
          m.a.foreach(bb.putDouble)
          ("<f8", s"(${m.rows}, ${m.cols})", bb.array)
        case Right(bytes) => ("|u1", s"(${bytes.length},)", bytes)
      var header = s"{'descr': '$descr', 'fortran_order': False, 'shape': $shape, }"
      val total = 10 + header.length + 1
      header = header + " " * ((64 - total % 64) % 64) + "\n"
      val out = java.io.ByteArrayOutputStream()
      out.write(Array[Byte](0x93.toByte, 'N', 'U', 'M', 'P', 'Y', 1, 0))
      out.write(header.length & 0xff); out.write((header.length >> 8) & 0xff)
      out.write(header.getBytes("ISO-8859-1"))
      out.write(data)
      out.toByteArray

  type Lin = mutable.LinkedHashMap[Int, Double] // + coordinate -> coefficient

  def lin(xs: (Int, Double)*): Lin = mutable.LinkedHashMap.from(xs)

  private def add(x: Lin, y: Lin): Lin =
    val out = x.clone()
    for (s, c) <- y do out(s) = out.getOrElse(s, 0.0) + c
    out
  private def scale(x: Lin, c: Double): Lin = mutable.LinkedHashMap.from(x.map((s, v) => s -> c * v))
  private def sub(x: Lin, y: Lin): Lin = add(x, scale(y, -1.0))

  /** One FFN layer: ReLU units over the input stream, writing to + coordinates
    * (the - coordinate always receives the negation). */
  final class Ffn:
    val units = mutable.ArrayBuffer.empty[(Lin, Lin)]
    val direct = mutable.LinkedHashMap.empty[Int, Lin]

    def relu(inputs: Lin, outputs: Lin): Unit = units += ((inputs.clone(), outputs.clone()))

    def addLinear(target: Int, inputs: Lin, coef: Double = 1.0): Unit =
      val row = direct.getOrElseUpdate(target, mutable.LinkedHashMap.empty)
      for (slot, c) <- inputs do row(slot) = row.getOrElse(slot, 0.0) + coef * c

    def matrices(d: Int): (Mat, Mat) =
      val all = units.clone()
      // Linear terms pass through ReLU(y) - ReLU(-y), one pair per distinct input slot.
      val through = mutable.LinkedHashMap.empty[Int, Lin]
      for (target, row) <- direct; (slot, c) <- row if c != 0 do
        val outs = through.getOrElseUpdate(slot, mutable.LinkedHashMap.empty)
        outs(target) = outs.getOrElse(target, 0.0) + c
      for (slot, outs) <- through do
        all += ((lin(slot -> 1.0), outs))
        all += ((lin(slot -> -1.0), mutable.LinkedHashMap.from(outs.map((t, c) => t -> -c))))
      val n = math.max(1, all.length)
      val w1 = Mat(n, d); val w2 = Mat(d, n)
      for ((inputs, outputs), u) <- all.zipWithIndex do
        for (slot, c) <- inputs do w1(u, slot) = w1(u, slot) + c // read the + coordinate only
        for (slot, c) <- outputs do
          w2(slot, u) = w2(slot, u) + c
          w2(slot + 1, u) = w2(slot + 1, u) - c
      (w1, w2)

  /** The BOS test, internal to the compiler. */
  private case object Bos

  private enum Tree:
    case Slot(s: Int)
    case Const(v: Boolean)
    case And(l: Tree, r: Tree)
    case Or(l: Tree, r: Tree)
    case Not(x: Tree)

  private enum AtomSlot:
    case One(s: Int)
    case Both(ge: Int, le: Int)

  final class Compiler(program: CRASP, output0: String = "Out"):
    private val bools = mutable.LinkedHashMap.empty[String, BoolExpr]
    private val counts = mutable.LinkedHashMap.empty[String, CountExpr]
    private val boolCi = mutable.HashMap.empty[String, String]
    private val countCi = mutable.HashMap.empty[String, String]
    program.boolRules.foreach { r => bools(r.name) = r.body; boolCi(r.name.toLowerCase) = r.name }
    program.countRules.foreach { r => counts(r.name) = r.body; countCi(r.name.toLowerCase) = r.name }
    val output: String = boolName(output0)
    val alphabet: List[String] = program.alphabet.toList.sorted(using PyOrdering)
    val names = mutable.ArrayBuffer.empty[String]
    checkCycles()

    // -- names and dependency analysis ------------------------------------

    private def boolName(n: String): String =
      if bools.contains(n) then n else boolCi.getOrElse(n.toLowerCase, throw CompileError(s"unknown Boolean rule $n"))

    private def countName(n: String): String =
      if counts.contains(n) then n else countCi.getOrElse(n.toLowerCase, throw CompileError(s"unknown count rule $n"))

    /** (rule kind, name, reads-the-past) for every rule e refers to. */
    private def deps(e: Syntax, past: Boolean = false): List[(String, String, Boolean)] = e match
      case BoolAtomBoolRule(n)   => List(("b", boolName(n), past))
      case CountAtomCountRule(n) => List(("c", countName(n), past))
      case c: CountAtomCounting =>
        val readsPast = past || Ast.offsets(c).exists(_.forall(_ > 0))
        deps(c.boolExpr, readsPast)
      case CountExprConditional(g, t, f) => ("b", boolName(g), past) :: (deps(t, past) ++ deps(f, past))
      case other => Ast.children(other).flatMap(deps(_, past))

    private def checkCycles(): Unit =
      val graph = mutable.LinkedHashMap.empty[(String, String), List[(String, String, Boolean)]]
      for (n, b) <- bools do graph(("b", n)) = deps(b)
      for (n, c) <- counts do graph(("c", n)) = deps(c)
      val state = mutable.HashMap.empty[(String, String), Int]
      def visit(node: (String, String), pathPast: Boolean): Unit =
        state(node) = 1
        for (kind, name, past) <- graph(node) do
          val target = (kind, name)
          if state.get(target).contains(1) then
            if past || pathPast then
              throw CompileError(s"$name depends on itself at an earlier position (through #<): evaluating it needs " +
                "a number of layers that grows with the input length, so no fixed transformer exists")
            throw CompileError(s"same-position dependency cycle through $name")
          if !state.contains(target) then visit(target, pathPast || past)
        state(node) = 2
      for node <- graph.keys do if !state.contains(node) then visit(node, false)

    // -- levels -----------------------------------------------------------

    private def levelB(e: BoolExpr): Int = e match
      case BoolExprAnd(l, r) => math.max(levelB(l), levelB(r))
      case BoolExprOr(l, r)  => math.max(levelB(l), levelB(r))
      case BoolExprNot(x)    => levelB(x)
      case _: BoolAtomInitial | _: BoolAtomPositionPeriod => 0
      case BoolAtomBoolRule(n) => ruleLevel(boolName(n))
      case BoolAtomComparison(_, l, r) => math.max(levelC(l), levelC(r))
      case BoolAtomEqual(l, r) => math.max(levelC(l), levelC(r))

    private def levelC(e: CountExpr): Int = e match
      case _: CountAtomConst      => 0
      case CountAtomCountRule(n)  => levelC(counts(countName(n)))
      case c: CountAtomCounting   => levelB(c.boolExpr) + 1
      case CountExprConditional(g, t, f) =>
        // The guard must be a finished Boolean (snapped at the end of its level).
        List(ruleLevel(boolName(g)) + 1, levelC(t), levelC(f)).max
      case CountExprAdd(l, r)      => math.max(levelC(l), levelC(r))
      case CountExprSubtract(l, r) => math.max(levelC(l), levelC(r))
      case CountExprMin(l, r)      => math.max(levelC(l), levelC(r))
      case CountExprMax(l, r)      => math.max(levelC(l), levelC(r))

    private val ruleLevels = mutable.HashMap.empty[String, Int]
    def ruleLevel(n: String): Int = ruleLevels.get(n) match
      case Some(l) => l
      case None =>
        val l = levelB(bools(n))
        ruleLevels(n) = l
        l

    // -- slots ------------------------------------------------------------

    /** Pairs are laid out as (+x at p, -x at p+1); returns p. */
    def newPair(name: String): Int =
      val p = names.length
      names ++= List(s"+$name", s"-$name")
      p

    // -- compilation ------------------------------------------------------

    private var T = 0
    private var BOS = 0
    private val booleans = mutable.ArrayBuffer.empty[Int]
    private val atomSlots = mutable.HashMap.empty[Any, AtomSlot]
    private val ruleSlots = mutable.HashMap.empty[String, Int]
    private val bodySlots = mutable.HashMap.empty[String, Int]
    private val periods = mutable.LinkedHashMap.empty[Int, List[Int]]
    private var transient = mutable.ArrayBuffer.empty[Int]
    private var freshGtz = mutable.Set.empty[Int]
    private var q = 0
    private var prefix = mutable.HashMap.empty[String, Int]
    private var offsetRaw = mutable.HashMap.empty[(String, Int), Int]
    private var offsetUnits = mutable.HashMap.empty[(String, Int), Int]
    private var layers = mutable.HashMap.empty[Int, Ffn]

    def compile(): Model =
      T = newPair("true")
      BOS = newPair("bos")
      val letters = alphabet.map(a => a -> newPair(s"letter $a"))
      booleans ++= List(T, BOS) ++ letters.map(_._2)
      for (a, p) <- letters do atomSlots(("letter", a)) = AtomSlot.One(p)
      // Periodic encodings for every % m used anywhere.
      for m <- periodsUsed().toList.sorted do
        val plus = (0 until m).map(r => newPair(s"pos mod $m = $r")).toList
        periods(m) = plus
        booleans ++= plus
      val needed = reachable()
      val top = needed.map(ruleLevel).max
      val blocks = mutable.ArrayBuffer.empty[Block]
      var finalSlot = -1
      // Python iterated a set here, so its order depended on the hash seed;
      // sorted names make the layout reproducible.
      val neededSorted = needed.toList.sorted(using PyOrdering)
      for level <- 0 to top do
        val rules = program.boolRules.filter(r => needed.contains(r.name) && ruleLevel(r.name) == level)
        val bs = bodies(neededSorted).filter(b => levelB(b.boolExpr) == level)
        if level > 0 then blocks ++= countStage(level, needed)
        val ffn = Ffn()
        for r <- rules do ruleSlots(r.name) = dnf(ffn, r.body, false, level, r.name)
        for body <- bs do
          val key = body.boolExpr.repr
          if !bodySlots.contains(key) then
            bodySlots(key) = dnf(ffn, body.boolExpr, true, level, s"body $key")
        if level == ruleLevel(output) then
          finalSlot = dnf(ffn, BoolAtomBoolRule(output), true, level, "accept")
        for slot <- transient do ffn.addLinear(slot, lin(slot -> 1.0), -1.0) // zero counts and intermediates
        transient = mutable.ArrayBuffer.empty
        blocks += block(Nil, ffn)
      val d = names.length
      val embedding = Mat(alphabet.length + 1, d)
      val vocab = BosToken :: alphabet
      for (token, t) <- vocab.zipWithIndex do
        val values = mutable.LinkedHashMap[Int, Double](T -> 1.0, BOS -> (if token == BosToken then 1.0 else -1.0))
        for (a, p) <- letters do values(p) = if token == a then 1.0 else -1.0
        for (p, v) <- values do { embedding(t, p) = v; embedding(t, p + 1) = -v }
      // Blocks were built while slots were still being allocated; pad them to the final width.
      Model(vocab, embedding, periods.toList, blocks.map(pad(_, d)).toList, finalSlot, names.toList)

    private def pad(b: Block, d: Int): Block =
      def grow(m: Mat, rowsToo: Boolean): Mat =
        val out = Mat(if rowsToo then d else m.rows, d)
        for i <- 0 until m.rows; j <- 0 until m.cols do out(i, j) = m(i, j)
        out
      val heads = b.heads.map(h => Head(grow(h.query, false), grow(h.key, false), grow(h.value, true), h.offset))
      val w1 = Mat(b.w1.rows, d)
      for i <- 0 until b.w1.rows; j <- 0 until b.w1.cols do w1(i, j) = b.w1(i, j)
      val w2 = Mat(d, b.w2.cols)
      for i <- 0 until b.w2.rows; j <- 0 until b.w2.cols do w2(i, j) = b.w2(i, j)
      Block(heads, w1, w2)

    private def block(heads: List[Head], ffn: Ffn): Block =
      val (w1, w2) = ffn.matrices(names.length)
      Block(heads, w1, w2)

    private def periodsUsed(): Set[Int] =
      val found = mutable.Set.empty[Int]
      def walk(e: Syntax): Unit =
        e match
          case BoolAtomPositionPeriod(p, _) =>
            if p <= 0 then throw CompileError("% 0 is not a period")
            found += p
          case _ =>
        Ast.children(e).foreach(walk)
      (bools.values ++ counts.values).foreach(walk)
      found.toSet

    private def reachable(): Set[String] =
      val seen = mutable.Set.empty[(String, String)]
      val stack = mutable.Stack[(String, String)](("b", output))
      while stack.nonEmpty do
        val (kind, n) = stack.pop()
        if !seen.contains((kind, n)) then
          seen += ((kind, n))
          val body: Syntax = if kind == "b" then bools(n) else counts(n)
          stack.pushAll(deps(body).map((k, m, _) => (k, m)))
      seen.collect { case ("b", n) => n }.toSet

    private def countAtoms(e: Syntax, acc: mutable.ArrayBuffer[CountAtomCounting]): mutable.ArrayBuffer[CountAtomCounting] =
      e match
        case c: CountAtomCounting  => acc += c
        case CountAtomCountRule(n) => countAtoms(counts(countName(n)), acc)
        case other                 => Ast.children(other).foreach(countAtoms(_, acc))
      acc

    /** Comparison atoms of a Boolean expression, without entering referenced rules. */
    private def comparisons(e: BoolExpr, acc: mutable.ArrayBuffer[BoolExpr]): mutable.ArrayBuffer[BoolExpr] =
      e match
        case _: BoolAtomComparison | _: BoolAtomEqual => acc += e
        case BoolExprAnd(l, r) => comparisons(l, acc); comparisons(r, acc)
        case BoolExprOr(l, r)  => comparisons(l, acc); comparisons(r, acc)
        case BoolExprNot(x)    => comparisons(x, acc)
        case _ =>
      acc

    private def bodies(rules: List[String]): List[CountAtomCounting] =
      rules.flatMap(n => comparisons(bools(n), mutable.ArrayBuffer.empty).flatMap(c =>
        countAtoms(c, mutable.ArrayBuffer.empty)))

    private def cmpLevel(c: BoolExpr): Int = c match
      case BoolAtomComparison(_, l, r) => math.max(levelC(l), levelC(r))
      case BoolAtomEqual(l, r)         => math.max(levelC(l), levelC(r))
      case _                           => -1

    // -- one level of counting -------------------------------------------

    /** Attention for the counts of this level, then the FFN layers that
      * compute every comparison of this level and clamp all Booleans to +-q/2. */
    private def countStage(level: Int, rules: Set[String]): List[Block] =
      val cmps = rules.toList.sorted(using PyOrdering).flatMap(n =>
        comparisons(bools(n), mutable.ArrayBuffer.empty).filter(c => cmpLevel(c) == level))
      freshGtz = mutable.Set.empty
      q = newPair(s"q level $level")
      transient = mutable.ArrayBuffer(q)
      val value = mutable.LinkedHashMap[Int, Lin](q -> lin(BOS -> 0.5, T -> 0.5))
      val offsetValues = mutable.HashMap.empty[Int, mutable.LinkedHashMap[Int, Lin]]
      prefix = mutable.HashMap.empty
      offsetRaw = mutable.HashMap.empty
      offsetUnits = mutable.HashMap.empty // per level: counts are recomputed at every level
      for c <- cmps; atom <- countAtoms(c, mutable.ArrayBuffer.empty) do
        val key = atom.boolExpr.repr
        val body = bodySlots(key)
        Ast.offsets(atom) match
          case None =>
            if !prefix.contains(key) then
              val p = newPair(s"#($key) level $level")
              prefix(key) = p
              transient += p
              value(p) = lin(body -> 0.5, T -> 0.5)
          case Some(ks) =>
            for k <- ks if !offsetRaw.contains((key, k)) do
              val p = newPair(s"$key at i-$k")
              offsetRaw((key, k)) = p
              transient += p
              offsetValues.getOrElseUpdate(k, mutable.LinkedHashMap.empty)(p) = lin(body -> 0.5, T -> 0.5)
      val heads = valueHead(None, value) :: offsetValues.toList.sortBy(_._1).map((k, vals) => valueHead(Some(k), vals))
      layers = mutable.HashMap.empty
      for c <- cmps do
        val key = c.repr
        if !atomSlots.contains(key) then
          c match
            case BoolAtomEqual(l, r) =>
              val ge = { val big = linear(r, level); val small = linear(l, level); gtz(big, small, 0) }
              val le = { val big = linear(l, level); val small = linear(r, level); gtz(big, small, 0) }
              atomSlots(key) = AtomSlot.Both(ge, le)
            case BoolAtomComparison(strict, l, r) =>
              val big = linear(r, level); val small = linear(l, level)
              atomSlots(key) = AtomSlot.One(gtz(big, small, if strict then 1 else 0))
            case _ =>
      val depth = (1 :: layers.keys.toList).max
      val last = layers.getOrElseUpdate(depth, Ffn())
      // Clamp every live Boolean (and T) to +-q/2 in the last layer (the gtz outputs already are).
      for b <- booleans.toList if !freshGtz.contains(b) do
        last.relu(lin(b -> 1.0, q -> 0.5), lin(b -> 1.0))
        last.relu(lin(b -> 1.0, q -> -0.5), lin(b -> -1.0))
        last.addLinear(b, lin(q -> 0.5, b -> 1.0), -1.0)
      (1 to depth).toList.map(d => block(if d == 1 then heads else Nil, layers.getOrElse(d, Ffn())))

    private def valueHead(offset: Option[Int], values: mutable.LinkedHashMap[Int, Lin]): Head =
      val d = names.length
      val v = Mat(d, d)
      for (target, inputs) <- values; (slot, c) <- inputs do
        v(target, slot) = v(target, slot) + c
        v(target + 1, slot) = v(target + 1, slot) - c
      Head(Mat(1, d), Mat(1, d), v, offset)

    private def layer(depth: Int): Ffn = layers.getOrElseUpdate(depth, Ffn())

    /** A count expression as (linear form over slots in units of q, depth of
      * its inputs, bound in units of T). */
    private def linear(e: CountExpr, level: Int): (Lin, Int, Double) = e match
      case c: CountAtomConst =>
        val v = c.intValue
        (lin(q -> v.toDouble), 0, math.abs(v).toDouble)
      case CountAtomCountRule(n) => linear(counts(countName(n)), level)
      case c: CountAtomCounting =>
        val key = c.boolExpr.repr
        Ast.offsets(c) match
          case None => (lin(prefix(key) -> 1.0), 0, 1.0)
          case Some(ks) =>
            val total = lin()
            for k <- ks do
              val node = offsetUnit(key, k)
              total(node) = total.getOrElse(node, 0.0) + 1.0
            (total, 1, ks.length.toDouble)
      case CountExprAdd(l0, r0) => addSub(l0, r0, 1.0, level)
      case CountExprSubtract(l0, r0) => addSub(l0, r0, -1.0, level)
      case CountExprMin(l0, r0) => minMax(l0, r0, isMin = true, "CountExprMin", level)
      case CountExprMax(l0, r0) => minMax(l0, r0, isMin = false, "CountExprMax", level)
      case CountExprConditional(g, t, f) =>
        val guard = ruleSlots(boolName(g))
        val (x, dx, bx) = linear(t, level)
        val (y, dy, by) = linear(f, level)
        val depth = math.max(dx, dy) + 1
        val node = newPair(s"cond level $level")
        transient += node
        val ffn = layer(depth)
        val bound = math.max(bx, by)
        // sel(B, x) = ReLU(x + K(B - T)) - ReLU(-x + K(B - T)); B = +-T.
        for (form, sign) <- List((x, 1.0), (y, -1.0)) do
          val gate = lin(guard -> sign * bound, T -> -bound)
          ffn.relu(add(form, gate), lin(node -> 1.0))
          ffn.relu(add(scale(form, -1.0), gate), lin(node -> -1.0))
        (lin(node -> 1.0), depth, bound)

    private def addSub(l0: CountExpr, r0: CountExpr, sign: Double, level: Int): (Lin, Int, Double) =
      val (l, dl, bl) = linear(l0, level)
      val (r, dr, br) = linear(r0, level)
      val out = l.clone()
      for (s, c) <- r do out(s) = out.getOrElse(s, 0.0) + sign * c
      (out, math.max(dl, dr), bl + br)

    private def minMax(l0: CountExpr, r0: CountExpr, isMin: Boolean, typeName: String, level: Int): (Lin, Int, Double) =
      val (l, dl, bl) = linear(l0, level)
      val (r, dr, br) = linear(r0, level)
      val depth = math.max(dl, dr) + 1
      val node = newPair(s"$typeName level $level")
      transient += node
      val ffn = layer(depth)
      if isMin then // min(x, y) = x - ReLU(x - y)
        ffn.addLinear(node, l)
        ffn.relu(sub(l, r), lin(node -> -1.0))
      else // max(x, y) = x + ReLU(y - x)
        ffn.addLinear(node, l)
        ffn.relu(sub(r, l), lin(node -> 1.0))
      (lin(node -> 1.0), depth, math.max(bl, br))

    /** q * P(i-k) = min(q, raw) where raw = T * P(i-k) from the offset head. */
    private def offsetUnit(key: String, k: Int): Int =
      offsetUnits.get((key, k)) match
        case Some(n) => n
        case None =>
          val raw = offsetRaw((key, k))
          val node = newPair(s"q*$key(i-$k)")
          transient += node
          val ffn = layer(1)
          ffn.addLinear(node, lin(q -> 1.0))
          ffn.relu(lin(q -> 1.0, raw -> -1.0), lin(node -> -1.0))
          offsetUnits((key, k)) = node
          node

    /** Boolean small + strict <= big, as +-q/2: ReLU(E + q) - ReLU(E) - q/2. */
    private def gtz(big: (Lin, Int, Double), small: (Lin, Int, Double), strict: Int): Int =
      val e = sub(big._1, small._1)
      if strict != 0 then e(q) = e.getOrElse(q, 0.0) - strict
      val depth = math.max(big._2, small._2) + 1
      val out = newPair("cmp")
      freshGtz += out
      val ffn = layer(depth)
      ffn.relu(add(e, lin(q -> 1.0)), lin(out -> 1.0))
      ffn.relu(e, lin(out -> -1.0))
      ffn.addLinear(out, lin(q -> -0.5))
      booleans += out
      out

    // -- Boolean formulas ----------------------------------------------------

    /** One FFN layer computing the formula (and not BOS, if masked) as +-a,
      * a = T, from atoms of magnitude a. */
    private def dnf(ffn: Ffn, formula: BoolExpr, maskBos: Boolean, level: Int, name: String): Int =
      def atomOf(e: BoolExpr): Tree = e match
        case BoolAtomInitial(c) =>
          atomSlots.get(("letter", c)) match
            case Some(AtomSlot.One(s)) => Tree.Slot(s)
            case _                     => Tree.Const(false) // a letter outside the alphabet never occurs
        case BoolAtomPositionPeriod(p, o) =>
          if 0 <= o && o < p then Tree.Slot(periods(p)(o)) else Tree.Const(false)
        case _: BoolAtomComparison | _: BoolAtomEqual =>
          atomSlots.get(e.repr) match
            case Some(AtomSlot.One(s))      => Tree.Slot(s)
            case Some(AtomSlot.Both(g, l))  => Tree.And(Tree.Slot(g), Tree.Slot(l))
            case None                       => Tree.Const(constantComparison(e))
        case other => throw AssertionError(other)
      def expand(e: BoolExpr): Tree = e match
        case BoolExprAnd(l, r) => Tree.And(expand(l), expand(r))
        case BoolExprOr(l, r)  => Tree.Or(expand(l), expand(r))
        case BoolExprNot(x)    => Tree.Not(expand(x))
        case BoolAtomBoolRule(n) =>
          val rule = boolName(n)
          if ruleSlots.contains(rule) && ruleLevel(rule) < level then Tree.Slot(ruleSlots(rule))
          else expand(bools(rule))
        case other => atomOf(other)
      val tree = if maskBos then Tree.And(expand(formula), Tree.Not(Tree.Slot(BOS))) else expand(formula)
      val atoms = mutable.ArrayBuffer.empty[Int]
      val index = mutable.HashMap.empty[Int, Int]
      def collect(t: Tree): Unit = t match
        case Tree.Slot(s) => if !index.contains(s) then { index(s) = atoms.length; atoms += s }
        case Tree.And(l, r) => collect(l); collect(r)
        case Tree.Or(l, r)  => collect(l); collect(r)
        case Tree.Not(x)    => collect(x)
        case _: Tree.Const  =>
      collect(tree)
      if atoms.length > MaxDnfAtoms then
        throw CompileError(s"$name combines ${atoms.length} atoms; at most $MaxDnfAtoms are supported")
      def value(t: Tree, bits: Array[Boolean]): Boolean = t match
        case Tree.Slot(s)   => bits(index(s))
        case Tree.Const(v)  => v
        case Tree.Not(x)    => !value(x, bits)
        case Tree.And(l, r) => value(l, bits) && value(r, bits)
        case Tree.Or(l, r)  => value(l, bits) || value(r, bits)
      val out = newPair(name)
      val a = T
      // Boolean = 2 * sum(minterms) - a, minterm = ReLU(sum of literal bits - (k - 1) a), bit = (+-B + a) / 2.
      val k = atoms.length
      for m <- 0 until (1 << k) do
        val bits = Array.tabulate(k)(i => ((m >> (k - 1 - i)) & 1) == 1)
        if value(tree, bits) then
          val inputs = lin(a -> (-(k - 1) + 0.5 * k))
          for (slot, bit) <- atoms.zip(bits) do inputs(slot) = inputs.getOrElse(slot, 0.0) + (if bit then 0.5 else -0.5)
          ffn.relu(inputs, lin(out -> 2.0))
      ffn.addLinear(out, lin(a -> -1.0))
      booleans += out
      out

    private def constantComparison(e: BoolExpr): Boolean =
      val (l, r) =
        try e match
          case BoolAtomComparison(_, l, r) => (constValue(l), constValue(r))
          case BoolAtomEqual(l, r)         => (constValue(l), constValue(r))
          case _                           => throw AssertionError(e)
        catch case _: CompileError => throw CompileError(s"comparison ${e.repr} was not compiled at its level")
      e match
        case BoolAtomEqual(_, _)             => l == r
        case BoolAtomComparison(strict, _, _) => if strict then l < r else l <= r
        case _                               => false

    private def constValue(e: CountExpr): Int = e match
      case c: CountAtomConst      => c.intValue
      case CountAtomCountRule(n)  => constValue(counts(countName(n)))
      case CountExprAdd(l, r)      => constValue(l) + constValue(r)
      case CountExprSubtract(l, r) => constValue(l) - constValue(r)
      case CountExprMin(l, r)      => math.min(constValue(l), constValue(r))
      case CountExprMax(l, r)      => math.max(constValue(l), constValue(r))
      case _                       => throw CompileError("not a constant")

  def compile(program: CRASP, output: String = "Out"): Model = Compiler(program, output).compile()
