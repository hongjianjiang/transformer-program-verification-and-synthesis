package raspv

import scala.collection.mutable

/** A small argparse: subcommands, long options (with unique-prefix matching
  * and --name=value), store-true flags, --x/--no-x switches, positionals
  * (optionally nargs='?'), choices and typed values. Errors and help mirror
  * argparse's wording; both end the program (exit 2 and 0). */
object Args:
  type Ns = mutable.LinkedHashMap[String, Any]

  /** Raised by a value converter for argparse's ArgumentTypeError message. */
  final class TypeError(message: String) extends Exception(message)

  final class Exit(val code: Int, val text: String, val toStderr: Boolean) extends Exception(text)

  enum Kind:
    case Store, StoreTrue, Switch

  final case class Arg(flag: Option[String], dest: String, help: String, kind: Kind, default: Any,
      required: Boolean, choices: Seq[String], typeName: String, conv: String => Any, optional: Boolean,
      metavar: String)

  final class Parser(val prog: String, val description: String = ""):
    val args = mutable.ArrayBuffer.empty[Arg]
    private var subDest: Option[String] = None
    private val subs = mutable.LinkedHashMap.empty[String, (Parser, String)]

    def option(flag: String, help: String = "", default: Any = null, required: Boolean = false,
        choices: Seq[String] = Nil, typeName: String = "", conv: String => Any = identity,
        metavar: String = ""): Unit =
      val dest = flag.stripPrefix("--").replace('-', '_')
      args += Arg(Some(flag), dest, help, Kind.Store, default, required, choices, typeName, conv, false,
        if metavar.nonEmpty then metavar else dest.toUpperCase)

    def flag(flag: String, help: String = ""): Unit =
      val dest = flag.stripPrefix("--").replace('-', '_')
      args += Arg(Some(flag), dest, help, Kind.StoreTrue, false, false, Nil, "", identity, false, "")

    def switch(flag: String, default: Boolean, help: String = ""): Unit =
      val dest = flag.stripPrefix("--").replace('-', '_')
      args += Arg(Some(flag), dest, help, Kind.Switch, default, false, Nil, "", identity, false, "")

    def positional(dest: String, help: String = "", choices: Seq[String] = Nil, typeName: String = "",
        conv: String => Any = identity, optional: Boolean = false, default: Any = null): Unit =
      args += Arg(None, dest, help, Kind.Store, default, !optional, choices, typeName, conv, optional, dest)

    def subcommands(dest: String): Unit = subDest = Some(dest)

    def command(name: String, help: String = "", description: String = ""): Parser =
      val p = Parser(s"$prog $name", description)
      subs(name) = (p, help)
      p

    // -- help and errors -----------------------------------------------------

    private def optUsage(a: Arg): String = a.kind match
      case Kind.StoreTrue => s"[${a.flag.get}]"
      case Kind.Switch    => s"[${a.flag.get} | --no-${a.flag.get.stripPrefix("--")}]"
      case Kind.Store     =>
        val core = s"${a.flag.get} ${a.metavar}"
        if a.required then core else s"[$core]"

    private def posName(a: Arg): String =
      if a.choices.nonEmpty then a.choices.mkString("{", ",", "}") else a.metavar

    def usage: String =
      val parts = mutable.ArrayBuffer("[-h]")
      args.filter(_.flag.isDefined).foreach(a => parts += optUsage(a))
      args.filter(_.flag.isEmpty).foreach(a => parts += (if a.optional then s"[${posName(a)}]" else posName(a)))
      if subDest.isDefined then parts += subs.keys.mkString("{", ",", "}") += "..."
      val head = s"usage: $prog "
      val indent = " " * head.length
      val lines = mutable.ArrayBuffer.empty[String]
      var cur = head
      var empty = true
      for part <- parts do
        if !empty && cur.length + 1 + part.length > 79 then
          lines += cur
          cur = indent + part
        else cur = if empty then cur + part else cur + " " + part
        empty = false
      lines += cur
      lines.mkString("\n")

    def help: String =
      val sb = new StringBuilder(usage + "\n")
      if description.nonEmpty then sb.append("\n" + description + "\n")
      val pos = args.filter(_.flag.isEmpty).map(a => (posName(a), a.help)).toList ++
        (if subDest.isDefined then List((subs.keys.mkString("{", ",", "}"), "")) ++
          subs.toList.map((n, s) => ("  " + n, s._2)) else Nil)
      def block(title: String, rows: List[(String, String)]): Unit =
        if rows.nonEmpty then
          sb.append(s"\n$title:\n")
          for (name, text) <- rows do
            if text.isEmpty then sb.append(s"  $name\n")
            else if name.length <= 20 then sb.append(f"  $name%-22s$text\n")
            else sb.append(s"  $name\n" + " " * 24 + text + "\n")
      block("positional arguments", pos)
      val opts = ("-h, --help", "show this help message and exit") :: args.filter(_.flag.isDefined).toList.map { a =>
        val name = a.kind match
          case Kind.Store     => s"${a.flag.get} ${a.metavar}"
          case Kind.StoreTrue => a.flag.get
          case Kind.Switch    => s"${a.flag.get}, --no-${a.flag.get.stripPrefix("--")}"
        (name, a.help)
      }
      block("options", opts)
      sb.toString

    def error(message: String): Nothing =
      throw Exit(2, s"$usage\n$prog: error: $message\n", true)

    // -- parsing -------------------------------------------------------------

    private def convert(a: Arg, raw: String): Any =
      val label = a.flag.getOrElse(a.dest)
      val value =
        try a.conv(raw)
        catch
          case e: TypeError => error(s"argument $label: ${e.getMessage}")
          case _: Exception => error(s"argument $label: invalid ${a.typeName} value: '$raw'")
      if a.choices.nonEmpty && !a.choices.contains(value) then
        error(s"argument $label: invalid choice: '$raw' (choose from ${a.choices.map(c => s"'$c'").mkString(", ")})")
      value

    private def looksNegative(t: String) = t.matches("^-\\d+$|^-\\d*\\.\\d+$")

    /** Parse tokens into ns; returns tokens nobody recognized. */
    def parseInto(tokens: List[String], ns: Ns): List[String] =
      for a <- args do ns(a.dest) = a.default
      val positionals = args.filter(_.flag.isEmpty).toList
      var pending = positionals
      val seen = mutable.Set.empty[String]
      val extras = mutable.ArrayBuffer.empty[String]
      var rest = tokens
      var onlyPositionals = false
      var chosen = false
      val names: List[(String, Arg, Boolean)] = args.toList.flatMap { a =>
        a.flag.toList.flatMap { f =>
          if a.kind == Kind.Switch then List((f, a, true), ("--no-" + f.stripPrefix("--"), a, false))
          else List((f, a, true))
        }
      }
      while rest.nonEmpty && !chosen do
        val t = rest.head
        rest = rest.tail
        if !onlyPositionals && (t == "-h" || t == "--help") then throw Exit(0, help, false)
        else if !onlyPositionals && t == "--" then onlyPositionals = true
        else if !onlyPositionals && t.startsWith("--") then
          val (name, inline) = t.indexOf('=') match
            case -1 => (t, None)
            case i  => (t.substring(0, i), Some(t.substring(i + 1)))
          val exact = names.filter(_._1 == name)
          val matches = if exact.nonEmpty then exact else names.filter(_._1.startsWith(name))
          if matches.length > 1 then
            error(s"ambiguous option: $name could match ${matches.map(_._1).mkString(", ")}")
          else if matches.isEmpty then extras += t
          else
            val (flag, a, positive) = matches.head
            seen += a.dest
            a.kind match
              case Kind.StoreTrue | Kind.Switch =>
                inline.foreach(v => error(s"argument ${a.flag.get}: ignored explicit argument '$v'"))
                ns(a.dest) = if a.kind == Kind.StoreTrue then true else positive
              case Kind.Store =>
                val raw = inline match
                  case Some(v) => v
                  case None =>
                    rest match
                      case v :: tail if !(v.startsWith("-") && v != "-" && !looksNegative(v)) =>
                        rest = tail; v
                      case _ => error(s"argument ${a.flag.get}: expected one argument")
                ns(a.dest) = convert(a, raw)
        else if !onlyPositionals && t.startsWith("-") && t != "-" && !looksNegative(t) then extras += t
        else if pending.nonEmpty then
          val a = pending.head
          pending = pending.tail
          ns(a.dest) = convert(a, t)
          seen += a.dest
        else if subDest.isDefined then
          val dest = subDest.get
          subs.get(t) match
            case None =>
              error(s"argument $dest: invalid choice: '$t' (choose from ${subs.keys.map(c => s"'$c'").mkString(", ")})")
            case Some((p, _)) =>
              ns(dest) = t
              chosen = true
              extras ++= p.parseInto(rest, ns)
              rest = Nil
        else extras += t
      val missing = args.toList.filter(a => a.required && !seen(a.dest) && !(a.flag.isEmpty && a.optional))
        .map(a => a.flag.getOrElse(a.dest)) ++ (if subDest.isDefined && !chosen then subDest.toList else Nil)
      if missing.nonEmpty then error(s"the following arguments are required: ${missing.mkString(", ")}")
      extras.toList

    def parse(tokens: List[String]): Ns =
      val ns: Ns = mutable.LinkedHashMap.empty
      val extras = parseInto(tokens, ns)
      if extras.nonEmpty then error(s"unrecognized arguments: ${extras.mkString(" ")}")
      ns
