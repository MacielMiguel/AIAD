# Handoff contract (A10 -> sizing / verification agents)

One folder per analog block: `runs/<run>/handoff/<block>/`. The manifest `handoff.json`
follows [`src/spec2topo/schemas/handoff.schema.json`](../src/spec2topo/schemas/handoff.schema.json)
(JSON Schema 2020-12, `schema_version` "1.0") and is validated before it is written.

## Files

| File | What it is | How the next agents use it |
|---|---|---|
| `netlist.cir` | `.param` design variables, models (or PDK lines), `.subckt <block> <pins>` | Change only the `.param` values (sizing) |
| `tb_smoke.cir` | `.include netlist.cir`, supplies, load, `.control` measuring every target | Starting testbench; extend for corners / Monte Carlo |
| `reference_model.py` | Golden model of the system (`PARAMS`, `model()`, `TEST_VECTORS`, `predicted_metrics()`) | Oracle for verification |
| `vectors.json` | Inputs and expected outputs computed by the model | Regression vectors |
| `architecture.json` | All blocks with evaluated budgets and the evaluation environment | Context, re-budgeting |
| `handoff.json` | Manifest (below) | Entry point |

## Manifest fields

| Field | Meaning |
|---|---|
| `status` | Always `ready_for_sizing` (a failing block produces no handoff) |
| `block` | `name`, `subckt`, ordered `pins`, `pin_descriptions`, `role`, `topology`, `rationale`, `alternatives_considered`, `test_conditions` |
| `technology` | Process, `vdd`, `vss`, temperatures |
| `design_variables` | `name`, `initial`, `min`, `max` (SI numbers), `unit`, `description`: the sizing search space |
| `targets` | `name`, `min`, `max` (evaluated), `min_expr`/`max_expr` (how they were derived), `unit`, `measure`, `rationale` |
| `initial_performance` | Target values measured by `tb_smoke.cir` at the initial sizing |
| `sanity` | Every deterministic check run by A10, all blocking checks passed |
| `system_traceability` | Which system targets this block serves |
| `assumptions`, `open_questions` | Carried over from A2/A3, to be resolved by a human |
| `files`, `sha256` | Relative paths and SHA-256 of every file (detect accidental edits) |
| `provenance` | LLM model, number of topology iterations, SHA-256 of the spec, knowledge sources used |

## Rules for the receiving side

1. Verify the hashes before using the files.
2. Keep the pin order of the `.subckt`: parent netlists depend on it.
3. A target name equals the name printed by ngspice in `tb_smoke.cir` (`<name> = <value>`).
4. If a target is impossible to reach within the design-variable ranges, report it upstream
   (to A3 for re-budgeting, or to A10 for a different topology) instead of relaxing it.
