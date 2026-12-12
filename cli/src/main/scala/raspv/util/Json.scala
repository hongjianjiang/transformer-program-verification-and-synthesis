package raspv.util

import scala.collection.immutable.ListMap

/** Minimal JSON with Python's json.dumps layout (", " and ": " separators,
  * ASCII output, floats as Python's repr). */
enum Json:
  case Null
  case Bool(value: Boolean)
  case Int(value: BigInt)
  case Float(value: Double)
  case Str(value: String)
  case Arr(items: List[Json])
  case Obj(fields: ListMap[String, Json])

  def obj: ListMap[String, Json] = this match
    case Obj(f) => f
    case _      => throw IllegalArgumentException(s"not a JSON object: $this")
  def arr: List[Json] = this match
    case Arr(a) => a
    case _      => throw IllegalArgumentException(s"not a JSON array: $this")
  def str: String = this match
    case Str(s) => s
    case _      => throw IllegalArgumentException(s"not a JSON string: $this")
  def int: scala.Int = this match
    case Int(v)   => v.toInt
    case Float(v) => v.toInt
    case _        => throw IllegalArgumentException(s"not a JSON number: $this")
  def num: Double = this match
    case Int(v)   => v.toDouble
    case Float(v) => v
    case _        => throw IllegalArgumentException(s"not a JSON number: $this")
  def bool: Boolean = this match
    case Bool(b) => b
    case _       => throw IllegalArgumentException(s"not a JSON Boolean: $this")
  def isNull: Boolean = this == Null
  def get(key: String): Option[Json] = this match
    case Obj(f) => f.get(key)
    case _      => None
  def apply(key: String): Json = obj(key)

object Json:
  def obj(fields: (String, Json)*): Json = Obj(ListMap(fields*))
  def arr(items: Json*): Json = Arr(items.toList)
  def str(s: String): Json = Str(s)
  def num(i: Long): Json = Int(BigInt(i))
  def num(d: Double): Json = Float(d)
  def opt(s: Option[String]): Json = s.fold(Null)(Str(_))
  def strs(xs: Iterable[String]): Json = Arr(xs.map(Str(_)).toList)

  def dumps(v: Json, sortKeys: Boolean = false): String =
    val sb = StringBuilder()
    def go(v: Json): Unit = v match
      case Null     => sb ++= "null"
      case Bool(b)  => sb ++= (if b then "true" else "false")
      case Int(i)   => sb ++= i.toString
      case Float(d) => sb ++= pyFloat(d)
      case Str(s)   => quote(s, sb)
      case Arr(xs) =>
        sb += '['
        xs.zipWithIndex.foreach { (x, i) => if i > 0 then sb ++= ", "; go(x) }
        sb += ']'
      case Obj(f) =>
        sb += '{'
        val entries = if sortKeys then f.toList.sortBy(_._1) else f.toList
        entries.zipWithIndex.foreach { case ((k, x), i) =>
          if i > 0 then sb ++= ", "
          quote(k, sb); sb ++= ": "; go(x)
        }
        sb += '}'
    go(v)
    sb.toString

  def quote(s: String, sb: StringBuilder): Unit =
    sb += '"'
    s.foreach {
      case '"'  => sb ++= "\\\""
      case '\\' => sb ++= "\\\\"
      case '\n' => sb ++= "\\n"
      case '\r' => sb ++= "\\r"
      case '\t' => sb ++= "\\t"
      case '\b' => sb ++= "\\b"
      case '\f' => sb ++= "\\f"
      case c if c < 0x20 || c > 0x7e => sb ++= f"\\u${c.toInt}%04x"
      case c    => sb += c
    }
    sb += '"'

  /** Python's repr of a float: the shortest digits that read back, in
    * positional notation for 1e-4 <= |x| < 1e16, else as d.ddde+XX. */
  def pyFloat(d: Double): String =
    if d.isNaN then "NaN"
    else if d.isInfinite then (if d > 0 then "Infinity" else "-Infinity")
    else if d == 0 then (if 1.0 / d < 0 then "-0.0" else "0.0")
    else
      val bd = BigDecimal(java.lang.Double.toString(d)).bigDecimal.stripTrailingZeros
      val digits = bd.unscaledValue.abs.toString
      val exp = digits.length - 1 - bd.scale // decimal exponent of the first digit
      val sign = if d < 0 then "-" else ""
      if exp >= -5 && exp < 16 then
        val plain = bd.abs.toPlainString
        sign + (if plain.contains('.') then plain else plain + ".0")
      else
        val mant = if digits.length == 1 then digits else digits.head.toString + "." + digits.tail
        sign + mant + "e" + (if exp < 0 then "-" else "+") + f"${math.abs(exp)}%02d"

  def parse(text: String): Json = new Reader(text).document()

  private final class Reader(s: String):
    var i = 0
    def ws(): Unit = while i < s.length && " \t\r\n".indexOf(s.charAt(i)) >= 0 do i += 1
    def fail(msg: String) = throw IllegalArgumentException(s"JSON: $msg at offset $i")
    def document(): Json =
      val v = value(); ws()
      if i != s.length then fail("trailing text")
      v
    def value(): Json =
      ws()
      if i >= s.length then fail("unexpected end")
      s.charAt(i) match
        case '{' =>
          i += 1; ws()
          val b = ListMap.newBuilder[String, Json]
          if s.charAt(i) == '}' then { i += 1; Obj(b.result()) }
          else
            var more = true
            while more do
              ws(); val k = string(); ws()
              if s.charAt(i) != ':' then fail("expected :")
              i += 1
              b += k -> value(); ws()
              s.charAt(i) match
                case ',' => i += 1
                case '}' => i += 1; more = false
                case _   => fail("expected , or }")
            Obj(b.result())
        case '[' =>
          i += 1; ws()
          val b = List.newBuilder[Json]
          if s.charAt(i) == ']' then { i += 1; Arr(Nil) }
          else
            var more = true
            while more do
              b += value(); ws()
              s.charAt(i) match
                case ',' => i += 1
                case ']' => i += 1; more = false
                case _   => fail("expected , or ]")
            Arr(b.result())
        case '"' => Str(string())
        case 't' if s.startsWith("true", i)  => i += 4; Bool(true)
        case 'f' if s.startsWith("false", i) => i += 5; Bool(false)
        case 'n' if s.startsWith("null", i)  => i += 4; Null
        case 'N' if s.startsWith("NaN", i)   => i += 3; Float(Double.NaN)
        case 'I' if s.startsWith("Infinity", i) => i += 8; Float(Double.PositiveInfinity)
        case _ =>
          if s.startsWith("-Infinity", i) then { i += 9; Float(Double.NegativeInfinity) }
          else
            val start = i
            while i < s.length && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0 do i += 1
            val t = s.substring(start, i)
            if t.isEmpty then fail("unexpected character")
            if t.exists(c => c == '.' || c == 'e' || c == 'E') then Float(t.toDouble) else Int(BigInt(t))
    def string(): String =
      if s.charAt(i) != '"' then fail("expected string")
      i += 1
      val sb = StringBuilder()
      while s.charAt(i) != '"' do
        val c = s.charAt(i)
        if c == '\\' then
          i += 1
          s.charAt(i) match
            case 'n' => sb += '\n'
            case 't' => sb += '\t'
            case 'r' => sb += '\r'
            case 'b' => sb += '\b'
            case 'f' => sb += '\f'
            case 'u' => sb += Integer.parseInt(s.substring(i + 1, i + 5), 16).toChar; i += 4
            case other => sb += other
          i += 1
        else { sb += c; i += 1 }
      i += 1
      sb.toString
