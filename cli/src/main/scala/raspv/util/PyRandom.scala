package raspv.util

/** Python's random.Random (MT19937 with CPython's seeding and integer
  * methods), so that seeded word samples equal those of the Python tool. */
final class PyRandom(seed: Long):
  private val N = 624
  private val M = 397
  private val mt = new Array[Int](N)
  private var mti = N + 1

  locally {
    // random.seed(int): init_by_array over the 32-bit words of |seed|.
    var n = BigInt(seed).abs
    val key = scala.collection.mutable.ArrayBuffer.empty[Int]
    if n == 0 then key += 0
    while n > 0 do { key += (n & 0xffffffffL).toLong.toInt; n >>= 32 }
    initByArray(key.toArray)
  }

  private def initGenrand(s: Int): Unit =
    mt(0) = s
    var i = 1
    while i < N do
      mt(i) = 1812433253 * (mt(i - 1) ^ (mt(i - 1) >>> 30)) + i
      i += 1
    mti = N

  private def initByArray(key: Array[Int]): Unit =
    initGenrand(19650218)
    var i = 1
    var j = 0
    var k = math.max(N, key.length)
    while k > 0 do
      mt(i) = (mt(i) ^ ((mt(i - 1) ^ (mt(i - 1) >>> 30)) * 1664525)) + key(j) + j
      i += 1; j += 1
      if i >= N then { mt(0) = mt(N - 1); i = 1 }
      if j >= key.length then j = 0
      k -= 1
    k = N - 1
    while k > 0 do
      mt(i) = (mt(i) ^ ((mt(i - 1) ^ (mt(i - 1) >>> 30)) * 1566083941)) - i
      i += 1
      if i >= N then { mt(0) = mt(N - 1); i = 1 }
      k -= 1
    mt(0) = 0x80000000

  private def genrand(): Int =
    if mti >= N then
      var kk = 0
      def twist(a: Int, b: Int, c: Int): Int =
        val y = (a & 0x80000000) | (b & 0x7fffffff)
        c ^ (y >>> 1) ^ (if (y & 1) != 0 then 0x9908b0df else 0)
      while kk < N - M do { mt(kk) = twist(mt(kk), mt(kk + 1), mt(kk + M)); kk += 1 }
      while kk < N - 1 do { mt(kk) = twist(mt(kk), mt(kk + 1), mt(kk + (M - N))); kk += 1 }
      mt(N - 1) = twist(mt(N - 1), mt(0), mt(M - 1))
      mti = 0
    var y = mt(mti)
    mti += 1
    y ^= (y >>> 11)
    y ^= (y << 7) & 0x9d2c5680
    y ^= (y << 15) & 0xefc60000
    y ^= (y >>> 18)
    y

  private def u32(): Long = genrand().toLong & 0xffffffffL

  /** getrandbits(k) for 0 < k <= 64. */
  def getrandbits(k: Int): Long =
    require(k > 0 && k <= 64)
    if k <= 32 then u32() >>> (32 - k)
    else
      var r = 0L
      var bits = 0
      var left = k
      while left > 0 do
        var w = u32()
        if left < 32 then w = w >>> (32 - left)
        r |= w << bits
        bits += 32
        left -= 32
      r

  private def randbelow(n: Long): Long =
    require(n > 0, "empty range")
    val k = 64 - java.lang.Long.numberOfLeadingZeros(n)
    var r = getrandbits(k)
    while r >= n do r = getrandbits(k)
    r

  /** randint(a, b): a <= x <= b. */
  def randint(a: Int, b: Int): Int = (a + randbelow(b.toLong - a + 1)).toInt
  def randrange(n: Int): Int = randbelow(n.toLong).toInt
  def choice[A](xs: IndexedSeq[A]): A = xs(randbelow(xs.length.toLong).toInt)
  def random(): Double =
    val a = u32() >>> 5
    val b = u32() >>> 6
    (a * 67108864.0 + b) * (1.0 / 9007199254740992.0)
