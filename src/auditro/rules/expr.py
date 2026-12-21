"""Pure safe Decimal arithmetic evaluator using Python AST (never eval)."""
from __future__ import annotations

import ast
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from auditro.core.exceptions import GateError


def eval_decimal_expr(expr: str, context: dict[str, Decimal]) -> Decimal:
    """Safely evaluate a whitelisted Decimal arithmetic expression."""
    tree = ast.parse(expr, mode="eval")
    return _eval_node(tree.body, context)


def _eval_node(node: ast.AST, context: dict[str, Decimal]) -> Decimal:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, str)):
        return Decimal(str(node.value))
    if isinstance(node, ast.Name):
        if node.id not in context:
            raise GateError(f"Unknown arithmetic field {node.id!r}.", code="RULE_EXPR_ERROR")
        return context[node.id]
    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, context)
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.UAdd):
            return +operand
        raise GateError("Unsupported unary operator.", code="RULE_EXPR_ERROR")
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, context)
        right = _eval_node(node.right, context)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            if right == 0:
                raise GateError("Division by zero in rule expression.", code="RULE_EXPR_ERROR")
            return left / right
        raise GateError("Unsupported binary operator.", code="RULE_EXPR_ERROR")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "round":
        if not 1 <= len(node.args) <= 2:
            raise GateError("round() expects 1 or 2 arguments.", code="RULE_EXPR_ERROR")
        val = _eval_node(node.args[0], context)
        places = int(_eval_node(node.args[1], context)) if len(node.args) == 2 else 2
        step = Decimal("1").scaleb(-places)
        return val.quantize(step, rounding=ROUND_HALF_UP)
    raise GateError(f"Disallowed AST node {type(node).__name__} in arithmetic expression.")


def lookup_param(params: dict[str, Any], dotted_key: str) -> Any:
    """Resolve a dotted key inside a nested parameters dictionary."""
    cur: Any = params
    for part in dotted_key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def resolve_ref(
    ref: str,
    *,
    submission: Any,
    client: Any,
    params: dict[str, Any],
    row_obj: Any = None,
) -> Any:
    """Resolve dotted field reference against submission, row, client, or params."""
    if ref.startswith("param."):
        return lookup_param(params, ref[6:])
    if ref.startswith("client."):
        return _walk_attr(client, ref[7:])
    if ref.startswith("header."):
        return _walk_attr(submission.header, ref[7:])
    if row_obj is not None and not ref.startswith(("submission.", "lines.")):
        return _walk_attr(row_obj, ref)
    return _walk_attr(submission, ref)


def _walk_attr(obj: Any, dotted: str) -> Any:
    cur: Any = obj
    for part in dotted.split("."):
        if cur is None:
            return None
        cur = cur.get(part) if isinstance(cur, dict) else getattr(cur, part, None)
    return cur
