"""Unit tests: parsing, safe evaluation, knowledge retrieval, netlist checks, rate limiting."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from spec2topo.knowledge import KnowledgeBase
from spec2topo.llm import RateLimiter
from spec2topo.safeeval import ExprError, evaluate
from spec2topo.sandbox import run_reference_model
from spec2topo.spice import parse_params, parse_subckts, spice_number, static_checks
from spec2topo.stages.analyst import validate_ir
from spec2topo.stages.architect import evaluate_architecture
from spec2topo.textutil import extract_json, files_from_answer

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- parsing ---
def test_files_and_json_from_answer():
    t = 'x\n```json\n{"a": "}"}\n```\n```spice file=netlist.cir\n.subckt a b\n.ends\n```\n```spice file=tb.cir\nend'
    assert extract_json(t)["a"] == "}"
    f = files_from_answer(t)
    assert set(f) == {"netlist.cir", "tb.cir"}          # unterminated last fence is kept


@pytest.mark.parametrize("txt,val", [("10u", 1e-5), ("1meg", 1e6), ("2.5", 2.5), ("1p", 1e-12),
                                     ("{20u}", 2e-5), ("3k", 3e3), ("100", 100.0)])
def test_spice_number(txt, val):
    assert spice_number(txt) == pytest.approx(val)


def test_parse_subckt_and_params():
    net = "* t\n.param W1=10u L=0.5u\n+ CC=1p\n.subckt ota inp inn out vdd vss\n.param INNER=1\n.ends ota\n"
    assert parse_subckts(net) == {"ota": ["inp", "inn", "out", "vdd", "vss"]}
    assert set(parse_params(net)) == {"w1", "l", "cc"}   # subckt-local params are not design variables


# ------------------------------------------------------------ safe eval ---
def test_safeeval_computes_budget():
    env = {"N_bits": 10, "beta": 0.5}
    assert evaluate("20*log10(2**(N_bits+1)/beta)", env) == pytest.approx(72.247, abs=1e-3)


@pytest.mark.parametrize("expr", ["__import__('os').system('ls')", "beta.real", "[1][0]", "lambda: 1",
                                  "open('x')", "unknown_name*2"])
def test_safeeval_refuses_code(expr):
    with pytest.raises(ExprError):
        evaluate(expr, {"beta": 0.5})


# ------------------------------------------------------------ validation ---
def test_ir_validation_reports_missing_numbers():
    ir = {"name": "x", "technology": {"vdd": 1.8}, "parameters": [{"name": "1bad", "value": "ten"}],
          "targets": [{"name": "gain", "min": None, "max": None}]}
    errs = validate_ir(ir)
    assert any("identifier" in e for e in errs) and any("numeric" in e for e in errs)
    assert any("min and/or max" in e for e in errs)


def test_architecture_traceability_and_expressions():
    ir = {"technology": {"vdd": 1.8}, "parameters": [{"name": "N_bits", "value": 10}],
          "targets": [{"name": "gain_error", "max": 1e-3}, {"name": "power", "max": 1e-3}]}
    arch = {"derived_parameters": [{"name": "beta", "expr": "0.5"}],
            "blocks": [{"name": "ota", "pins": ["inp", "inn", "out"],
                        "targets": [{"name": "dc_gain_db", "min_expr": "20*log10(2**(N_bits+1)/beta)"},
                                    {"name": "bad", "min_expr": "beta/0"}]}],
            "traceability": [{"top_target": "gain_error", "served_by": ["ota.dc_gain_db", "ota.nope"]}]}
    ev, errs = evaluate_architecture(ir, arch)
    assert ev["blocks"][0]["targets"][0]["min"] == pytest.approx(72.247, abs=1e-3)
    assert any("ota.nope" in e for e in errs)                       # unknown reference
    assert any("'power' is not served" in e for e in errs)          # untraced system target
    assert any("bad" in e for e in errs)                            # division by zero


# ------------------------------------------------------------- knowledge ---
def test_knowledge_retrieval_and_lessons(tmp_path):
    kb = KnowledgeBase([ROOT / "knowledge"], memory_path=tmp_path / "lessons.jsonl")
    hits = kb.search("miller compensation nulling resistor phase margin", k=3)
    assert any("two_stage_miller_ota" in h.source for h in hits)
    kb.add_lesson("A10_topology", "offset_v railed", "swap inp and inn on the pair")
    kb2 = KnowledgeBase([ROOT / "knowledge"], memory_path=tmp_path / "lessons.jsonl")
    assert kb2.search("offset railed swap inp", k=1)[0].source == "lessons"


# ---------------------------------------------------------- netlist checks ---
def test_static_checks_catch_pin_order_and_ranges():
    net = ".param W1=10u\n.subckt ota inn inp out vdd vss\nM1 a b c d nmos_x w={W1}\n.ends\n"
    tb = ".include netlist.cir\n.control\nop\nquit\n.endc\n"
    block = {"name": "ota", "pins": ["inp", "inn", "out", "vdd", "vss"]}
    dv = [{"name": "W1", "initial": "10u", "min": "20u", "max": "100u"}]
    res = {c.name: c for c in static_checks(net, tb, block, dv, [])}
    assert not res["pins_match_spec"].ok
    assert not res["design_variables_consistent"].ok
    assert not res["models_defined"].ok                             # nmos_x never defined
    assert res["testbench_protocol"].ok


# --------------------------------------------------------------- sandbox ---
def test_reference_sandbox_reports_errors():
    out = run_reference_model("PARAMS = {}\ndef model(i, p):\n    return {'y': 1/0}\nTEST_VECTORS=[{}]\n"
                              "def predicted_metrics(p):\n    return {}\n")
    assert any("ZeroDivisionError" in e for e in out["errors"])
    assert "timeout" in run_reference_model("while True: pass\n", timeout=2)["errors"][0]


# ---------------------------------------------------------- rate limiter ---
def test_rate_limiter(tmp_path):
    rl = RateLimiter(rpm=2, tpm=100, rpd=10, state_file=tmp_path / "u.json", key="t")
    with pytest.raises(RuntimeError, match="TPM"):
        rl.acquire(1000)
    assert rl.acquire(10) == 0.0 and rl.used_today() == 1


def test_gemini_client_retries_on_429(tmp_path):
    pytest.importorskip("google.genai")
    from google.genai import errors

    from spec2topo.llm.gemini import GeminiClient
    c = GeminiClient(model="gemma-4-31b-it", api_key="fake",
                     limiter=RateLimiter(state_file=tmp_path / "u.json", key="t"))
    calls = {"n": 0}

    def fake(model, contents, config):
        calls["n"] += 1
        if calls["n"] == 1:
            raise errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED",
                                                     "details": [{"retryDelay": "0s"}]}})
        return SimpleNamespace(text="ok", usage_metadata=SimpleNamespace(
            prompt_token_count=10, candidates_token_count=5, thoughts_token_count=0))

    c.client = SimpleNamespace(models=SimpleNamespace(generate_content=fake))
    r = c.generate("system", "hello")
    assert r.text == "ok" and calls["n"] == 2
