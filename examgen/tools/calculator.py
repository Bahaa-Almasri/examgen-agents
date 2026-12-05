"""Evaluate arithmetic expressions for the exam author and reviewer."""

from __future__ import annotations

import ast
import math
import operator
from typing import Annotated

from langchain_core.tools import BaseTool, tool
from pydantic import Field

from examgen.tools.base import CalcResult, TOOL_CALCULATE, to_tool_json

#: Functions the expression may call (names from ``math`` plus four builtins).
ALLOWED_FUNCTIONS = ("sqrt", "exp", "log", "log10", "log2", "sin", "cos", "tan", "asin", "acos", "atan",
                     "floor", "ceil", "factorial", "comb", "perm", "gcd", "abs", "round", "min", "max")
#: Constants the expression may use.
ALLOWED_CONSTANTS = ("pi", "e", "tau")
MAX_EXPONENT = 100            # |b| in a ** b
MAX_MAGNITUDE = 1e15          # |value| of every intermediate and final result
MAX_FACTORIAL = 100           # largest n for factorial, comb and perm

_BINARY_OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_CONSTANTS = {name: getattr(math, name) for name in ALLOWED_CONSTANTS}


def _safe_round(number: int | float, digits: int | None = None) -> int | float:
    # Integer rounding can compute a power of ten based on the requested precision.
    if type(number) is int and type(digits) is int and digits < -len(str(int(MAX_MAGNITUDE))):
        return 0
    return round(number, digits)


_FUNCTIONS = {
    name: getattr(math, name) for name in ALLOWED_FUNCTIONS if name not in {"abs", "round", "min", "max"}
}
_FUNCTIONS.update(abs=abs, round=_safe_round, min=min, max=max)
_COMBINATORIAL = {"factorial", "comb", "perm"}


class _CalculationError(ValueError):
    """A calculator error safe to return in a tool response."""


def _bounded(value: object) -> int | float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise _CalculationError("Only real numbers are allowed.")
    if abs(value) > MAX_MAGNITUDE or not math.isfinite(value):
        raise _CalculationError(f"Values must be finite and at most {MAX_MAGNITUDE:g} in magnitude.")
    return value


def _arithmetic(node: ast.expr) -> int | float:
    if isinstance(node, ast.Constant):
        return _bounded(node.value)
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        return _bounded(_UNARY_OPERATORS[type(node.op)](_arithmetic(node.operand)))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left, right = _arithmetic(node.left), _arithmetic(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise _CalculationError(f"Exponents must be between {-MAX_EXPONENT} and {MAX_EXPONENT}.")
        return _bounded(_BINARY_OPERATORS[type(node.op)](left, right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        name = node.func.id
        if name in _FUNCTIONS:
            arguments = [_arithmetic(argument) for argument in node.args]
            if name in _COMBINATORIAL and any(value > MAX_FACTORIAL for value in arguments):
                raise _CalculationError(f"Arguments to {name} must be at most {MAX_FACTORIAL}.")
            return _bounded(_FUNCTIONS[name](*arguments))
    raise _CalculationError("The expression contains unsupported arithmetic syntax.")


def make_calculate() -> BaseTool:
    """Build the calculator tool with a length-validated expression argument."""

    @tool(TOOL_CALCULATE)
    def calculate(expression: Annotated[str, Field(min_length=1, max_length=200)]) -> str:
        """Calculate a real number using arithmetic, standard math functions, or pi, e and tau."""
        try:
            tree = ast.parse(expression.strip(), mode="eval")
            value = _arithmetic(tree.body)
        except SyntaxError:
            error = "Enter a valid arithmetic expression."
        except _CalculationError as exc:
            error = str(exc)
        except ZeroDivisionError:
            error = "Division by zero is undefined."
        except (ArithmeticError, TypeError, ValueError):
            error = "The arguments are outside the operation's supported domain."
        else:
            return to_tool_json(CalcResult(expression=expression, result=round(value, 10)))
        return to_tool_json(CalcResult(expression=expression, error=error))

    return calculate
