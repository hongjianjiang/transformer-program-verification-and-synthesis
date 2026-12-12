"""Replay a reported witness word against a 2LTL instance.

The translator's own `--word` evaluator re-scans the word at every nested past
operator and is exponential on deep formulas (a 201-letter dot-depth witness
did not finish in 150 s). We therefore translate the formula to B-RASP once
(`--brasp`) and evaluate with `brasp.synthesis.EvaluateWords`, which is
O(|P| n^2) per word, and fall back to `--word` only if the translation fails.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

_CACHE: dict[Path, Path | None] = {}
_TMP = Path(tempfile.mkdtemp(prefix="witness-replay-"))


def replay(jar: Path, input_path: Path, witness: list[str], timeout: float,
           heap: str = "4g") -> tuple[bool | None, str]:
    """Return (accepted, how): accepted is None if replay was inconclusive."""
    try:
        if input_path not in _CACHE:
            # The translator also saves examples/brasp/<stem>.brasp under its working
            # directory, so run it in _TMP to keep it from touching the repository.
            p = subprocess.run(["java", f"-Xmx{heap}", "-Xss512m", "-jar", str(Path(jar).resolve()),
                                str(Path(input_path).resolve()), "--brasp"],
                               capture_output=True, text=True, timeout=timeout, cwd=_TMP)
            prog = _TMP / (input_path.stem + ".brasp")
            ok = p.returncode == 0 and p.stdout.lstrip().startswith("alphabet")
            if ok:
                prog.write_text(p.stdout)
            _CACHE[input_path] = prog if ok else None
        prog = _CACHE[input_path]
        if prog is not None:
            words = _TMP / "word.txt"
            words.write_text(" ".join(witness) + "\n")
            p = subprocess.run(["java", f"-Xmx{heap}", "-Xss512m", "-cp", str(jar),
                                "brasp.synthesis.EvaluateWords", str(prog), str(words), "--tokens"],
                               capture_output=True, text=True, timeout=timeout)
            if p.returncode == 0 and p.stdout.strip() in ("true", "false"):
                return p.stdout.strip() == "true", "brasp evaluator"
        p = subprocess.run(["java", f"-Xmx{heap}", "-Xss512m", "-jar", str(jar), str(input_path), "--word",
                            " ".join(witness)], capture_output=True, text=True, timeout=timeout)
        if p.returncode == 0:
            return p.stdout.strip().endswith("true"), "reference evaluator"
        return None, "error: " + " ".join(p.stderr.strip().splitlines()[-1:])
    except subprocess.TimeoutExpired:
        return None, "timeout"
