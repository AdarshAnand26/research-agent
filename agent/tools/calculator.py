"""Safe AST-based arithmetic calculator tool (never uses eval or exec)."""

from __future__ import annotations

import ast
import operator
from typing import Any

from agent.config import MAX_ABS_EXPONENT, MAX_EXPR_LENGTH
from agent.tools.base import fail, ok, trigger_simulated_failure_if_armed

_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_ast(node):
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body)

    if isinstance(node, ast.Constant):
        # bool subclasses int in Python; reject booleans explicitly.
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError(f"Unsupported literal type: {type(node.value).__name__}")
        return node.value

    if isinstance(node, ast.UnaryOp):
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
        return op_fn(_eval_ast(node.operand))

    if isinstance(node, ast.BinOp):
        op_fn = _BINARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
        left = _eval_ast(node.left)
        right = _eval_ast(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_ABS_EXPONENT:
            raise ValueError(f"Exponent magnitude exceeds safe limit ({MAX_ABS_EXPONENT}).")
        return op_fn(left, right)

    raise ValueError(f"Disallowed AST construct: {type(node).__name__}")


def calculate(expression: str) -> dict[str, Any]:
    """Evaluate a pure arithmetic expression safely using Python's ast module."""
    try:
        trigger_simulated_failure_if_armed("calculate")

        if not isinstance(expression, str) or not expression.strip():
            return fail("Expression must be a non-empty string.", retryable=False)

        expr = expression.strip()
        if len(expr) > MAX_EXPR_LENGTH:
            return fail(f"Expression exceeds maximum length ({MAX_EXPR_LENGTH}).", retryable=False)

        value = _eval_ast(ast.parse(expr, mode="eval"))
        if isinstance(value, float):
            value = round(value, 6)
        return ok({"expression": expr, "result": value})
    except TimeoutError as exc:
        return fail(str(exc), retryable=True)
    except ZeroDivisionError:
        return fail("Division by zero is not allowed.", retryable=False)
    except (SyntaxError, ValueError, TypeError, OverflowError) as exc:
        return fail(f"Invalid arithmetic expression: {exc}", retryable=False)
    except Exception as exc:
        return fail(f"Calculator error: {type(exc).__name__}: {exc}", retryable=False)
