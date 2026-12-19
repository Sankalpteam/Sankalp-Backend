"""The calculator: a sum, worked out without running any code.

It belongs with the tools every user has, beside web research and the code sandbox.
"""

from __future__ import annotations

import ast
import operator


MAX_CALCULATOR_ABS_VALUE = 10**100

MAX_CALCULATOR_EXPONENT = 1000


def _bounded_number(value: int | float) -> int | float:
    if abs(value) > MAX_CALCULATOR_ABS_VALUE:
        raise ValueError("calculator result is too large")
    return value


def calculate(expression: str) -> str:
    text = str(expression or "").strip()
    if not text:
        raise ValueError(
            "There is no expression to calculate. Give me the sum itself, for example 12*(3+4)."
        )
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        # ast.parse's own message is "invalid syntax (<unknown>, line 0)", which reached the user.
        raise ValueError(
            f"{text!r} is not a sum I can calculate. Use numbers and + - * / % only, "
            "for example 12*(3+4)."
        ) from None
    allowed = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Mod: operator.mod,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
    }

    def walk(node: ast.AST):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return _bounded_number(node.value)
        if isinstance(node, ast.UnaryOp) and type(node.op) in allowed:
            return _bounded_number(allowed[type(node.op)](walk(node.operand)))
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow):
                left = walk(node.left)
                exponent = walk(node.right)
                if abs(exponent) > MAX_CALCULATOR_EXPONENT or int(exponent) != exponent:
                    raise ValueError("calculator exponent is too large")
                return _bounded_number(operator.pow(left, exponent))
            if type(node.op) in allowed:
                return _bounded_number(allowed[type(node.op)](walk(node.left), walk(node.right)))
        raise ValueError("Only numeric arithmetic is allowed")

    result = walk(tree.body)

    # 0.1 + 0.2 came back as 0.30000000000000004, because that is what a float is. It is
    # correct and it reads as broken. Twelve significant digits is past the point where the
    # arithmetic is meaningful and well short of the noise.
    if isinstance(result, float):
        if result.is_integer():
            return str(int(result))
        return f"{result:.12g}"

    return str(result)
