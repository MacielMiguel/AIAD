# Single-stage cascode OTAs (telescopic and folded cascode)

## Telescopic cascode
- Highest GBW per unit power and lowest noise: only two current branches (differential), one
  dominant pole at the output, naturally stable (no Miller compensation; CL compensates).
- DC gain ~ (gm*ro)^2 / 2, typically 60-80 dB with long channels.
- Main limitation: output swing. With 5 stacked devices the swing is about
  VDD - 5*Vdsat (differential version) which is often too small below 1.8 V. The input common
  mode range is also narrow.
- Usually fully differential: requires a common-mode feedback (CMFB) circuit, which is an extra
  block the architect must list.

## Folded cascode
- Larger input common-mode range and output swing than telescopic, still single stage.
- About 2x the current of a telescopic for the same gm (the folding branch), and more noise.
- DC gain ~ gm1 * (Rout_up || Rout_down), typically 60-75 dB; gain boosting can add 20-40 dB.

## Choosing between one and two stages for an ADC residue amplifier
- Required gain A0 >= 2^(N+1)/beta (see the cyclic ADC budgeting note). For N = 10 and
  beta = 0.5 that is about 72 dB: reachable by a gain-boosted single stage or by a two-stage OTA.
- If the supply is low (<= 1.8 V) and the residue swing is large, prefer two stages.
- If speed per watt dominates and the swing is small, prefer a (gain-boosted) telescopic.

## Sanity checks
Same principle as for the two-stage OTA: unity DC feedback, output tracks the common mode,
gain > 20 dB. A fully differential version additionally needs its output common mode checked
(CMFB working).
