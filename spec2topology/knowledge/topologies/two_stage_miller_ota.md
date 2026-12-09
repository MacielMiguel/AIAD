# Two-stage Miller-compensated OTA

## When to use
Default choice when the required DC gain is high (60-90 dB) and the output swing must be large
(close to rail-to-rail minus two Vdsat), with a moderate supply (1.2-3.3 V). Typical for the
residue amplifier (MDAC) of pipeline and cyclic ADCs when a single cascode stage cannot reach
the gain at the available headroom. Costs: a compensation capacitor, a second current branch
(power), and a lower GBW for the same power than a single-stage OTA.

## Structure (NMOS input version)
- M8: diode-connected NMOS biased by a current source IBIAS (sets the bias voltage nbias).
- M5: tail current source (mirror of M8).
- M1/M2: NMOS differential pair. M3/M4: PMOS current-mirror load, M3 diode-connected on the
  M1 side. The first-stage output is the drain of M2/M4 (node d2).
- M6: PMOS common-source second stage driven by d2. M7: NMOS current sink (mirror of M8).
- Miller capacitor CC in series with nulling resistor RZ between d2 and out.

Polarity: the second stage inverts. With the mirror diode on the M1 side, the NON-inverting
input `inp` must drive the gate of M2 (the transistor on the first-stage output side) and the
inverting input `inn` the gate of M1. Swapping them makes the amplifier inverting.

## First-order design equations
- DC gain: Av = gm1/(gds2+gds4) * gm6/(gds6+gds7).
- Gain-bandwidth: GBW = gm1 / (2*pi*CC).
- Second pole: p2 ~ gm6 / (2*pi*CL). For about 60 deg phase margin: p2 >= 2.2*GBW, and the
  classic starting point CC >= 0.22*CL (Allen & Holberg).
- Right-half-plane zero at gm6/CC; cancel it with RZ ~ 1/gm6 (or slightly larger to move it to
  the left half plane).
- Slew rate: SR = I5/CC (internal), and I7/CL at the output.
- Saturation of all devices at the common-mode input sets the minimum supply.

## Design variables to expose to sizing
IBIAS, channel length(s), W of M1/M2, M3/M4, M5, M6, M7, M8, CC, RZ.

## Sanity checks for the smoke testbench
- offset_v: with unity DC feedback, v(out) - v(cm) close to 0 (fails if the polarity is wrong or
  a device is off).
- dc_gain_db > 20 dB (the circuit amplifies at all).
- power_w within an order of magnitude of the budget.
