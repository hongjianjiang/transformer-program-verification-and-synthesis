package raspv

import raspv.brasp.Drivers

/** The B-RASP solver drivers' pure parts; expected values come from the
  * Python drivers in brasp/scripts. */
class DriversSuite extends munit.FunSuite:
  test("LTLf spelling per solver") {
    val f = "!(a U (X b)) & N (F G c) | (Ab -> true)"
    assertEquals(Drivers.translate(f, "black"), "!(a U (X b)) & wX (F G c) | (Ab -> True)")
    assertEquals(Drivers.translate(f, "lisa"), "!(a U (X[!] b)) & X (F G c) | (Ab -> true)")
    assertEquals(Drivers.translate(f, "lydia"), "!(a U (X[!] b)) & X (F G c) | (\"Ab\" -> true)")
    assertEquals(Drivers.translate(f, "aalta"), f)
  }

  test("one-variable LTLf to an SMV model") {
    val (smv, names) = Drivers.ltlToSmv("a U (X !b) & N(F G c) | (a -> false)")
    assertEquals(smv, "MODULE main\nVAR\n  active : boolean;\n  p0 : boolean;\n  p1 : boolean;\n  p2 : boolean;\n" +
      "INIT active\nTRANS !active -> !next(active)\nLTLSPEC !(F(!active) & (((((p0) U (active & (X(active & " +
      "(!(p1)))))) & X(!active | (F(active & (G(!active | (p2))))))) | (p0 -> FALSE))));\n")
    assertEquals(names.toList, List("a" -> "p0", "b" -> "p1", "c" -> "p2"))
  }

  test("witnesses are read backwards up to the symbol-free sentinel") {
    assertEquals(Drivers.parseAaltaWitness("sat\n((! b), a, )\n(b, (! a), )\n((! a), (! b), )\n", List("a", "b")),
      Some(List("b", "a")))
    assertEquals(Drivers.parseAaltaWitness("sat\n(b0, (! b1), )\n((! b0), b1, )\n((! b0), (! b1), )\n",
      List("00", "01", "10", "11")), Some(List("01", "10")))
    assertEquals(Drivers.parseBlackWitness("SAT\nModel:\n- t =  0: {a, ￢b}\n- t = 1: {￢a, b}\n- t = 2: {￢a, ￢b}\n",
      List("a", "b")), Some(List("b", "a")))
    val trace = "-> State: 1.1 <-\n  active = TRUE\n  p0 = TRUE\n  p1 = FALSE\n-> State: 1.2 <-\n  p0 = FALSE\n" +
      "  p1 = TRUE\n-> State: 1.3 <-\n  p1 = FALSE\n"
    assertEquals(Drivers.nusmvWitness(trace, Map("a" -> "p0", "b" -> "p1"), List("a", "b")), Some(List("b", "a")))
  }

  test("proposition names and bit-vector alphabets") {
    assertEquals(Drivers.propositionNames(List("a", "1", "b c")), List("a", "sym1", "sym2"))
    assertEquals(Drivers.bitWidth(List("00", "01", "10", "11")), Some(2))
    assertEquals(Drivers.bitWidth(List("0", "1", "2")), None)
  }

  test("solver verdicts need an explicit answer") {
    assertEquals(Drivers.classifyAalta(0, "please input the formula:\nunsat\n"), "empty")
    assertEquals(Drivers.classifyAalta(0, "sat\n"), "nonempty")
    assertEquals(Drivers.classifyAalta(0, "???"), "unknown")
    assertEquals(Drivers.classifyAalta(Drivers.Timeout, ""), "timeout")
    assertEquals(Drivers.classifyLtlf("lydia", 0, "emptiness: nonempty\n"), "nonempty")
    assertEquals(Drivers.classifyLtlf("black", 0, "UNSAT\n"), "empty")
    assertEquals(Drivers.classifyLtlf("lisa", 3, "fatal: bad_alloc"), "size_limit")
    assertEquals(Drivers.classifyNusmv(0, "-- specification x is false\n", "bmc"), "nonempty")
    assertEquals(Drivers.classifyNusmv(0, "-- specification x is true\n", "bmc"), "unknown")
    assertEquals(Drivers.classifyNusmv(0, "-- no counterexample found with bound 100\n", "bmc"), "bound_limit")
    assertEquals(Drivers.classifyCircuit(0, "-- invariant !bad is true\n", "kind"), "empty")
    assertEquals(Drivers.classifyCircuit(0, "-- no proof or counterexample found with bound 9\n", "kind"), "bound_limit")
  }
