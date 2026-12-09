"""Command line interface.

  spec2topo doctor                                   # tools, API key, knowledge base
  spec2topo run examples/specs/cyclic_adc_residue_stage.md
  spec2topo run spec.md --stop-after ir              # human gate: review runs/<run>/ir.json
  spec2topo run spec.md --from-ir runs/<run>/ir.json --stop-after architecture
  spec2topo run spec.md --from-ir ir.json --from-architecture architecture.json
  spec2topo run spec.md --provider ollama --model gemma4
  spec2topo kb-search "two stage miller compensation"
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, pipeline
from .knowledge import KnowledgeBase
from .llm import LLMError, RateLimiter, make_client
from .spice import ngspice_available

DEFAULT_KB = "knowledge"


def _kb_dirs(args) -> list[str]:
    dirs = args.knowledge or [DEFAULT_KB]
    return [d for d in dirs if Path(d).exists()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="spec2topo", description="Analog spec (Markdown) -> topology netlist handoff")
    ap.add_argument("--version", action="version", version=f"spec2topo {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run stages A1, A2, A3, A4 and A10 on a Markdown specification")
    r.add_argument("spec")
    r.add_argument("--provider", default=os.environ.get("SPEC2TOPO_PROVIDER", "gemini"),
                   help="gemini | ollama | mock (default: gemini)")
    r.add_argument("--model", default=os.environ.get("SPEC2TOPO_MODEL"),
                   help="default: gemma-4-31b-it (gemini) / gemma4 (ollama)")
    r.add_argument("--out", default="runs")
    r.add_argument("--knowledge", action="append", help="knowledge base directory (repeatable; default ./knowledge)")
    r.add_argument("--memory", default=".spec2topo/lessons.jsonl", help="lessons file ('' to disable)")
    r.add_argument("--pdk-config", default=None, help="JSON file describing a PDK (see examples/pdk)")
    r.add_argument("--from-ir", default=None)
    r.add_argument("--from-architecture", default=None)
    r.add_argument("--stop-after", default="topology", choices=pipeline.STOP_POINTS)
    r.add_argument("--block", default=None, help="run A10 for this block only")
    r.add_argument("--max-repairs", type=int, default=3)
    r.add_argument("--rpm", type=int, default=int(os.environ.get("SPEC2TOPO_RPM", 30)))
    r.add_argument("--tpm", type=int, default=int(os.environ.get("SPEC2TOPO_TPM", 16000)))
    r.add_argument("--rpd", type=int, default=int(os.environ.get("SPEC2TOPO_RPD", 14400)))
    r.add_argument("--thinking", default=None, choices=["minimal", "low", "medium", "high"])
    r.add_argument("--fixtures", default=None, help="fixture directory for --provider mock")
    r.add_argument("--quiet", action="store_true")

    k = sub.add_parser("kb-search", help="query the knowledge base (debug stage A1)")
    k.add_argument("query")
    k.add_argument("--knowledge", action="append")
    k.add_argument("-k", type=int, default=5)

    sub.add_parser("doctor", help="check tools, API key and knowledge base")
    q = sub.add_parser("quota", help="requests sent today (local count)")
    q.add_argument("--model", default="gemma-4-31b-it")

    a = ap.parse_args(argv)
    if a.cmd == "doctor":
        print(f"spec2topo      {__version__}")
        print(f"ngspice        {'ok' if ngspice_available() else 'MISSING (apt install ngspice)'}")
        print(f"GEMINI_API_KEY {'set' if os.environ.get('GEMINI_API_KEY') else 'not set'}")
        try:
            import google.genai  # noqa: F401
            print("google-genai   ok")
        except ImportError:
            print("google-genai   MISSING (pip install google-genai)")
        kb = KnowledgeBase([DEFAULT_KB]) if Path(DEFAULT_KB).exists() else None
        print(f"knowledge      {len(kb.chunks) if kb else 'no ./knowledge directory'} chunks")
        return 0
    if a.cmd == "quota":
        print(RateLimiter(key=f"gemini:{a.model}").used_today(), "requests today (local count)")
        return 0
    if a.cmd == "kb-search":
        kb = KnowledgeBase(_kb_dirs(a))
        for c in kb.search(a.query, a.k):
            print(f"--- {c.cite()}  (score {c.score:.2f})\n{c.text[:400]}\n")
        return 0

    try:
        llm = make_client(a.provider, a.model, rpm=a.rpm, tpm=a.tpm, rpd=a.rpd,
                          thinking_level=a.thinking, fixtures=a.fixtures)
    except LLMError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    pdk = json.loads(Path(a.pdk_config).read_text()) if a.pdk_config else None
    s = pipeline.run(a.spec, llm, out_dir=a.out, knowledge_dirs=_kb_dirs(a), memory_path=a.memory or None,
                     pdk=pdk, from_ir=a.from_ir, from_architecture=a.from_architecture, stop_after=a.stop_after,
                     only_block=a.block, max_repairs=a.max_repairs, verbose=not a.quiet)
    print(f"\nstatus: {s['status']}  report: {s['run_dir']}/report.md")
    for b in s.get("blocks", []):
        print(f"  {b['block']}: {b['status']} -> {b.get('handoff', b.get('error', ''))}")
    return 0 if s["status"] in ("ok",) or s["status"].startswith("stopped") else 1


if __name__ == "__main__":
    sys.exit(main())
