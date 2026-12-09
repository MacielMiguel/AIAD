"""Stage A4 - Reference (golden) model: executable behavioral model + test vectors.

Two uses:
1. Oracle for the downstream verification of every block (``vectors.json``).
2. Paper-feasibility check: ``predicted_metrics`` recomputes every SYSTEM
   target from the worst-case BLOCK budgets of A3.  If a system target is
   missed on paper, no sizing will fix it: the budgets go back to A3.

The generated code runs in a separate isolated process (see ``sandbox.py``).
"""
from __future__ import annotations

from .. import prompts
from ..sandbox import run_reference_model
from ..textutil import pick_code
from . import Context, StageError, call, compact, with_knowledge

MIN_VECTORS = 8


def _arch_summary(arch: dict) -> dict:
    return {"environment": arch.get("_environment", {}),
            "blocks": [{"name": b["name"], "role": b.get("role", ""),
                        "targets": [{k: t.get(k) for k in ("name", "min", "max", "unit")} for t in b["targets"]]}
                       for b in arch["blocks"]]}


def feasibility_table(ir: dict, predicted: dict) -> tuple[bool, list[dict]]:
    rows, ok_all = [], True
    for t in ir["targets"]:
        v = predicted.get(t["name"])
        lo, hi = t.get("min"), t.get("max")
        ok = v is not None and (lo is None or v >= lo) and (hi is None or v <= hi)
        ok_all &= ok
        rows.append({"name": t["name"], "predicted": v, "min": lo, "max": hi, "unit": t.get("unit", ""), "ok": ok})
    return ok_all, rows


def table_text(rows: list[dict]) -> str:
    return "\n".join(f"{r['name']}: predicted={r['predicted']} target=[{r['min']}, {r['max']}] {r['unit']} "
                     f"{'OK' if r['ok'] else 'FAIL'}" for r in rows)


def run(ctx: Context, ir: dict, arch: dict) -> dict:
    query = " ".join([ir.get("summary", ""), "behavioral model reference"] + [b["name"] for b in arch["blocks"]])
    system = with_knowledge(ctx, "A4_reference", prompts.REFERENCE, query, k=3, max_chars=2200)
    prompt = f"IR:\n{compact(ir)}\n\nARCHITECTURE (evaluated budgets):\n{compact(_arch_summary(arch))}"
    text = call(ctx, "reference", system, prompt, temperature=0.1, max_output_tokens=6000)
    for attempt in range(ctx.max_repairs + 1):
        code = pick_code(text, filename="reference_model.py", langs=("python", "py"))
        problems = []
        result = {}
        if not code:
            problems.append("no ```python file=reference_model.py``` block found")
        else:
            result = run_reference_model(code)
            problems += result.get("errors", [])
            if not problems:
                if len(result.get("vectors", [])) < MIN_VECTORS:
                    problems.append(f"TEST_VECTORS must contain at least {MIN_VECTORS} vectors")
                missing = [t["name"] for t in ir["targets"] if t["name"] not in result.get("predicted", {})]
                if missing:
                    problems.append(f"predicted_metrics() must return every IR target; missing {missing}")
        ctx.trace.tool("reference_model", not problems, 0, summary="; ".join(problems)[:200])
        if not problems:
            ok, rows = feasibility_table(ir, result["predicted"])
            return {"code": code, "vectors": result["vectors"], "params": result.get("params", {}),
                    "predicted": result["predicted"], "feasibility": rows,
                    "status": "ok" if ok else "infeasible", "repairs": attempt}
        if attempt == ctx.max_repairs:
            raise StageError("reference model still failing: " + "; ".join(problems))
        text = call(ctx, "reference", system,
                    f"{prompt}\n\nYOUR PREVIOUS ANSWER:\n{text[:6000]}\n\nPROBLEMS:\n" + "\n".join(problems) +
                    "\nReturn the corrected file, complete.", temperature=0.0, max_output_tokens=6000)
    raise StageError("unreachable")
