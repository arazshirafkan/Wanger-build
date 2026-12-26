"""Inspectable arithmetic for quantity formulas.

Formulas are parsed to an AST and evaluated against an allow-list in Decimal; nothing is ever passed to
``eval``.
"""

import ast
import operator
import re
from collections.abc import Mapping
from decimal import Decimal, DecimalException, localcontext
from typing import Any

from .errors import Invalid

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_FUNCS: dict[str, Any] = {
    "min": min,
    "max": max,
    "abs": abs,
    "sqrt": lambda x: x.sqrt(),
    "ceil": lambda x: x.to_integral_value(rounding="ROUND_CEILING"),
    "floor": lambda x: x.to_integral_value(rounding="ROUND_FLOOR"),
    "round": lambda x, n=Decimal(0): x.quantize(Decimal(1).scaleb(-int(n)), rounding="ROUND_HALF_UP"),
}
PI = Decimal("3.1415926535897932384626433833")
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
MAX_LENGTH = 500


def parse(formula: str) -> ast.expr:
    if len(formula) > MAX_LENGTH:
        raise Invalid(f"Formula is longer than {MAX_LENGTH} characters")
    try:
        tree = ast.parse(formula.strip().replace("^", "**"), mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise Invalid("Formula could not be read. Use numbers, names, + - * / ^ and parentheses.") from None
    _check(tree)
    return tree


def _check(node: ast.AST) -> None:
    ok = False
    match node:
        case ast.BinOp(op=ast.Pow(), right=ast.Constant(value=int() as p)) if 0 <= p <= 6:
            ok = True
        case ast.BinOp(op=op) if type(op) in _BIN:
            ok = True
        case ast.UnaryOp(op=ast.USub() | ast.UAdd()):
            ok = True
        case ast.Call(func=ast.Name(id=name), keywords=[]) if name in _FUNCS and node.args:
            for arg in node.args:
                _check(arg)
            return
        case ast.Constant(value=bool() | complex()):
            ok = False
        case ast.Constant(value=int() | float()):
            ok = True
        case ast.Name():
            ok = True
    if not ok:
        raise Invalid("Formula uses something that is not allowed. Use + - * / ^ (up to 6), min, max, abs, "
                      "sqrt, ceil, floor and round.")
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.expr):
            _check(child)


def variables(formula: str) -> list[str]:
    tree = parse(formula)
    calls = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and id(n) not in calls} - {"pi"})


def evaluate(formula: str, values: Mapping[str, Decimal]) -> Decimal:
    tree = parse(formula)
    source = formula.strip().replace("^", "**")

    def run(node: ast.AST) -> Decimal:
        match node:
            case ast.Constant():
                # Re-read the literal from source text so 0.1 never passes through binary floating point.
                return Decimal((ast.get_source_segment(source, node) or "0").replace("_", ""))
            case ast.Name(id="pi"):
                return PI
            case ast.Name(id=name):
                if name not in values:
                    raise Invalid(f"Formula needs a value for {name!r}")
                return Decimal(values[name])
            case ast.UnaryOp(op=op, operand=operand):
                return -run(operand) if isinstance(op, ast.USub) else run(operand)
            case ast.BinOp(op=ast.Pow(), left=left, right=ast.Constant(value=int() as p)):
                return run(left) ** p
            case ast.BinOp(op=op, left=left, right=right):
                return _BIN[type(op)](run(left), run(right))
            case ast.Call(func=ast.Name(id=name), args=args):
                return _FUNCS[name](*(run(a) for a in args))
        raise Invalid("Formula uses something that is not allowed")

    try:
        with localcontext() as ctx:
            ctx.prec = 34
            result = run(tree)
    except (DecimalException, ZeroDivisionError, OverflowError, TypeError, ValueError):
        raise Invalid("Formula has no numeric result for these values (check division by zero)") from None
    if not result.is_finite():
        raise Invalid("Formula has no finite result for these values")
    return result
