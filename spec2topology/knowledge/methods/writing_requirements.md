# Writing testable analog requirements (for the specification analyst)

## A requirement is a measurement with a limit
Each target needs: an identifier name, a numeric min and/or max, a unit, how it is measured
(analysis, node, frequency or time point) and the operating condition (supply, temperature,
load, corner). "High gain" is not a requirement; "dc_gain_db >= 72 at 10 Hz, CL = 1 pF" is.

## Units
Use SI base units in the IR (Hz, s, F, V, A, W) and say "dB" or "deg" explicitly when used.
Write 10 MHz as 1e7, 1 pF as 1e-12. Parameter names must be valid Python identifiers because
the architect writes expressions with them (f_cycle, C_load, V_fs, N_bits).

## Ambiguity
If the spec gives a typical value and no limit, do not invent a limit: record an assumption
and an open question. If two statements conflict, report it as an open question.

## System vs block
The analyst records SYSTEM targets (what the whole analog function must achieve). Block
targets (op-amp gain, GBW...) are derived later by the architect from these system targets.
