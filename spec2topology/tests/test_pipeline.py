"""End-to-end test with a recorded LLM (no API key, no quota) and the real ngspice.

Recorded scenario (tests/fixtures/cyclic_adc_residue):
  A2  analyst      -> IR of the 10-bit cyclic ADC residue stage
  A3  architect #1 -> budgets forget the "+1" of the half-LSB rule (66.7 dB, 46 MHz)
  A4  reference #1 -> predicted gain and settling errors 2x too large -> infeasible
  A3  architect #2 -> fixed budgets with 20 % margin (74.3 dB, 61 MHz)
  A4  reference #2 -> feasible
  A10 topology #1  -> two-stage OTA with swapped inputs: positive feedback, output railed
  A10 topology #2  -> inputs fixed -> all checks pass -> handoff written, lesson stored
"""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import pytest

from spec2topo import pipeline
from spec2topo.handoff import validate_manifest
from spec2topo.llm import make_client
from spec2topo.spice import ngspice_available

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "examples" / "specs" / "cyclic_adc_residue_stage.md"
FIX = ROOT / "tests" / "fixtures" / "cyclic_adc_residue"

needs_ngspice = pytest.mark.skipif(not ngspice_available(), reason="ngspice not installed")


def _run(tmp_path, **kw):
    llm = make_client("mock", fixtures=str(FIX))
    return pipeline.run(str(SPEC), llm, out_dir=str(tmp_path / "runs"), knowledge_dirs=[str(ROOT / "knowledge")],
                        memory_path=str(tmp_path / "lessons.jsonl"), verbose=False, **kw)


@needs_ngspice
def test_full_flow_reaches_handoff(tmp_path):
    s = _run(tmp_path)
    assert s["status"] == "ok", s.get("error")
    (blk,) = s["blocks"]
    assert blk["status"] == "PASS" and blk["iterations"] == 2

    # A3 -> A4 feedback happened and the final budgets are the corrected ones
    ota = s["architecture"]["blocks"][0]
    gain = next(t for t in ota["targets"] if t["name"] == "dc_gain_db")
    beta = 1 / (1 + 1 + 0.1)
    assert gain["min"] == pytest.approx(20 * math.log10(1.2 * 2 ** 11 / beta))
    assert all(r["ok"] for r in s["feasibility"])

    # handoff package: files, hashes, schema
    h = Path(blk["handoff"])
    manifest = json.loads((h / "handoff.json").read_text())
    assert validate_manifest(manifest) == []
    for f in manifest["files"].values():
        assert (h / f).exists()
    assert manifest["block"]["pins"] == ["inp", "inn", "out", "vdd", "vss"]
    assert {d["name"] for d in manifest["design_variables"]} >= {"W1", "CC", "IBIAS"}
    perf = manifest["initial_performance"]
    assert perf["dc_gain_db"] > 60 and perf["gbw_hz"] > 1e7      # the initial point is a working amplifier

    # the repair was remembered for future runs (stage A1 memory)
    lesson = json.loads((tmp_path / "lessons.jsonl").read_text().splitlines()[0])
    assert "offset_v" in lesson["problem"] and "swapped" in lesson["fix"]


@needs_ngspice
def test_first_topology_was_rejected_for_the_right_reason(tmp_path):
    s = _run(tmp_path)
    hist = json.loads((Path(s["run_dir"]) / "topology" / "ota" / "history.json").read_text())
    assert any(p.startswith("sanity:offset_v") for p in hist[0]["problems"])
    assert hist[1]["problems"] == []


def test_human_gate_stop_after_ir(tmp_path):
    s = _run(tmp_path, stop_after="ir")
    assert s["status"] == "stopped_after_ir"
    ir = json.loads((Path(s["run_dir"]) / "ir.json").read_text())
    assert {t["name"] for t in ir["targets"]} == {"residue_gain_error", "settling_error", "stage_power_w"}


def test_resume_from_reviewed_ir_and_architecture(tmp_path):
    first = _run(tmp_path, stop_after="ir")
    ir_path = Path(first["run_dir"]) / "ir.json"
    # Architecture reviewed by a human: the fixed budgets of fixture architect_2
    text = (FIX / "architect_2.txt").read_text()
    arch_path = tmp_path / "architecture.json"
    arch_path.write_text(text[text.index("{"): text.rindex("}") + 1])
    s = _run(tmp_path, from_ir=str(ir_path), from_architecture=str(arch_path), stop_after="architecture")
    assert s["status"] == "stopped_after_architecture", s.get("error")
    assert s["totals"]["llm_calls"] == 0                         # no LLM call: both stages were reused

    # Same resume, continuing through A4: the recorded model of the fixed budgets must be feasible
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIX, fixtures)
    shutil.copy(FIX / "reference_2.txt", fixtures / "reference_1.txt")
    llm = make_client("mock", fixtures=str(fixtures))
    s = pipeline.run(str(SPEC), llm, out_dir=str(tmp_path / "runs"), knowledge_dirs=[str(ROOT / "knowledge")],
                     memory_path=None, verbose=False, from_ir=str(ir_path), from_architecture=str(arch_path),
                     stop_after="reference")
    assert s["status"] == "stopped_after_reference", s.get("error")
    assert all(r["ok"] for r in s["feasibility"])
