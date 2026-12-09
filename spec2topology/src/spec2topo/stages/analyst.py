"""Stage A2 - Specification analyst: Markdown spec -> IR (intermediate representation).

The IR is the contract between all later agents: they read the IR, never the
ambiguous prose.  It is also the first human gate: run with
``--stop-after ir``, review/edit ``ir.json``, then resume with ``--from-ir``.
"""
from __future__ import annotations

from .. import prompts
from . import IDENT, Context, ask_json, with_knowledge


def validate_ir(ir: dict) -> list[str]:
    errs = []
    if not IDENT.match(str(ir.get("name", ""))):
        errs.append("'name' must be a snake_case identifier")
    tech = ir.get("technology") or {}
    if not isinstance(tech.get("vdd"), (int, float)):
        errs.append("technology.vdd must be a number (volts)")
    params = ir.get("parameters")
    if not isinstance(params, list):
        errs.append("'parameters' must be a list")
        params = []
    seen = set()
    for p in params:
        n = str(p.get("name", ""))
        if not IDENT.match(n):
            errs.append(f"parameter name '{n}' is not an identifier")
        if not isinstance(p.get("value"), (int, float)) or isinstance(p.get("value"), bool):
            errs.append(f"parameter '{n}' must have a numeric value")
        if n in seen:
            errs.append(f"duplicate parameter '{n}'")
        seen.add(n)
    targets = ir.get("targets")
    if not isinstance(targets, list) or not targets:
        errs.append("'targets' must be a non-empty list")
        targets = []
    for t in targets:
        n = str(t.get("name", ""))
        if not IDENT.match(n):
            errs.append(f"target name '{n}' is not an identifier")
        lo, hi = t.get("min"), t.get("max")
        if not any(isinstance(v, (int, float)) for v in (lo, hi)):
            errs.append(f"target '{n}' needs a numeric min and/or max")
        if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and lo > hi:
            errs.append(f"target '{n}': min > max")
    return errs


def normalise(ir: dict) -> dict:
    for k in ("interfaces", "given", "out_of_scope", "assumptions", "open_questions"):
        ir.setdefault(k, [])
    ir["technology"].setdefault("process", "generic")
    ir["technology"].setdefault("vss", 0.0)
    return ir


def run(ctx: Context, spec_text: str) -> dict:
    system = with_knowledge(ctx, "A2_analyst", prompts.ANALYST,
                            "specification requirements targets analog " + spec_text[:400], k=3, max_chars=2000)
    ir = ask_json(ctx, "analyst", system, f"SPECIFICATION:\n<<<\n{spec_text.strip()}\n>>>", validate_ir)
    return normalise(ir)
