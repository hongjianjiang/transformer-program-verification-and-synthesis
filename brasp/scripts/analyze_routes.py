#!/usr/bin/env python3
"""Analyse a `scripts/rerun_figure2.sh` output directory for the paper.

    python3 scripts/analyze_routes.py OUT [--jar JAR] [--no-replay]

Reads OUT/instances.tsv, OUT/reference.jsonl and OUT/<engine>/rep<k>.jsonl and
writes, next to them:

  analysis.md          per-engine counts, virtual best solver (VBS), instances
                       decided by exactly one engine, cross-route and reference
                       disagreements, witness replay, timing spread over passes
  cactus.tex           PGFPlots cactus plot (instances decided vs. time limit)
  scatter.tex          PGFPlots scatter plot D+ABC vs. E+ABC (log-log)
  macros.tex           \\newcommand values quoted in the paper text
  per_instance.csv     median wall time (or failure status) per instance/engine

An (instance, engine) pair counts as decided when every pass reports the same
verdict (empty / nonempty); its time is the median wall time over the passes.
A pair that is decided in some passes and not in others is reported as
unstable, and pairs with conflicting verdicts as disagreeing. Witnesses that a
route reports (NuSMV, Aalta) and that the route did not replay itself are
replayed here through the compiler's evaluator, as in scripts/aalta_baseline.py.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import subprocess
from collections import defaultdict
from pathlib import Path

# Engine directory -> (label in the paper, plot style). Order = legend order.
ENGINES = {
    "direct-abc": ("D+ABC", "blue!70!black, mark=*"),
    "elim-abc": ("E+ABC", "red!70!black, mark=square*"),
    "direct-nusmv": ("D+NuSMV BDD", "violet, mark=triangle*"),
    "aalta": ("E+Aalta", "green!50!black, mark=diamond*"),
    "circuit-nusmv-kind": ("D+NuSMV kind", "orange!80!black, mark=pentagon*"),
    "elim-nusmv-bdd": ("E+NuSMV BDD", "magenta, mark=x"),
    "lisa": ("E+Lisa", "brown, mark=+"),
    "elim-nusmv-bmc": ("E+NuSMV BMC", "gray, mark=o"),
}
DECIDED = {"empty", "nonempty"}
ROOT = Path(__file__).resolve().parent.parent


def load(out: Path):
    manifest = [l.split("\t") for l in (out / "instances.tsv").read_text().splitlines() if l.strip()]
    tasks = [(t, f, p.strip()) for t, f, p in manifest]
    reference = {}
    if (out / "reference.jsonl").exists():
        for line in (out / "reference.jsonl").read_text().splitlines():
            r = json.loads(line)
            reference[Path(r["input"]).name] = r["status"]
    runs = {}  # engine -> list of {file: record}
    for engine in ENGINES:
        passes = []
        for rep in sorted((out / engine).glob("rep*.jsonl")):
            records = {}
            for line in rep.read_text().splitlines():
                if line.strip():
                    r = json.loads(line)
                    records[Path(r["input"]).name] = r
            passes.append(records)
        if passes:
            runs[engine] = passes
    return tasks, reference, runs


def wall(r: dict) -> float | None:
    for key in ("wall_seconds",):
        if r.get(key) is not None:
            return float(r[key])
    return None


def summarize(tasks, runs):
    """cell[engine][file] = dict(status, seconds, spread, unstable, verdicts)"""
    cell = defaultdict(dict)
    for engine, passes in runs.items():
        for _, f, _ in tasks:
            recs = [p.get(f) for p in passes]
            statuses = [r.get("status") if r else "missing" for r in recs]
            verdicts = {s for s in statuses if s in DECIDED}
            entry = {"statuses": statuses, "verdicts": verdicts, "records": [r for r in recs if r]}
            if len(verdicts) > 1:
                entry["status"] = "disagree"
            elif verdicts and all(s in DECIDED for s in statuses):
                times = [wall(r) for r in recs]
                entry["status"] = verdicts.pop()
                entry["seconds"] = statistics.median(times)
                entry["min"], entry["max"] = min(times), max(times)
            elif verdicts:
                entry["status"] = "unstable"
            else:
                # most informative failure: timeout > size_limit > error > skipped > missing
                order = ["timeout", "size_limit", "bound_limit", "error", "skipped", "missing"]
                entry["status"] = min(statuses, key=lambda s: order.index(s) if s in order else 2)
            cell[engine][f] = entry
    return cell


def replay(jar: Path, input_path: Path, witness: list[str], timeout: float) -> bool | None:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from witness_replay import replay as _replay
    return _replay(jar, input_path, witness, timeout)[0]


def witness_check(tasks, runs, jar: Path | None, timeout: float):
    """Return list of (engine, file, accepted) over all nonempty records with a witness."""
    paths = {f: ROOT / p for _, f, p in tasks}
    results = []
    cache = {}
    for engine, passes in runs.items():
        for records in passes:
            for f, r in records.items():
                if r.get("status") != "nonempty" or not r.get("witness"):
                    continue
                w = r["witness"]
                if isinstance(w, str):
                    w = json.loads(w.replace("'", '"'))
                if "witness_accepted" in r:
                    acc = r["witness_accepted"]
                elif jar is not None:
                    key = (f, tuple(w))
                    if key not in cache:
                        cache[key] = replay(jar, paths[f], w, timeout)
                    acc = cache[key]
                else:
                    continue
                results.append((engine, f, acc, len(w)))
    return results


def cactus_tex(cell, engines, timeout, vbs_times):
    lines = ["% Generated by scripts/analyze_routes.py -- do not edit by hand.",
             "\\begin{tikzpicture}",
             "\\begin{semilogyaxis}[width=\\linewidth, height=5.2cm, xmin=0, ymin=0.3, ymax=%g," % timeout,
             "  xlabel={instances decided}, ylabel={time limit (s)}, label style={font=\\scriptsize},",
             "  tick label style={font=\\scriptsize}, legend style={font=\\tiny, at={(0.02,0.98)}, anchor=north west,",
             "  draw=none, fill=none}, legend cell align=left, mark size=1pt, grid=major, grid style={gray!20}]"]
    def series(times, style, label):
        pts = " ".join(f"({i + 1},{t:.3f})" for i, t in enumerate(sorted(times)))
        return [f"\\addplot[{style}, thick] coordinates {{{pts}}};", f"\\addlegendentry{{{label} ({len(times)})}}"]
    lines += series(vbs_times, "black, dashed, no marks", "VBS")
    for e in engines:
        label, style = ENGINES[e]
        times = [c["seconds"] for c in cell[e].values() if "seconds" in c]
        lines += series(times, style, label)
    lines += ["\\end{semilogyaxis}", "\\end{tikzpicture}"]
    return "\n".join(lines) + "\n"


def scatter_tex(cell, tasks, x_engine, y_engine, timeout):
    """x = D+ABC, y = E+ABC; unsolved pairs drawn at 1.5 x timeout ('TO' line)."""
    to = timeout * 1.5
    def value(e, f):
        c = cell[e].get(f, {})
        return c["seconds"] if "seconds" in c else to
    pts_p, pts_n = [], []
    for _, f, _ in tasks:
        cx, cy = cell[x_engine].get(f, {}), cell[y_engine].get(f, {})
        if cx.get("status") == "missing" and cy.get("status") == "missing":
            continue
        if "seconds" not in cx and "seconds" not in cy:
            continue  # neither decided: uninformative point at (TO, TO)
        status = cx.get("status") if "seconds" in cx else cy.get("status")
        (pts_p if status == "empty" else pts_n).append(f"({value(x_engine, f):.3f},{value(y_engine, f):.3f})")
    xl, yl = ENGINES[x_engine][0], ENGINES[y_engine][0]
    return "\n".join([
        "% Generated by scripts/analyze_routes.py -- do not edit by hand.",
        "\\begin{tikzpicture}",
        f"\\begin{{loglogaxis}}[width=5.2cm, height=5.2cm, xmin=0.3, ymin=0.3, xmax={to * 1.3:g}, ymax={to * 1.3:g},",
        f"  xlabel={{{xl} (s)}}, ylabel={{{yl} (s)}}, label style={{font=\\scriptsize}}, tick label style={{font=\\scriptsize}},",
        "  legend style={font=\\tiny, at={(0.98,0.02)}, anchor=south east}, legend cell align=left]",
        f"\\addplot[only marks, mark=*, mark size=1.2pt, blue!70!black] coordinates {{{' '.join(pts_p)}}};",
        "\\addlegendentry{PROVED (empty)}",
        f"\\addplot[only marks, mark=x, mark size=1.8pt, red!70!black] coordinates {{{' '.join(pts_n)}}};",
        "\\addlegendentry{NOT PROVED}",
        f"\\addplot[gray, dashed, domain=0.3:{to * 1.3:g}] {{x}};",
        f"\\addplot[gray!60, densely dotted] coordinates {{(0.3,{to:g}) ({to * 1.3:g},{to:g})}};",
        f"\\addplot[gray!60, densely dotted] coordinates {{({to:g},0.3) ({to:g},{to * 1.3:g})}};",
        f"\\node[font=\\tiny, gray] at (axis cs:0.6,{to:g}) [above] {{TO}};",
        "\\end{loglogaxis}", "\\end{tikzpicture}"]) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--jar", type=Path, default=ROOT / "target/scala-3.5.1/brasp-verification.jar")
    ap.add_argument("--no-replay", action="store_true", help="do not replay unreplayed witnesses")
    ap.add_argument("--timeout", type=float, default=None, help="time limit (default: from machine.txt or 900)")
    ap.add_argument("--replay-timeout", type=float, default=120)
    args = ap.parse_args()
    out = args.out
    timeout = args.timeout
    if timeout is None:
        timeout = 900.0
        m = out / "machine.txt"
        if m.exists():
            for tok in m.read_text().split():
                if tok.startswith("TIMEOUT="):
                    timeout = float(tok.split("=")[1])

    tasks, reference, runs = load(out)
    engines = [e for e in ENGINES if e in runs]
    cell = summarize(tasks, runs)
    files = [f for _, f, _ in tasks]
    name = {f: t for t, f, _ in tasks}

    # --- per engine ------------------------------------------------------------
    decided = {e: {f for f in files if "seconds" in cell[e][f]} for e in engines}
    vbs = {}
    for f in files:
        best = min(((cell[e][f]["seconds"], e) for e in engines if f in decided[e]), default=None)
        if best:
            vbs[f] = best
    unique = {e: sorted(f for f in decided[e] if all(f not in decided[o] for o in engines if o != e))
              for e in engines}
    # --- agreement ---------------------------------------------------------------
    cross = []  # files where two engines decided with different verdicts
    for f in files:
        verdicts = {cell[e][f]["status"] for e in engines if f in decided[e]}
        if len(verdicts) > 1 or any(cell[e][f]["status"] == "disagree" for e in engines):
            cross.append(f)
    wrong_ref = [(e, f) for e in engines for f in decided[e]
                 if f in reference and reference[f] in DECIDED and cell[e][f]["status"] != reference[f]]
    unstable = [(e, f) for e in engines for f in files if cell[e][f]["status"] == "unstable"]
    pairs = sum(len(decided[e]) for e in engines)
    multi = [f for f in files if sum(f in decided[e] for e in engines) >= 2]
    # --- witnesses ---------------------------------------------------------------
    witnesses = witness_check(tasks, runs, None if args.no_replay else args.jar, args.replay_timeout)
    w_ok = sum(1 for *_, a, _ in [(w[0], w[1], w[2], w[3]) for w in witnesses] if a is True)
    w_bad = [(e, f) for e, f, a, _ in witnesses if a is False]
    w_unk = sum(1 for _, _, a, _ in witnesses if a is None)
    # --- timing spread -----------------------------------------------------------
    spreads = [(c["max"] - c["min"]) / c["seconds"] for e in engines for c in cell[e].values()
               if "seconds" in c and c["seconds"] >= 1 and len(c["statuses"]) > 1]
    n_passes = max(len(p) for p in runs.values())

    # --- write -------------------------------------------------------------------
    D, E = "direct-abc", "elim-abc"
    md = [f"# Route analysis: {out}", "",
          f"{len(files)} instances, {len(engines)} engines, {n_passes} pass(es), {timeout:g} s limit.", "",
          "| Engine | Decided | Unique | VBS wins | Median s (decided) |", "| --- | ---: | ---: | ---: | ---: |"]
    for e in engines:
        times = [cell[e][f]["seconds"] for f in decided[e]]
        wins = sum(1 for f, (_, b) in vbs.items() if b == e)
        md.append(f"| {ENGINES[e][0]} | {len(decided[e])} | {len(unique[e])} | {wins} | "
                  f"{statistics.median(times) if times else float('nan'):.2f} |")
    md.append(f"| VBS | {len(vbs)} | | | {statistics.median(t for t, _ in vbs.values()) if vbs else 0:.2f} |")
    md += ["", "## Decided by exactly one engine", ""]
    md += [f"- {ENGINES[e][0]}: {', '.join(name[f] for f in unique[e])}" for e in engines if unique[e]] or ["- none"]
    undecided = [name[f] for f in files if f not in vbs]
    md += ["", f"## Decided by no engine ({len(undecided)})", "", ", ".join(undecided) or "none"]
    md += ["", "## Soundness checks", "",
           f"- decided (instance, engine) pairs: {pairs}; instances decided by >= 2 engines: {len(multi)}",
           f"- instances with conflicting verdicts across engines or passes: {len(cross)} {[name[f] for f in cross]}",
           f"- decided pairs contradicting the reference verdict: {len(wrong_ref)} "
           f"{[(ENGINES[e][0], name[f]) for e, f in wrong_ref]}",
           f"- reference verdicts available for {sum(1 for f in files if reference.get(f) in DECIDED)} instances",
           f"- unstable pairs (decided in some passes only): {len(unstable)} "
           f"{[(ENGINES[e][0], name[f]) for e, f in unstable]}",
           f"- witnesses replayed: {len(witnesses)}; accepted {w_ok}, rejected {len(w_bad)} {w_bad}, "
           f"replay inconclusive {w_unk}"]
    if spreads:
        md += [f"- timing spread (max-min)/median over passes, decided pairs >= 1 s: "
               f"median {statistics.median(spreads):.1%}, max {max(spreads):.1%}"]
    if D in engines and E in engines:
        both = decided[D] & decided[E]
        faster_d = sum(1 for f in both if cell[D][f]["seconds"] < cell[E][f]["seconds"])
        ratios = sorted(cell[E][f]["seconds"] / cell[D][f]["seconds"] for f in both)
        md += ["", "## D+ABC vs E+ABC", "",
               f"- both decide {len(both)}; D faster on {faster_d}, E faster on {len(both) - faster_d}",
               f"- only D: {sorted(name[f] for f in decided[D] - decided[E])}",
               f"- only E: {sorted(name[f] for f in decided[E] - decided[D])}"]
        if ratios:
            md += [f"- speed-up E/D: median {statistics.median(ratios):.2f}, max {ratios[-1]:.1f}, "
                   f"min {ratios[0]:.2f}"]
    (out / "analysis.md").write_text("\n".join(md) + "\n")

    with (out / "per_instance.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["task", "file", "reference", *[ENGINES[e][0] for e in engines]])
        for t, f, _ in tasks:
            w.writerow([t, f, reference.get(f, ""), *[
                f"{cell[e][f]['seconds']:.3f}" if "seconds" in cell[e][f] else cell[e][f]["status"]
                for e in engines]])

    (out / "cactus.tex").write_text(cactus_tex(cell, engines, timeout, [t for t, _ in vbs.values()]))
    if D in engines and E in engines:
        (out / "scatter.tex").write_text(scatter_tex(cell, tasks, D, E, timeout))

    def mac(k, v):
        return f"\\newcommand{{\\Route{k}}}{{{v}}}"
    macros = ["% Generated by scripts/analyze_routes.py -- do not edit by hand.",
              mac("Instances", len(files)), mac("Passes", n_passes), mac("VBS", len(vbs)),
              mac("Pairs", f"{pairs:,}".replace(",", "{,}")), mac("MultiDecided", len(multi)),
              mac("Conflicts", len(cross)), mac("WrongRef", len(wrong_ref)),
              mac("Witnesses", len(witnesses)), mac("WitnessesOk", w_ok), mac("Undecided", len(undecided))]
    for e in engines:
        tag = "".join(ch for ch in ENGINES[e][0].title() if ch.isalpha())
        macros += [mac(f"Decided{tag}", len(decided[e])), mac(f"Unique{tag}", len(unique[e]))]
    (out / "macros.tex").write_text("\n".join(macros) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
