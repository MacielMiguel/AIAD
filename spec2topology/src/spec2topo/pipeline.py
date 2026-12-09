"""Orchestrator: a fixed graph over the stages.

    spec.md --A1 knowledge--> A2 analyst --> ir.json            [human gate: --stop-after ir]
                              A3 architect --> architecture.json [human gate: --stop-after architecture]
                              A4 reference --> reference_model.py, vectors.json   [--stop-after reference]
                                  |  (system target missed on paper -> back to A3, once)
                              A10 topology (one per block) --> handoff/<block>/

A fixed graph (rather than a free-roaming agent) because the order is known:
it is cheaper in tokens, reproducible, and each LLM call has one narrow job.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from .handoff import write_handoff
from .knowledge import KnowledgeBase
from .stages import Context, StageError, analyst, architect, reference, topology
from .stages.analyst import validate_ir
from .stages.architect import evaluate_architecture
from .trace import Trace

STOP_POINTS = ("ir", "architecture", "reference", "topology")


def run(spec_path: str, llm, *, out_dir: str = "runs", knowledge_dirs: list[str] | None = None,
        memory_path: str | None = ".spec2topo/lessons.jsonl", pdk: dict | None = None,
        from_ir: str | None = None, from_architecture: str | None = None, stop_after: str = "topology",
        only_block: str | None = None, max_repairs: int = 3, verbose: bool = True) -> dict:
    spec_text = Path(spec_path).read_text(encoding="utf-8")
    spec_sha = hashlib.sha256(spec_text.encode()).hexdigest()
    run_dir = Path(out_dir) / f"{Path(spec_path).stem}-{time.strftime('%Y%m%d-%H%M%S')}"
    trace = Trace(run_dir, verbose=verbose)
    (run_dir / "spec.md").write_text(spec_text, encoding="utf-8")
    summary: dict = {"spec": str(spec_path), "run_dir": str(run_dir), "stages": {}, "blocks": []}

    # ---- A1: knowledge -------------------------------------------------------
    kb = KnowledgeBase(knowledge_dirs or [], memory_path=memory_path)
    trace.note(f"A1 knowledge: {len(kb.chunks)} chunks indexed from {knowledge_dirs}")
    ctx = Context(llm=llm, trace=trace, kb=kb, run_dir=run_dir, max_repairs=max_repairs, pdk=pdk)

    def finish(status: str) -> dict:
        summary["status"] = status
        summary["totals"] = trace.totals()
        summary["knowledge_sources"] = ctx.sources
        trace.save()
        (run_dir / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
        (run_dir / "report.md").write_text(render_report(summary), encoding="utf-8")
        return summary

    try:
        # ---- A2: IR ----------------------------------------------------------
        if from_ir:
            ir = json.loads(Path(from_ir).read_text())
            errs = validate_ir(ir)
            if errs:
                raise StageError("provided IR invalid: " + "; ".join(errs))
            trace.note("A2 skipped: using the provided IR")
        else:
            trace.note("A2 analyst: specification -> IR")
            ir = analyst.run(ctx, spec_text)
        (run_dir / "ir.json").write_text(json.dumps(ir, indent=1))
        summary["ir"] = ir
        summary["stages"]["A2"] = "ok"
        if stop_after == "ir":
            return finish("stopped_after_ir")

        # ---- A3: architecture -----------------------------------------------
        if from_architecture:
            raw = json.loads(Path(from_architecture).read_text())
            arch, errs = evaluate_architecture(ir, raw)
            if errs:
                raise StageError("provided architecture invalid: " + "; ".join(errs))
            trace.note("A3 skipped: using the provided architecture")
        else:
            trace.note("A3 architect: IR -> blocks and budgets")
            arch = architect.run(ctx, ir)
        summary["stages"]["A3"] = "ok"
        if stop_after == "architecture":
            (run_dir / "architecture.json").write_text(json.dumps(arch, indent=1))
            summary["architecture"] = {k: v for k, v in arch.items() if not k.startswith("_")}
            return finish("stopped_after_architecture")

        # ---- A4: reference model (+ feedback to A3 once) --------------------
        trace.note("A4 reference model: golden model, vectors, paper feasibility")
        ref = reference.run(ctx, ir, arch)
        if ref["status"] == "infeasible" and not from_architecture:
            table = reference.table_text(ref["feasibility"])
            trace.note("A4: budgets miss a system target on paper -> back to A3", table=table)
            arch = architect.run(ctx, ir, feedback=table, previous=arch)
            ref = reference.run(ctx, ir, arch)
        (run_dir / "architecture.json").write_text(json.dumps(arch, indent=1))
        (run_dir / "reference_model.py").write_text(ref["code"], encoding="utf-8")
        (run_dir / "vectors.json").write_text(json.dumps(ref["vectors"], indent=1, default=float))
        summary["architecture"] = {k: v for k, v in arch.items() if not k.startswith("_")}
        summary["feasibility"] = ref["feasibility"]
        if ref["status"] != "ok":
            summary["stages"]["A4"] = "infeasible"
            raise StageError("architecture does not meet the system targets on paper: "
                             + reference.table_text([r for r in ref["feasibility"] if not r["ok"]]))
        summary["stages"]["A4"] = "ok"
        if stop_after == "reference":
            return finish("stopped_after_reference")

        # ---- A10: topology per block -> handoff ------------------------------
        for block in arch["blocks"]:
            if only_block and block["name"] != only_block:
                continue
            trace.note(f"A10 topology: block '{block['name']}'")
            entry = {"block": block["name"]}
            try:
                topo = topology.run(ctx, ir, arch, block, run_dir / "topology" / block["name"])
                (run_dir / "topology" / block["name"] / "history.json").write_text(
                    json.dumps(topo["history"], indent=1))
                sources = sorted({c for v in ctx.sources.values() for c in v})
                manifest = write_handoff(run_dir / "handoff" / block["name"], ir=ir, arch=arch, block=block,
                                         topo=topo, reference=ref, spec_sha256=spec_sha,
                                         llm_model=getattr(llm, "model", llm.name), knowledge_sources=sources)
                entry.update(status="PASS", topology=manifest["block"]["topology"], iterations=topo["iterations"],
                             initial_performance=manifest["initial_performance"],
                             handoff=str(run_dir / "handoff" / block["name"]))
            except StageError as e:
                entry.update(status="FAIL", error=str(e))
                trace.note(f"A10 '{block['name']}' failed: {e}")
            summary["blocks"].append(entry)
        summary["stages"]["A10"] = "ok" if all(b["status"] == "PASS" for b in summary["blocks"]) else "partial"
        return finish("ok" if summary["stages"]["A10"] == "ok" else "partial")
    except StageError as e:
        summary["error"] = str(e)
        trace.note(f"stopped: {e}")
        return finish("failed")


def _f(v) -> str:
    return f"{v:.4g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else "-"


def render_report(s: dict) -> str:
    L = [f"# spec2topo run report\n", f"Spec: `{s['spec']}` | status: **{s.get('status')}**\n"]
    ir = s.get("ir") or {}
    if ir:
        L.append(f"## A2 - IR: {ir.get('name', '')}\n{ir.get('summary', '')}\n")
        L.append("| System target | Min | Max | Unit |\n|---|---|---|---|")
        L += [f"| {t['name']} | {_f(t.get('min'))} | {_f(t.get('max'))} | {t.get('unit', '')} |" for t in ir.get("targets", [])]
    arch = s.get("architecture")
    if arch:
        L.append("\n## A3 - Blocks and derived budgets\n")
        for b in arch.get("blocks", []):
            L.append(f"**{b['name']}** ({b.get('role', '')}), pins `{' '.join(b.get('pins', []))}`\n")
            L.append("| Target | Min | Max | Unit | Expression |\n|---|---|---|---|---|")
            for t in b.get("targets", []):
                L.append(f"| {t['name']} | {_f(t.get('min'))} | {_f(t.get('max'))} | {t.get('unit', '')} | "
                         f"`{t.get('min_expr') or t.get('max_expr')}` |")
            L.append("")
    if s.get("feasibility"):
        L.append("## A4 - Paper feasibility (worst-case budgets)\n")
        L.append("| System target | Predicted | Min | Max | OK |\n|---|---|---|---|---|")
        L += [f"| {r['name']} | {_f(r['predicted'])} | {_f(r['min'])} | {_f(r['max'])} | {'yes' if r['ok'] else 'NO'} |"
              for r in s["feasibility"]]
    if s.get("blocks"):
        L.append("\n## A10 - Topologies handed off\n")
        L.append("| Block | Status | Topology | Iterations | Initial performance |\n|---|---|---|---|---|")
        for b in s["blocks"]:
            perf = ", ".join(f"{k}={v:.4g}" for k, v in (b.get("initial_performance") or {}).items())
            L.append(f"| {b['block']} | **{b['status']}** | {b.get('topology', '')} | {b.get('iterations', '')} | "
                     f"{perf or b.get('error', '')} |")
    for key, title in (("assumptions", "Assumptions"), ("open_questions", "Open questions (confirm with a human)")):
        items = list(ir.get(key, [])) + list((arch or {}).get(key, []))
        if items:
            L.append(f"\n## {title}\n" + "\n".join(f"- {x}" for x in items))
    if s.get("error"):
        L.append(f"\n## Error\n{s['error']}")
    t = s.get("totals", {})
    L.append(f"\nLLM calls: {t.get('llm_calls')} | tokens in/out: {t.get('tokens_in')}/{t.get('tokens_out')} | "
             f"wall time: {t.get('wall_seconds')} s")
    return "\n".join(L) + "\n"
