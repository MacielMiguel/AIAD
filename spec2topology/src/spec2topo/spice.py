"""ngspice runner and deterministic netlist checks used by stage A10.

The LLM proposes a netlist; *these functions decide* whether it is a valid
starting point for the sizing block.  Every check returns a named, readable
result so that (1) the repair prompt can tell the model exactly what is wrong
and (2) the downstream team can see in ``handoff.json`` what was verified.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

_SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "mil": 25.4e-6,
           "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18}
_NUM = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(meg|mil|[tgkmunpfa])?[a-z]*\s*$", re.I)
_MEAS = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*$", re.M)
_FATAL = re.compile(r"singular matrix|no convergence|timestep too small|unable to find definition|"
                    r"could not find|unknown (?:subckt|model|device|parameter)|undefined (?:parameter|subcircuit)|"
                    r"fatal error|aborted|too few nodes|syntax error|cannot open|no such file", re.I)


def spice_number(s) -> float | None:
    """'10u' -> 1e-05, '1meg' -> 1e6, '2.5' -> 2.5 ; None if not a plain number."""
    if isinstance(s, (int, float)):
        return float(s)
    m = _NUM.match(str(s).strip().strip("{}'\""))
    if not m:
        return None
    return float(m.group(1)) * _SUFFIX.get((m.group(2) or "").lower(), 1.0)


def _logical_lines(text: str) -> list[str]:
    """Join SPICE continuation lines ('+') and drop comments."""
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.split(";")[0].rstrip() if not raw.lstrip().startswith("*") else ""
        if not line.strip():
            continue
        if line.lstrip().startswith("+") and out:
            out[-1] += " " + line.lstrip()[1:].strip()
        else:
            out.append(line.strip())
    return out


def parse_subckts(text: str) -> dict[str, list[str]]:
    subs = {}
    for l in _logical_lines(text):
        tok = l.split()
        if tok[0].lower() == ".subckt" and len(tok) >= 2:
            pins = [t for t in tok[2:] if "=" not in t and t.lower() != "params:"]
            subs[tok[1].lower()] = [p.lower() for p in pins]
    return subs


def parse_params(text: str) -> dict[str, str]:
    """Top-level .param assignments: {name: value_text} (lower-case names)."""
    params, depth = {}, 0
    for l in _logical_lines(text):
        low = l.lower()
        if low.startswith(".subckt"):
            depth += 1
        elif low.startswith(".ends"):
            depth = max(0, depth - 1)
        elif low.startswith(".param") and depth == 0:
            body = l[len(".param"):]
            for name, val in re.findall(r"([A-Za-z_]\w*)\s*=\s*(\{[^}]*\}|'[^']*'|\S+)", body):
                params[name.lower()] = val
    return params


def parse_includes(text: str) -> list[str]:
    inc = []
    for l in _logical_lines(text):
        tok = l.split()
        if tok[0].lower() in (".include", ".inc", ".lib"):
            inc.append(tok[1].strip("'\"") if len(tok) > 1 else "")
    return inc


def parse_models(text: str) -> set[str]:
    return {l.split()[1].lower() for l in _logical_lines(text) if l.lower().startswith(".model") and len(l.split()) > 1}


def mosfet_models(text: str) -> set[str]:
    """Model names referenced by M-devices (M<name> d g s b <model> ...)."""
    out = set()
    for l in _logical_lines(text):
        tok = l.split()
        if tok[0][0] in "mM" and len(tok) >= 6:
            out.add(tok[5].lower())
    return out


@dataclass
class SimResult:
    ok: bool
    returncode: int
    log: str
    measures: dict = field(default_factory=dict)
    fatal: str | None = None
    seconds: float = 0.0


def ngspice_available() -> bool:
    return shutil.which("ngspice") is not None


def run_ngspice(tb: Path, cwd: Path, timeout: int = 300) -> SimResult:
    """Run ``ngspice -b`` and harvest ``name = value`` lines printed by meas/print."""
    if not ngspice_available():
        return SimResult(False, 127, "ngspice not installed (apt install ngspice)", fatal="ngspice missing")
    t0 = time.time()
    try:
        p = subprocess.run(["ngspice", "-b", str(tb)], cwd=cwd, capture_output=True, text=True, timeout=timeout)
        rc, log = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return SimResult(False, 124, f"TIMEOUT after {timeout}s", fatal="timeout", seconds=timeout)
    measures = {k.lower(): float(v) for k, v in _MEAS.findall(log)}
    m = _FATAL.search(log)
    fatal = m.group(0) if m else None
    return SimResult(rc == 0 and fatal is None, rc, log, measures, fatal, time.time() - t0)


# ----------------------------------------------------------------- checks ---
@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    blocking: bool = True      # informational checks do not fail the stage

    def as_dict(self):
        return {"name": self.name, "ok": self.ok, "detail": self.detail, "blocking": self.blocking}


def static_checks(netlist: str, tb: str, block: dict, design_vars: list[dict],
                  allowed_includes: list[str]) -> list[Check]:
    """Checks that need no simulation."""
    checks = []
    name = block["name"].lower()
    subs = parse_subckts(netlist)
    checks.append(Check("subckt_present", name in subs,
                        f"expected .subckt {name}; found {sorted(subs) or 'none'}"))
    want = [p.lower() for p in block.get("pins", [])]
    got = subs.get(name, [])
    checks.append(Check("pins_match_spec", got == want, f"expected pins {want}, got {got}"))

    params = parse_params(netlist)
    bad = []
    for v in design_vars:
        n = str(v.get("name", "")).lower()
        lo, ini, hi = (spice_number(v.get(k)) for k in ("min", "initial", "max"))
        if n not in params:
            bad.append(f"{n}: not declared with .param in netlist.cir")
        elif None in (lo, ini, hi):
            bad.append(f"{n}: min/initial/max must be numbers")
        elif not lo <= ini <= hi:
            bad.append(f"{n}: initial {ini:g} outside [{lo:g}, {hi:g}]")
        else:
            pv = spice_number(params[n])
            if pv is not None and abs(pv - ini) > 1e-9 * max(1.0, abs(ini)):
                bad.append(f"{n}: .param value {params[n]} differs from initial {v.get('initial')}")
    checks.append(Check("design_variables_consistent", not bad and len(design_vars) > 0,
                        "; ".join(bad) or f"{len(design_vars)} design variables"))

    allowed = {"netlist.cir"} | {Path(a).name for a in allowed_includes} | set(allowed_includes)
    incs = parse_includes(netlist) + [i for i in parse_includes(tb) if i != "netlist.cir"]
    forbidden = [i for i in incs if i not in allowed and Path(i).name not in allowed]
    checks.append(Check("includes_allowed", not forbidden, f"not allowed: {forbidden}" if forbidden else "ok"))

    models = parse_models(netlist)
    used = mosfet_models(netlist)
    undefined = sorted(used - models) if not allowed_includes else []
    checks.append(Check("models_defined", not undefined,
                        f"undefined MOSFET models: {undefined}" if undefined else f"models: {sorted(used) or 'none'}"))

    low_tb = tb.lower()
    checks.append(Check("testbench_protocol",
                        ".include netlist.cir" in low_tb and ".control" in low_tb and "quit" in low_tb,
                        "tb_smoke.cir must '.include netlist.cir' and have a .control block ending with 'quit'"))
    return checks


def simulation_checks(sim: SimResult, sanity: list[dict], targets: list[dict]) -> list[Check]:
    checks = [Check("simulation_ran", sim.ok,
                    f"ngspice rc={sim.returncode}" + (f", fatal: '{sim.fatal}'" if sim.fatal else ""))]
    for s in sanity:
        n = str(s.get("name", "")).lower()
        v = sim.measures.get(n)
        lo, hi = s.get("min"), s.get("max")
        ok = v is not None and (lo is None or v >= lo) and (hi is None or v <= hi)
        checks.append(Check(f"sanity:{n}", ok, f"value={v} expected in [{lo}, {hi}] ({s.get('why', '')})"))
    if not sanity:
        checks.append(Check("sanity_declared", False, "the topology agent must declare >= 1 sanity check"))
    missing = [t["name"] for t in targets if t["name"].lower() not in sim.measures]
    checks.append(Check("targets_measured", not missing,
                        f"not measured at the initial point: {missing}" if missing else "all targets measured",
                        blocking=False))
    return checks
