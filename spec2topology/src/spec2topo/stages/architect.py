"""Stage A3 - System architect: IR -> analog blocks with *derived* numeric requirements.

The architect turns system targets (e.g. "residue gain error < 1/2 LSB at
10 bits") into block targets (e.g. "OTA DC gain >= 72 dB").  The LLM writes
the reasoning as expressions; ``safeeval`` computes the numbers.  This
separates what LLMs are good at (choosing the right formula) from what they
are bad at (arithmetic).

Output: ``architecture.json`` with, for every block target, both the
expression (``min_expr``/``max_expr``) and its evaluated value (``min``/``max``).
"""
from __future__ import annotations

import copy

from .. import prompts
from ..safeeval import ExprError, evaluate
from . import IDENT, Context, ask_json, compact, with_knowledge


def base_env(ir: dict) -> dict:
    env = {p["name"]: float(p["value"]) for p in ir.get("parameters", [])}
    tech = ir.get("technology", {})
    env.setdefault("vdd", float(tech.get("vdd", 0)))
    env.setdefault("vss", float(tech.get("vss", 0)))
    return env


def evaluate_architecture(ir: dict, arch: dict) -> tuple[dict, list[str]]:
    """Evaluate every expression; return (architecture with numbers, errors)."""
    errs: list[str] = []
    out = copy.deepcopy(arch)
    env = base_env(ir)
    derived = {}
    for d in out.get("derived_parameters", []) or []:
        n = str(d.get("name", ""))
        if not IDENT.match(n):
            errs.append(f"derived parameter name '{n}' is not an identifier")
            continue
        try:
            v = evaluate(d.get("expr"), env)
            d["value"] = v
            env[n] = derived[n] = v
        except (ExprError, ZeroDivisionError, OverflowError, ValueError, TypeError) as e:
            errs.append(f"derived parameter '{n}': {e}")
    blocks = out.get("blocks") or []
    if not blocks:
        errs.append("'blocks' must be a non-empty list")
    names = set()
    for b in blocks:
        bn = str(b.get("name", ""))
        if not IDENT.match(bn):
            errs.append(f"block name '{bn}' is not an identifier")
        if bn in names:
            errs.append(f"duplicate block '{bn}'")
        names.add(bn)
        pins = b.get("pins") or []
        if not pins or not all(IDENT.match(str(p)) for p in pins):
            errs.append(f"block '{bn}': 'pins' must be a non-empty list of identifiers")
        if not b.get("targets"):
            errs.append(f"block '{bn}': no targets")
        for t in b.get("targets", []):
            tn = str(t.get("name", ""))
            if not IDENT.match(tn):
                errs.append(f"block '{bn}': target name '{tn}' is not an identifier")
            try:
                t["min"] = evaluate(t.get("min_expr"), env)
                t["max"] = evaluate(t.get("max_expr"), env)
            except (ExprError, ZeroDivisionError, OverflowError, ValueError, TypeError) as e:
                errs.append(f"block '{bn}' target '{tn}': {e}")
                continue
            if t["min"] is None and t["max"] is None:
                errs.append(f"block '{bn}' target '{tn}': needs min_expr and/or max_expr")
            elif t["min"] is not None and t["max"] is not None and t["min"] > t["max"]:
                errs.append(f"block '{bn}' target '{tn}': min > max after evaluation")
    # traceability: every system target is served by existing block targets
    refs = {f"{b.get('name')}.{t.get('name')}" for b in blocks for t in b.get("targets", [])}
    traced = {}
    for tr in out.get("traceability", []) or []:
        traced[tr.get("top_target")] = tr.get("served_by", [])
        for r in tr.get("served_by", []):
            if r not in refs:
                errs.append(f"traceability: '{r}' is not an existing <block>.<target>")
    for t in ir.get("targets", []):
        if not traced.get(t["name"]):
            errs.append(f"traceability: system target '{t['name']}' is not served by any block target")
    out["_environment"] = {k: env[k] for k in sorted(env)}
    return out, errs


def run(ctx: Context, ir: dict, feedback: str | None = None, previous: dict | None = None) -> dict:
    query = " ".join([ir.get("summary", ""), "budget partition"] + [t["name"] for t in ir.get("targets", [])])
    system = with_knowledge(ctx, "A3_architect", prompts.ARCHITECT, query, k=4, max_chars=3000)
    prompt = f"IR:\n{compact(ir)}"
    if feedback and previous:
        prompt += (f"\n\nYOUR PREVIOUS ARCHITECTURE:\n{compact({k: v for k, v in previous.items() if not k.startswith('_')})}"
                   f"\n\n{prompts.REPAIR_ARCHITECTURE.format(table=feedback)}")
    result = {}

    def validate(arch):
        ev, errs = evaluate_architecture(ir, arch)
        result["evaluated"] = ev
        return errs

    ask_json(ctx, "architect", system, prompt, validate, max_output_tokens=7000)
    return result["evaluated"]
