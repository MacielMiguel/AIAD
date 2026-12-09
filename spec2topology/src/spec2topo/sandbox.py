"""Run LLM-generated Python (the A4 reference model) in a separate process.

Generated code is untrusted: it runs in a child interpreter started with
``-I`` (isolated mode: no user site-packages, no PYTHON* env vars, script
directory not on sys.path), in a scratch directory, with a stripped
environment and a timeout.  This prevents accidents (an infinite loop, a
stray file write in your repo), but it is NOT a security sandbox.  For
untrusted specs run the whole tool in a container.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

_RUNNER = r'''
import importlib.util, json, math, sys
spec = importlib.util.spec_from_file_location("reference_model", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
out = {"errors": []}
for name in ("PARAMS", "model", "TEST_VECTORS", "predicted_metrics"):
    if not hasattr(mod, name):
        out["errors"].append(f"missing required symbol: {name}")
if not out["errors"]:
    params = dict(mod.PARAMS)
    vectors = []
    for i, vin in enumerate(mod.TEST_VECTORS):
        try:
            res = mod.model(dict(vin), dict(params))
            bad = [k for k, v in res.items() if isinstance(v, float) and not math.isfinite(v)]
            if bad:
                out["errors"].append(f"vector {i}: non-finite outputs {bad}")
            vectors.append({"inputs": vin, "expected": res})
        except Exception as e:
            out["errors"].append(f"vector {i}: {type(e).__name__}: {e}")
    try:
        out["predicted"] = {k: float(v) for k, v in mod.predicted_metrics(dict(params)).items()}
    except Exception as e:
        out["errors"].append(f"predicted_metrics: {type(e).__name__}: {e}")
    out["vectors"] = vectors
    out["params"] = params
print("@@RESULT@@" + json.dumps(out, default=float))
'''


def run_reference_model(code: str, timeout: int = 30) -> dict:
    with tempfile.TemporaryDirectory(prefix="spec2topo_ref_") as d:
        model = Path(d) / "reference_model.py"
        runner = Path(d) / "_runner.py"
        model.write_text(code, encoding="utf-8")
        runner.write_text(_RUNNER, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONHASHSEED": "0"}
        try:
            p = subprocess.run([sys.executable, "-I", str(runner), str(model)], cwd=d, env=env,
                               capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"errors": [f"timeout after {timeout}s (infinite loop?)"]}
        marker = p.stdout.rfind("@@RESULT@@")
        if marker < 0:
            return {"errors": [f"model crashed (rc={p.returncode}): {(p.stderr or p.stdout)[-1500:]}"]}
        return json.loads(p.stdout[marker + len("@@RESULT@@"):])
