"""Safe evaluation of arithmetic expressions written by the LLM.

Principle: *the LLM reasons, Python computes*.  The architect agent (A3)
writes each derived requirement as an expression, for example
``20*log10(2**(N_bits+1)/beta)``; this module evaluates it with the known
parameters.  The arithmetic is therefore exact and reproducible, and the
expression itself documents where the number comes from.

Only numbers, parameter names, + - * / ** %, parentheses, comparisons and a
whitelist of math functions are accepted (checked on the AST); anything else
(attribute access, calls to other functions, indexing, lambdas) is refused,
so a model cannot run arbitrary code through an expression.
"""
from __future__ import annotations

import ast
import math
import operator as op

_FUNCS = {
    "log10": math.log10, "log": math.log, "log2": math.log2, "ln": math.log, "exp": math.exp,
    "sqrt": math.sqrt, "pi": math.pi, "e": math.e, "abs": abs, "min": min, "max": max,
    "ceil": math.ceil, "floor": math.floor, "atan": math.atan, "tan": math.tan,
    "degrees": math.degrees, "radians": math.radians,
}
_BIN = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
        ast.Pow: op.pow, ast.Mod: op.mod}
_UNARY = {ast.UAdd: op.pos, ast.USub: op.neg}


class ExprError(ValueError):
    pass


def evaluate(expr: str | float | int | None, variables: dict) -> float | None:
    """Evaluate ``expr`` with ``variables``; numbers pass through, None stays None."""
    if expr is None:
        return None
    if isinstance(expr, (int, float)):
        return float(expr)
    try:
        tree = ast.parse(str(expr).strip(), mode="eval")
    except SyntaxError as e:
        raise ExprError(f"syntax error in '{expr}': {e.msg}") from e
    return float(_eval(tree.body, variables, str(expr)))


def _eval(node, env, src):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        if node.id in _FUNCS and not callable(_FUNCS[node.id]):
            return _FUNCS[node.id]
        raise ExprError(f"unknown name '{node.id}' in '{src}' (known: {sorted(env)[:30]})")
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        left, right = _eval(node.left, env, src), _eval(node.right, env, src)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ExprError(f"exponent too large in '{src}'")
        return _BIN[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand, env, src))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and callable(_FUNCS.get(node.func.id)):
        if node.keywords:
            raise ExprError(f"keyword arguments are not allowed in '{src}'")
        return _FUNCS[node.func.id](*[_eval(a, env, src) for a in node.args])
    raise ExprError(f"construct '{type(node).__name__}' is not allowed in '{src}'")
