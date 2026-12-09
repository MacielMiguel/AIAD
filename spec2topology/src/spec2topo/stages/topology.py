"""Stage A10 - Topology: block requirements -> sizable netlist + smoke testbench.

Pass criteria (all deterministic, see ``spice.py``):
  subckt present, pins exactly as specified, every design variable declared
  with a consistent range, only allowed includes, models defined, testbench
  protocol respected, ngspice runs and the operating point converges, and the
  agent-declared sanity checks (e.g. output tracks the common mode under unity
  DC feedback, which fails if the polarity is inverted) are met.

Meeting the block targets is NOT required here: that is the sizing block's
job.  The values measured at the initial point are recorded in the handoff as
``initial_performance`` so the next team knows where it starts.
"""
from __future__ import annotations

import json
from pathlib import Path

from .. import prompts
from ..spice import run_ngspice, simulation_checks, static_checks
from ..textutil import compress_log, extract_json, files_from_answer
from . import Context, StageError, call, compact, with_knowledge


def _pdk_text(ctx: Context) -> str:
    if not ctx.pdk:
        return ("TECHNOLOGY: no PDK given -> use generic level-1 MOSFET models defined with .model inside "
                "netlist.cir (see the tool notes for model cards).")
    return ("TECHNOLOGY (PDK, use exactly these lines and model names, do not define your own models):\n"
            + compact(ctx.pdk))


def _parse(text: str) -> tuple[dict | None, dict, list[str]]:
    problems = []
    try:
        meta = extract_json(text)
    except ValueError as e:
        meta = None
        problems.append(str(e))
    files = files_from_answer(text)
    for f in ("netlist.cir", "tb_smoke.cir"):
        if f not in files:
            problems.append(f"missing fenced block ```spice file={f}```")
    if meta is not None:
        if not isinstance(meta.get("design_variables"), list) or not meta["design_variables"]:
            problems.append("JSON must list design_variables")
        if not isinstance(meta.get("sanity_checks"), list) or not meta["sanity_checks"]:
            problems.append("JSON must list at least one sanity check")
    return meta, files, problems


def run(ctx: Context, ir: dict, arch: dict, block: dict, out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    query = " ".join([block.get("role", ""), " ".join(block.get("topology_hints", [])),
                      " ".join(t["name"] for t in block["targets"]), "ngspice netlist testbench"])
    system = with_knowledge(ctx, f"A10_topology:{block['name']}", prompts.TOPOLOGY, query, k=5, max_chars=4500)
    block_view = {k: block.get(k) for k in ("name", "role", "pins", "pin_descriptions", "test_conditions",
                                             "topology_hints", "given")}
    block_view["targets"] = [{k: t.get(k) for k in ("name", "min", "max", "unit", "measure")} for t in block["targets"]]
    tech = ir.get("technology", {})
    prompt = (f"BLOCK:\n{compact(block_view)}\n\nSUPPLIES: vdd={tech.get('vdd')} V, vss={tech.get('vss', 0)} V, "
              f"temperature={tech.get('temperature_c', [27])} C\n{_pdk_text(ctx)}")
    allowed = list((ctx.pdk or {}).get("allowed_includes", []))

    text = call(ctx, "topology", system, prompt, temperature=0.2, max_output_tokens=7000)
    history, first_problem = [], None
    for it in range(1, ctx.max_repairs + 2):
        itd = out_dir / f"iter{it}"
        itd.mkdir(exist_ok=True)
        (itd / "answer.md").write_text(text, encoding="utf-8")
        meta, files, problems = _parse(text)
        checks, sim = [], None
        if not problems:
            for name, content in files.items():
                (itd / name).write_text(content, encoding="utf-8")
            checks = static_checks(files["netlist.cir"], files["tb_smoke.cir"], block,
                                   meta["design_variables"], allowed)
            sim = run_ngspice(itd / "tb_smoke.cir", itd)
            (itd / "ngspice.log").write_text(sim.log, encoding="utf-8")
            checks += simulation_checks(sim, meta["sanity_checks"], block["targets"])
            failed = [c for c in checks if c.blocking and not c.ok]
            ctx.trace.tool("ngspice", sim.ok, sim.seconds, block=block["name"],
                           summary=f"{len(checks) - len(failed)}/{len(checks)} checks ok")
            problems = [f"{c.name}: {c.detail}" for c in failed]
        history.append({"iter": it, "topology": (meta or {}).get("topology"), "problems": problems,
                        "checks": [c.as_dict() for c in checks]})
        if not problems:
            if first_problem:
                fix = str(meta.get("rationale", ""))
                fix = fix.split("FIX:", 1)[1].strip() if "FIX:" in fix else fix
                ctx.kb.add_lesson("A10_topology", first_problem, fix)
            final = out_dir / "final"
            final.mkdir(exist_ok=True)
            for name, content in files.items():
                (final / name).write_text(content, encoding="utf-8")
            return {"status": "PASS", "meta": meta, "files": files, "checks": [c.as_dict() for c in checks],
                    "measures": sim.measures, "iterations": it, "history": history, "dir": str(final)}
        first_problem = first_problem or "; ".join(problems)[:400]
        ctx.trace.note(f"[{block['name']}] topology iter {it} rejected", problems=problems[:6])
        if it == ctx.max_repairs + 1:
            break
        log = compress_log(sim.log) if sim else "(not simulated)"
        repair = prompts.REPAIR_TOPOLOGY.format(failures="\n".join(f"- {p}" for p in problems), log=log)
        text = call(ctx, "topology", system,
                    f"{prompt}\n\nYOUR PREVIOUS ANSWER:\n{text[:7000]}\n\n{repair}",
                    temperature=0.2, max_output_tokens=7000)
    (out_dir / "history.json").write_text(json.dumps(history, indent=1))
    raise StageError(f"block '{block['name']}': topology still failing after {ctx.max_repairs} repairs: "
                     + "; ".join(history[-1]["problems"])[:600])
