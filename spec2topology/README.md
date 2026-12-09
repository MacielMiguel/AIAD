# spec2topo

**From an analog specification in Markdown to a verified, sizable topology netlist, with LLM agents and free tools.**

`spec2topo` is the front end of an agentic analog design flow. It reads a specification
written by a human, derives block-level requirements, builds an executable reference model,
chooses a circuit topology for each analog block and hands a validated package to the next
group of agents (sizing, verification, layout).

```
spec.md ─► A1 Knowledge (RAG + lessons) ─────────────── feeds every stage below
           A2 Spec analyst     ─► ir.json            (system targets, parameters)      [human gate]
           A3 System architect ─► architecture.json  (blocks + budgets as expressions) [human gate]
           A4 Reference model  ─► reference_model.py + vectors.json + paper feasibility
                 └─ a system target missed on paper ─► back to A3 (once)
           A10 Topology        ─► netlist.cir + tb_smoke.cir, checked with ngspice
                 └─ a check fails ─► repair loop (bounded)
                                  ─► handoff/<block>/handoff.json  ──► sizing agents
```

The stage numbers follow the 17-agent reference architecture of the project (A0 orchestrator,
A1 knowledge, A2 analyst, A3 architect, A4 reference model, A5-A9 digital, A10-A14 analog,
A15 mixed-signal integration, A16 sign-off). This repository implements **A1, A2, A3, A4 and
A10** plus a minimal orchestrator.

## Design principles

| Principle | Where |
|---|---|
| The LLM proposes, deterministic tools decide. No stage passes on the model's word. | `spice.py`, `safeeval.py`, `sandbox.py` |
| The LLM reasons, Python computes: budgets are expressions evaluated by a safe AST evaluator. | `stages/architect.py` |
| One narrow job per LLM call, small prompts (the free Gemma 4 tier caps input at about 16k tokens/minute). | `prompts.py`, `stages/` |
| Every output is checked; failures go back to the model with the exact reason, a bounded number of times. | `stages/__init__.py::ask_json`, `stages/topology.py` |
| Human gates where decisions are expensive to undo: review `ir.json` and `architecture.json`, then resume. | `--stop-after`, `--from-ir`, `--from-architecture` |
| Everything is traceable: knowledge sources, tokens, repairs, hashes of handed-off files. | `trace.json`, `handoff.json` |

## Quick start

Requirements: Python 3.10+, [ngspice](https://ngspice.sourceforge.io/) (version 42+ recommended).

```bash
sudo apt install ngspice                      # macOS: brew install ngspice
git clone https://github.com/<your-user>/analog-spec2topology.git
cd analog-spec2topology
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q                                     # offline: recorded LLM answers + real ngspice

cp .env.example .env                          # paste your key from https://aistudio.google.com/apikey
set -a; source .env; set +a
spec2topo doctor
spec2topo run examples/specs/cyclic_adc_residue_stage.md
```

Each run writes `runs/<spec>-<timestamp>/`:

| File | Content |
|---|---|
| `ir.json` | A2: system parameters and targets, assumptions, open questions |
| `architecture.json` | A3: blocks, pins, targets with expressions and evaluated values, traceability |
| `reference_model.py`, `vectors.json` | A4: golden model and expected outputs |
| `topology/<block>/iterN/` | A10: every attempt (answer, netlist, testbench, ngspice log) |
| `handoff/<block>/` | **the package for the next agents** (see [docs/handoff.md](docs/handoff.md)) |
| `report.md`, `summary.json`, `trace.json` | readable report, machine summary, every LLM/tool call |

## Usage

```bash
# Human gates: stop, review/edit the JSON, resume
spec2topo run spec.md --stop-after ir
spec2topo run spec.md --from-ir runs/<run>/ir.json --stop-after architecture
spec2topo run spec.md --from-ir ir.json --from-architecture architecture.json

# Other models / providers
spec2topo run spec.md --model gemma-4-26b-a4b-it          # Gemma 4 MoE (faster)
spec2topo run spec.md --provider ollama --model gemma4    # local, no quota, nothing leaves the machine
spec2topo run spec.md --thinking high                     # Gemma 4 thinking (more tokens)

# A PDK instead of generic level-1 models
spec2topo run spec.md --pdk-config examples/pdk/sky130.example.json

# Inspect stage A1 (what the agents will read)
spec2topo kb-search "miller compensation phase margin"
```

Rate limits: the client predicts the free-tier quota (defaults 30 requests/min, 16k input
tokens/min, 14.4k requests/day, as reported by users in 2026) and honours the server's
`retryDelay` on HTTP 429. The limits of your own project are shown in Google AI Studio;
override with `--rpm/--tpm/--rpd` or the `SPEC2TOPO_*` variables.

## The stages

- **A1 Knowledge** (`knowledge.py`, `knowledge/`): BM25 retrieval over Markdown notes (tool
  rules, topology library, budgeting methods), plus `lessons.jsonl`, written automatically
  when a repair loop fixes something and retrieved in later runs. Extend the knowledge base
  with a pull request.
- **A2 Spec analyst** (`stages/analyst.py`): Markdown to IR. Every requirement must become a
  numeric target; ambiguities become open questions.
- **A3 System architect** (`stages/architect.py`): partitions the analog part into blocks and
  writes each block target as an expression of the IR parameters, e.g.
  `dc_gain_db >= 20*log10(1.2*2**(N_bits+1)/beta)`. The code evaluates every expression and
  checks that every system target is traced to block targets.
- **A4 Reference model** (`stages/reference.py`): a Python golden model with test vectors and a
  `predicted_metrics()` hand analysis. It runs in an isolated subprocess. If the worst-case
  budgets miss a system target on paper, A3 is asked to revise them.
- **A10 Topology** (`stages/topology.py`): chooses a topology, writes `netlist.cir`
  (`.subckt` + `.param` design variables) and `tb_smoke.cir`, and must pass deterministic
  checks: pins in the specified order, consistent design-variable ranges, allowed includes,
  defined models, operating point converges, and agent-declared sanity checks that fail on a
  broken circuit (e.g. the output must track the common mode under unity DC feedback, which
  catches inverted polarity). Meeting the targets is left to the sizing agents; the values at
  the initial point are recorded.

More detail: [docs/architecture.md](docs/architecture.md).

## Example (recorded run used by the tests)

Spec: residue stage of a 10-bit, 10 MHz cyclic ADC (`examples/specs/cyclic_adc_residue_stage.md`).

1. A3 first budgets the OTA at 66.7 dB / 46 MHz (it forgot the half-LSB `+1`).
2. A4 predicts gain and settling errors of about 9.8e-4 against a 4.9e-4 limit, so the
   budgets go back to A3, which corrects them to 74.3 dB / 61.2 MHz with 20 % margin.
3. A10 proposes a two-stage Miller OTA with swapped inputs; ngspice shows the output stuck
   0.88 V away from the common mode; the repair swaps the inputs; the lesson is stored.
4. Handoff: 10 design variables, initial point 80.5 dB, 75 MHz, 90 deg, 0.26 mW.

These answers are recorded fixtures, not a measurement of Gemma 4's quality. Run the real
provider to measure success rate, repairs and tokens per block.

## Limitations

- Generic level-1 models by default: first-order only. Use a PDK config for real devices.
- The sandbox for generated Python is an isolation measure, not a security boundary; run the
  tool in a container for untrusted specifications.
- Single-ended smoke testbenches; fully differential blocks need a CMFB check.
- The agent may still change an element the spec imposes; this is only guarded by prompts.

## Project layout

```
src/spec2topo/        package (cli, pipeline, stages/, llm/, spice.py, knowledge.py, handoff.py)
src/spec2topo/schemas/handoff.schema.json   contract with the downstream agents
knowledge/            stage A1 knowledge base (Markdown)
examples/             specifications and a PDK config example
tests/                unit and end-to-end tests (recorded LLM + real ngspice)
docs/                 architecture and handoff contract
```

## License

MIT, see [LICENSE](LICENSE).
