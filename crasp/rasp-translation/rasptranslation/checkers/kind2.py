import subprocess
import xml.etree.ElementTree as ET

from dataclasses import dataclass
from enum import Enum

from rasptranslation.lustre.ast_nodes import Program
from rasptranslation.lustre.printer import print_lustre

from typing import List, Optional


@dataclass
class Kind2Config:
    executable : str = "kind2"
    # Seconds; None leaves Kind2 without a time limit.
    timeout : Optional[float] = None

    @staticmethod
    def load(toml) -> 'Kind2Config':
        """Load from a toml file from tomllib.load"""
        timeout = toml.get("kind2_timeout")
        return Kind2Config(
            executable = toml["kind2_executable"],
            timeout = float(timeout) if timeout is not None else None,
        )


class Kind2Status(Enum):
    """Kind2's verdict on the property. Only VALID is a proof."""
    VALID = "valid"
    FALSIFIABLE = "falsifiable"
    UNKNOWN = "unknown"


@dataclass
class Kind2Result:
    status : Kind2Status = Kind2Status.UNKNOWN
    counter_example : Optional[List[int]] = None
    # Why the result is UNKNOWN (timeout, crash, unparsable output, ...).
    reason : str = ""


def _parse_value_text(s: str):
    s = s.strip().lower()
    if s == "true":
        return True
    if s == "false":
        return False
    return int(s)


def property_status(root) -> Kind2Status:
    """Classify Kind2 XML output.

    A missing counterexample is NOT a proof: Kind2 omits counterexamples on
    timeouts, incomplete induction and unknown answers. The result is VALID
    only when every (non-candidate) property is explicitly answered valid."""
    properties = [
        p for p in root.findall(".//Property")
        if p.get("isCandidate") != "true"
    ]
    answers = [(p.findtext("Answer") or "").strip().lower() for p in properties]
    if "falsifiable" in answers:
        return Kind2Status.FALSIFIABLE
    if answers and all(a == "valid" for a in answers):
        return Kind2Status.VALID
    return Kind2Status.UNKNOWN


def bounded_depth(root) -> Optional[int]:
    """Smallest <TrueFor> over undecided properties: Kind2's BMC found no
    counterexample in that many instants, so no word shorter than it (the
    end-of-stream marker takes one instant) is a counterexample. Bounded
    evidence only, never a proof. None when Kind2 reports no depth."""
    depths = []
    for p in root.findall(".//Property"):
        if p.get("isCandidate") == "true":
            continue
        if (p.findtext("Answer") or "").strip().lower() == "valid":
            continue
        true_for = (p.findtext("TrueFor") or "").strip()
        if not true_for.isdigit():
            return None
        depths.append(int(true_for))
    return min(depths) if depths else None


def get_counter_example(root, cex_node: str, cex_stream: str):
    """Return the stream trace from the FIRST CounterExample (if any).
    If there is no CounterExample, or stream not present, return None."""
    cex_root = root.find(".//CounterExample")
    if cex_root is None:
        return None

    stream_elem = cex_root.find(
        f"./Node[@name='{cex_node}']/Stream[@name='{cex_stream}']"
    )
    if stream_elem is None:
        return None

    items = []
    for v in stream_elem.findall("./Value"):
        inst = v.get("instant")
        if inst is None or v.text is None:
            continue
        items.append((int(inst), _parse_value_text(v.text)))

    items.sort(key=lambda t: t[0])
    return [val for _, val in items]


def interpret(stdout: str, cex_node: str, cex_stream: str) -> Kind2Result:
    """Turn Kind2's XML output into a result, never inferring VALID."""
    try:
        root = ET.fromstring(stdout)
    except ET.ParseError as error:
        return Kind2Result(reason=f"unparsable Kind2 output: {error}")
    status = property_status(root)
    if status is Kind2Status.FALSIFIABLE:
        cex = get_counter_example(root, cex_node, cex_stream)
        if cex is None:
            return Kind2Result(reason="property falsifiable but no counterexample "
                               f"stream {cex_node}.{cex_stream} in Kind2 output")
        return Kind2Result(status, cex)
    if status is Kind2Status.VALID:
        return Kind2Result(status)
    depth = bounded_depth(root)
    bound = f"; no counterexample on words of length < {depth}" if depth else ""
    return Kind2Result(reason="Kind2 did not decide the property "
                       f"(timeout, incomplete induction or unknown answer){bound}")


class Kind2:
    def __init__(self, config : Kind2Config):
        self.config = config

    def _invoke(self, lustre: Program) -> subprocess.CompletedProcess:
        command = [self.config.executable, "-xml"]
        limit = None
        if self.config.timeout is not None:
            command += ["--timeout", str(self.config.timeout)]
            limit = self.config.timeout + 10
        return subprocess.run(
            command,
            input = print_lustre(lustre),
            capture_output = True,
            encoding = "utf8",
            timeout = limit,
        )

    def get_stream(self, lustre: Program, cex_node: str, stream_name: str):
        kind_run = self._invoke(lustre)
        return get_counter_example(ET.fromstring(kind_run.stdout), cex_node, stream_name)

    def run(
        self,
        lustre : Program,
        cex_node : str,
        cex_stream : str,
    ) -> Kind2Result:
        """Run Kind2
        Expected that there is only one check command in the program, so
        counter examples / results can be identified.
        :param lustre: the input Lustre
        :param cex_node: look for counter examples in this node
        :param cex_stream: the variable name that constitutes the
        counter example"""
        try:
            kind_run = self._invoke(lustre)
        except subprocess.TimeoutExpired:
            return Kind2Result(reason=f"Kind2 exceeded {self.config.timeout}s")
        return interpret(kind_run.stdout, cex_node, cex_stream)
