# Residue stage of a 10-bit cyclic ADC (analog part)

## Context
A 10-bit cyclic (algorithmic) ADC reuses one 1.5-bit/cycle stage for every bit. Each cycle the
stage samples its input, a 1.5-bit sub-ADC (two comparators at +/- Vref/4) produces a digit
D in {-1, 0, +1}, and a switched-capacitor MDAC produces the residue
Vres = 2*Vin - D*Vref, which is fed back to the input for the next cycle. The digital RSD
correction and the sequencer are designed by another team and are out of scope here.

## Technology and supplies
- Generic 180 nm CMOS (no PDK available yet), VDD = 1.8 V, VSS = 0 V, 27 C.
- Signal common mode 0.9 V. Reference Vref = 0.5 V (input range +/- Vref around the common mode).

## Timing
- Cycle frequency 10 MHz. Half of each cycle is available for amplification (the other half
  for sampling).

## Capacitors
- Sampling capacitor Cs = 1 pF, feedback capacitor Cf = 1 pF (gain 2).
- Parasitic capacitance at the amplifier input: about 0.1 pF.
- Load during amplification (next sampling network and comparators): 1 pF.

## Requirements
- The relative gain error of the x2 residue amplification must stay below 1/2 LSB at 10 bits,
  i.e. 2^-11.
- The residue must settle within the amplification phase with an error below 2^-11 of its
  final value.
- Power of the residue stage (amplifier and its bias) at most 1 mW.
