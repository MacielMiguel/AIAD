# Architecture

## Why these stages

| Stage | Problem it solves | Idea it applies |
|---|---|---|
| A1 Knowledge | Small models do not reliably know tool quirks or house rules | Retrieval-augmented generation (Lewis et al., 2020); memory of failures in the spirit of Reflexion (Shinn et al., 2023) |
| A2 Analyst | Specifications are long and ambiguous | A structured intent shared by all later agents, as in Spec2RTL-Agent (NVIDIA, 2025) |
| A3 Architect | System targets must become block targets | Budgeting with closed-form formulas; LLM writes the formula, Python evaluates it |
| A4 Reference | Later verification needs an oracle; infeasible budgets must be caught early | Executable golden model + paper-feasibility check |
| A10 Topology | A netlist that "looks right" may not even bias | LLM proposes, ngspice judges, bounded repair loop (AutoChip-style feedback, Thakur et al., 2023) |

## Data flow and gates

```
spec.md
  └─ A2 ─► ir.json ──────────────── gate 1: a human checks targets, assumptions, open questions
        └─ A3 ─► architecture.json ─ gate 2: a human checks block partition and budget formulas
              └─ A4 ─► feasibility ── fail ─► A3 (once) ─► A4
                    └─ A10 (per block) ─► checks ── fail ─► repair (max --max-repairs)
                                               └─ pass ─► handoff/<block>/
```

Resume after a gate with `--from-ir` and `--from-architecture`; edited files are validated
again before use.

## Validation performed by code (not by the model)

| Stage | Checks |
|---|---|
| A2 | identifiers, numeric parameters, every target has a numeric min and/or max, min <= max |
| A3 | every expression evaluates (whitelisted AST), min <= max, pins are identifiers, every system target is traced to existing block targets |
| A4 | the module defines `PARAMS`, `model`, `TEST_VECTORS`, `predicted_metrics`; >= 8 vectors; finite outputs; a prediction for every system target; predictions within the system limits |
| A10 | `.subckt` present; pins in the exact specified order; every design variable is a `.param` with min <= initial <= max matching the netlist value; only allowed includes; MOSFET models defined; testbench protocol; ngspice runs without fatal errors; every declared sanity check in range; targets measured (informational) |

## LLM layer

`llm/` exposes one call, `generate(system, prompt) -> text + tokens`, with three backends:
Gemini API (Gemma 4 by default), Ollama (local) and a replay backend used by the tests.
The Gemini backend includes a client-side limiter (requests/min, input tokens/min,
requests/day persisted in `~/.spec2topo/usage.json`) and retries on HTTP 429/5xx.

## Extending

- New topology knowledge: add a Markdown file under `knowledge/topologies/`.
- New tool rules: `knowledge/tools/`.
- New stage (e.g. A11 sizing): consume `handoff/<block>/handoff.json`; keep the same pattern
  (narrow prompt, deterministic checks, bounded repair, trace).
