package raspv

object Main:
  def main(args: Array[String]): Unit =
    sys.exit(Cli.main(args.toList))
