
from copy import deepcopy
from dataclasses import dataclass, field

from typing import List

from rasptranslation.checkers.kind2 import Kind2, Kind2Config, Kind2Status
from rasptranslation.lustre.ast_nodes import (
    BinaryOp,
    BinaryOperator,
    ContractVar,
    IntLiteral,
    LustreType,
    Not,
    Pre,
    Program,
    Require,
    Variable,
)
from rasptranslation.lustre.transformers import list_to_expression
from rasptranslation.translation.properties_translators import LustreProperty

COUNTER_EXAMPLE_VAR_FMT = "__CEX_{number}"
IS_COUNTER_EXAMPLE_VAR_FMT = "__IS_CEX_{number}"

@dataclass
class CheckOutcome:
    """Result of checking a property with Kind2.
    :param status: VALID (proved), FALSIFIABLE (counter_examples non-empty) or
        UNKNOWN (Kind2 did not decide; never a proof)
    :param counter_examples: decoded input streams, at most the number asked for
    :param reason: why the outcome is UNKNOWN"""
    status : Kind2Status
    counter_examples : List[List[int]] = field(default_factory=list)
    reason : str = ""


def check_kind2(
    config : Kind2Config,
    prop : LustreProperty,
    num_counter_examples : int = 1,
) -> CheckOutcome:
    """Check prop, collecting up to num_counter_examples counter examples.

    The property is reported VALID only when Kind2 explicitly proves it. A run
    that ends without a counter example for any other reason (timeout,
    incomplete induction, a crash) is UNKNOWN, not a proof. Once at least one
    counter example is found the outcome is FALSIFIABLE, whatever later runs
    (searching for further, blocked counter examples) return."""
    kind2 = Kind2(config)
    lustre = prop.lustre
    found : List[List[int]] = []

    for iter_num in range(num_counter_examples):
        result = kind2.run(lustre, prop.check_node, prop.input_var)
        if result.status is not Kind2Status.FALSIFIABLE:
            if not found:
                return CheckOutcome(result.status, [], result.reason)
            break
        found.append(result.counter_example)
        if iter_num < num_counter_examples - 1:
            if iter_num == 0:
                lustre = deepcopy(lustre)
            block_counter_example(
                lustre,
                prop.check_node,
                prop.input_var,
                result.counter_example,
                iter_num,
                prop.eos,
                prop.eternity,
            )
    return CheckOutcome(Kind2Status.FALSIFIABLE, found)

def block_counter_example(
    lustre : Program,
    check_node : str,
    input_var : str,
    counter_example : List[int],
    counter_example_number : int,
    eos : int,
    eternity : int,
):
    """Block the given counter example by modifying lustre
    Adds a contract to the check_node over input_var that it is not the counter
    example. TODO: must require eos/eternity ended else just eliminating
    prefixes."""
    try:
        node = next(n for n in lustre.nodes if n.name == check_node)

        cex_var = COUNTER_EXAMPLE_VAR_FMT.format(
            number = counter_example_number,
        )
        cex_var_eq = list_to_expression(counter_example, eos, eternity)
        node.contracts.append(ContractVar(cex_var, LustreType.INT, cex_var_eq))

        is_cex_var = IS_COUNTER_EXAMPLE_VAR_FMT.format(
            number = counter_example_number,
        )
        is_cex_now = BinaryOp(
            BinaryOperator.EQ,
            Variable(input_var),
            Variable(cex_var),
        )
        is_cex_eq = BinaryOp(
            BinaryOperator.ARROW,
            is_cex_now,
            BinaryOp(
                BinaryOperator.AND,
                is_cex_now,
                Pre(Variable(is_cex_var)),
            ),
        )
        node.contracts.append(
            ContractVar(is_cex_var, LustreType.BOOL, is_cex_eq),
        )

        is_eos = BinaryOp(
            BinaryOperator.EQ,
            Variable(input_var),
            IntLiteral(eos),
        )

        # check is not eos yet, or if it is, we don't have an existing cex
        node.contracts.append(
            Require(
                BinaryOp(
                    BinaryOperator.OR,
                    Not(is_eos),
                    Not(Variable(is_cex_var)),
                ),
            ),
        )
    except StopIteration:
        raise ValueError(f"Cannot find {check_node} in lustre program.")

