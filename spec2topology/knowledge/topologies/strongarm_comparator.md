# StrongARM latch comparator (dynamic comparator)

## When to use
Sub-ADC comparators of pipeline, cyclic and SAR ADCs: no static power, rail-to-rail outputs,
fast regeneration. In a 1.5-bit/cycle cyclic ADC the redundancy (RSD) tolerates comparator
offsets up to about +/- Vref/4, so small devices and no offset calibration are usually enough.

## Structure
- Clocked tail NMOS (clk), input pair M1/M2, cross-coupled inverters (NMOS + PMOS) forming the
  latch, PMOS reset switches pulling the internal nodes and outputs to VDD while clk is low.
- Outputs are usually followed by an SR latch or inverters to hold the decision.

## Design variables
W/L of the input pair, latch devices, tail device, reset switches; optional load capacitances.

## Smoke testbench (transient)
- Clock: PULSE with explicit rise/fall times (e.g. 50 ps) to avoid "timestep too small".
- Apply a small positive differential input (e.g. +10 mV) then a small negative one in two
  separate clock cycles and sample the outputs at the end of each evaluation phase.
- Sanity checks that must fail for a broken circuit:
  - decision_pos: outp - outn at the end of evaluation with +10 mV input > 0.5*VDD.
  - decision_neg: outp - outn with -10 mV input < -0.5*VDD.
  - reset_ok: both outputs above 0.9*VDD at the end of the reset phase.
- Targets usually measured: delay (clock edge to 50 % of output split), energy per
  comparison (integral of the supply current over one period times VDD), input-referred offset
  (Monte Carlo, done later by the verification block).
