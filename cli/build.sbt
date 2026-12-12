// The rasp command line (see ../rasp): the C-RASP translations (Lustre,
// Horn clauses, transformers), the solver drivers, and the commands that run
// the two Scala projects ../brasp and ../crasp in their own JVMs.
lazy val root = (project in file("."))
  .settings(
    name := "raspv",
    scalaVersion := "3.7.3",
    scalacOptions ++= Seq("-deprecation", "-feature"),
    libraryDependencies += "org.scalameta" %% "munit" % "1.0.0" % Test,
    Compile / mainClass := Some("raspv.Main"),
    assembly / mainClass := Some("raspv.Main"),
    assembly / assemblyJarName := "raspv.jar",
    Test / fork := true,
    Test / javaOptions += "-Xss64m",
  )
