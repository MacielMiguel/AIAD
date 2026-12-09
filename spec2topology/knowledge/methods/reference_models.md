# Writing a behavioral reference model (golden model)

## Purpose
The reference model is the oracle of every later verification step: the sizing and
verification agents compare simulations against its outputs. It must be simple, readable and
deterministic.

## Rules
- Pure Python standard library; fixed random seed if randomness is used.
- Separate the ideal function from the non-idealities, and take every non-ideality from the
  block budgets (worst case), e.g. closed-loop gain G = (1/beta)/(1 + 1/(A0*beta)) with
  A0 = 10**(ota_dc_gain_db/20).
- Settling error after time t with a single pole: exp(-t/tau), tau = 1/(2*pi*beta*GBW).
- Test vectors must include: zero input, both ends of the input range, values just above and
  below each comparator threshold, mid-range values, and a few deterministic pseudo-random points.

## predicted_metrics
Recompute every SYSTEM target from the worst-case block budgets with first-order formulas
(e.g. residue gain error = 1/(A0*beta) + settling error). If a predicted value violates its
system target, the architecture is infeasible on paper and goes back to the architect.
