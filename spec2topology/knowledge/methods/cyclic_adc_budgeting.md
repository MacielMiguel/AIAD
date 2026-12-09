# Budgeting a cyclic (algorithmic) ADC residue stage

## Residue transfer (1.5 bit/cycle, MDAC with Cs = Cf)
Vres = (1 + Cs/Cf) * Vin - D * (Cs/Cf) * Vref, with D in {-1, 0, +1}. Ideal gain 2.
Feedback factor during amplification: beta = Cf / (Cs + Cf + Cp); beta ~ 0.5 when Cp << Cf.

## Finite op-amp gain -> gain error
Closed-loop gain G = (1/beta) / (1 + 1/(A0*beta)). Relative gain error ~ 1/(A0*beta).
In a cyclic ADC the same stage is reused every cycle, so its error recirculates; the first
cycle dominates. Keeping the error below 1/2 LSB of the remaining N bits gives
    1/(A0*beta) <= 2**-(N+1)    ->    A0 >= 2**(N+1)/beta
    dc_gain_db >= 20*log10(2**(N_bits+1)/beta)
Example: N = 10, beta = 0.5 -> A0 >= 4096 -> 72.2 dB.

## Settling -> gain-bandwidth
Single-pole closed-loop settling: tau = 1/(2*pi*beta*GBW). Settling to an error of
2**-(N+1) needs t_amp >= tau * ln(2**(N+1)) = tau*(N+1)*ln(2). Hence
    gbw_hz >= (N_bits+1)*log(2) / (2*pi*beta*t_amp)
With the amplification phase t_amp = 1/(2*f_cycle) (half a cycle). Leave margin for slewing
(often 20-30 % of t_amp) and for non-dominant poles: phase margin >= 60 deg.
Example: N = 10, beta = 0.5, f_cycle = 10 MHz -> t_amp = 50 ns -> GBW >= 48.5 MHz.

## Slew rate
The output step can reach the full residue range. If a fraction s of t_amp is allowed for
slewing: SR >= V_step / (s * t_amp).

## kT/C noise -> sampling capacitor
Sampled noise power kT/C. Keeping it below the quantization noise LSB^2/12 with
LSB = V_fs / 2**N gives C >= 12*k*T / LSB^2 (k = 1.380649e-23 J/K, T in K).

## Comparator offset
With RSD redundancy (1.5 bit/cycle), comparator offsets up to +/- Vref/4 are corrected by the
digital logic: the comparator block budget is |offset| < Vref/4 (keep margin, e.g. Vref/8).

## Typical block list for the analog part
- residue amplifier OTA (dominant power and speed), with the switched-capacitor network;
- two comparators of the 1.5-bit sub-ADC;
- sampling switches (bootstrapped if the input swing is large);
- reference buffer (often off-chip or shared).
Digital parts (sequencer, RSD correction) are out of scope of the analog flow.
