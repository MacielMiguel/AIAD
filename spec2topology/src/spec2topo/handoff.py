"""Handoff package: what the downstream sizing/verification agents receive.

One folder per analog block:

    handoff/<block>/
        handoff.json        manifest (contract, see schemas/handoff.schema.json)
        netlist.cir         .subckt <block> + .param design variables + models
        tb_smoke.cir        testbench that measures every target (initial point)
        reference_model.py  golden behavioral model of the system (A4)
        vectors.json        test vectors with expected outputs from the model
        architecture.json   evaluated budgets of all blocks (context)

Every file is hashed (SHA-256) in the manifest so the receiving team can
detect accidental edits, and the manifest is validated against the JSON
Schema before it is written.
"""
from __future__ import annotations

import hashlib
import json
import time
from importlib import resources
from pathlib import Path

from . import __version__
from .spice import spice_number

SCHEMA_VERSION = "1.0"


def load_schema() -> dict:
    return json.loads(resources.files("spec2topo").joinpath("schemas/handoff.schema.json").read_text())


def validate_manifest(manifest: dict) -> list[str]:
    """JSON-Schema validation (jsonschema if installed, else required keys only)."""
    schema = load_schema()
    try:
        import jsonschema
    except ImportError:
        return [f"missing key: {k}" for k in schema["required"] if k not in manifest]
    v = jsonschema.Draft202012Validator(schema)
    return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in v.iter_errors(manifest)]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_handoff(dest: Path, *, ir: dict, arch: dict, block: dict, topo: dict, reference: dict,
                  spec_sha256: str, llm_model: str, knowledge_sources: list[str]) -> dict:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "netlist.cir").write_text(topo["files"]["netlist.cir"], encoding="utf-8")
    (dest / "tb_smoke.cir").write_text(topo["files"]["tb_smoke.cir"], encoding="utf-8")
    (dest / "reference_model.py").write_text(reference["code"], encoding="utf-8")
    (dest / "vectors.json").write_text(json.dumps(reference["vectors"], indent=1, default=float), encoding="utf-8")
    arch_public = {k: v for k, v in arch.items() if not k.startswith("_")}
    arch_public["environment"] = arch.get("_environment", {})
    (dest / "architecture.json").write_text(json.dumps(arch_public, indent=1), encoding="utf-8")

    files = {"netlist": "netlist.cir", "smoke_testbench": "tb_smoke.cir", "reference_model": "reference_model.py",
             "test_vectors": "vectors.json", "architecture": "architecture.json"}
    meta = topo["meta"]
    dvars = [{"name": str(v["name"]), "initial": spice_number(v["initial"]), "min": spice_number(v["min"]),
              "max": spice_number(v["max"]), "unit": str(v.get("unit", "")),
              "description": str(v.get("description", ""))} for v in meta["design_variables"]]
    targets = [{"name": t["name"], "min": t.get("min"), "max": t.get("max"),
                "min_expr": t.get("min_expr"), "max_expr": t.get("max_expr"), "unit": str(t.get("unit", "")),
                "measure": str(t.get("measure", "")), "rationale": str(t.get("rationale", ""))}
               for t in block["targets"]]
    trace = [tr for tr in arch.get("traceability", [])
             if any(str(r).startswith(block["name"] + ".") for r in tr.get("served_by", []))]
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "producer": f"spec2topo {__version__}",
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "ready_for_sizing",
        "block": {"name": block["name"], "subckt": block["name"], "pins": block["pins"],
                  "pin_descriptions": block.get("pin_descriptions", {}), "role": block.get("role", ""),
                  "topology": str(meta.get("topology", "")), "rationale": str(meta.get("rationale", "")),
                  "alternatives_considered": [str(a) for a in meta.get("alternatives_considered", [])],
                  "test_conditions": block.get("test_conditions")},
        "technology": ir["technology"],
        "files": files,
        "sha256": {k: _sha(dest / f) for k, f in files.items()},
        "design_variables": dvars,
        "targets": targets,
        "sanity": {"passed": True, "checks": topo["checks"]},
        "initial_performance": {t["name"]: topo["measures"][t["name"].lower()] for t in block["targets"]
                                if t["name"].lower() in topo["measures"]},
        "system_traceability": trace,
        "assumptions": list(ir.get("assumptions", [])) + list(arch.get("assumptions", [])),
        "open_questions": list(ir.get("open_questions", [])) + list(arch.get("open_questions", [])),
        "provenance": {"llm_model": llm_model, "topology_iterations": int(topo["iterations"]),
                       "spec_sha256": spec_sha256, "knowledge_sources": knowledge_sources},
    }
    errors = validate_manifest(manifest)
    if errors:
        raise ValueError("handoff manifest does not match the schema: " + "; ".join(errors[:10]))
    (dest / "handoff.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest
