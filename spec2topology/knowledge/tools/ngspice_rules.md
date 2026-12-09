# ngspice rules for generated netlists

## Batch mode and measurement protocol
- The tool runs `ngspice -b tb_smoke.cir`. Put every analysis and measurement inside a
  `.control` ... `.endc` block and finish the block with `quit`.
- `meas ac <name> ...`, `meas tran <name> ...` print `<name> = <value>`; the tool parses exactly
  these lines. For derived scalars use `let <name> = <expression>` then `print <name>`.
- Inside `.control`, a measurement threshold can be a vector computed with `let`:
  `let thr = db(dc_gain) - 3` then `meas ac f3db when vdb(out)=thr fall=1`.
- Outside `.control`, a `.meas` statement CANNOT reference another `.meas` result
  ("Undefined parameter" error). Use the `.control` form above.
- Run `op` first: it proves the operating point converges and gives DC values
  (`let vout_dc = v(out)`). Then run `ac`, `tran` or `dc` as needed; each new analysis
  becomes the current plot.
- Phase: `vp(out)` is in radians. Phase margin for a non-inverting open-loop measurement:
  `let pm_deg = 180 + phase_rad*180/pi` with `meas ac phase_rad find vp(out) at=gbw_hz`.
- Supply power: `let power_w = -i(VDD) * <vdd value>` after `op` (current through a voltage
  source is positive when it flows into the + terminal).

## Units and syntax
- Suffixes: f p n u m k meg g t. `m` is milli, `meg` is mega: 1meg = 1e6, 1m = 1e-3.
- Parameters: `.param W1=10u` at top level; use them with braces: `w={W1}`.
- MOSFET line: `M<name> drain gate source bulk <model> w=<W> l=<L>`.
- Subcircuit: `.subckt <name> <pin1> <pin2> ...` ... `.ends <name>`; instance `X<name> <nets> <subckt name>`.
- Comments start with `*` at the beginning of a line, or `;` inline.

## Generic level-1 MOSFET models (when no PDK is given)
Use these cards inside netlist.cir (numbers are representative of a ~180 nm process):

    .model nmos_l1 nmos level=1 vto=0.45 kp=280u lambda=0.08
    .model pmos_l1 pmos level=1 vto=-0.45 kp=70u lambda=0.1

Level 1 has no short-channel effects: results are first-order only. Lambda does not scale
with L in level 1, so increasing L does not increase the intrinsic gain in simulation.

## Biasing an open-loop amplifier in simulation
An open-loop amplifier with 70+ dB of gain cannot be biased by fixing its input: the output
saturates. Close a DC-only unity feedback loop that is open for AC:

    RFB out inn 1G
    CFB inn cm 1        ; 1 F to the common-mode source: AC ground for inn
    VIN inp cm DC 0 AC 1

The output then sits at the common mode at DC, and the AC response from inp to out is the
open-loop gain. Sanity check: `offset_v = v(out) - v(cm)` must be small (e.g. |offset| < 0.1 V).
If the polarity of the amplifier is inverted, this loop becomes positive feedback and the
output goes to a rail: the check fails, which is what we want.

## Common errors
- "singular matrix": a floating node (no DC path to ground) or a loop of voltage sources.
- "timestep too small": discontinuous sources or a badly biased circuit in transient; add
  rise/fall times to PULSE sources.
- "unable to find definition of model": model name typo, or a PDK model used without its `.lib`.
- `meas ... when ... out of interval`: the condition never happens (gain never crosses 0 dB,
  wrong polarity, wrong node name).
