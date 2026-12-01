# Finite-temperature SSE

The public research task `quantum_thermodynamics` accepts
`quantum_method: "sse"` (aliases `qmc`, `directed_loop`) or `backend: "sse"`.
The computation samples stochastic-series-expansion operator strings and
periodic imaginary-time worldlines; it does not substitute ED results.

Example settings for an exported retained binary model:

```json
{
  "quantum_method": "sse",
  "supercell_shape": [8, 1, 1],
  "temperatures": [0.5, 1.0, 2.0],
  "observable_id": "magnetic_moment",
  "component": "z",
  "order_momentum": [0.5, 0, 0],
  "correlation_pairs": [[0, 1], [0, 4]],
  "chains": 4,
  "burn_in": 1000,
  "sweeps": 10000,
  "measurement_interval": 1,
  "seed": 47
}
```

Temperatures use the model energy units with Boltzmann's constant set to one.
The finite graph preserves periodic-image multiplicities. There is no ED
Hilbert-dimension restriction. `max_memory_mb` bounds operator compilation,
operator strings, samples, chain diagnostics and serialized retained blocks.

## Verified classes

The compiler checks the complete supplied onsite and pair matrices. Local
dimension two names a computational basis, not a physical spin. General real
pair diagonals plus exchange between `01` and `10`, with real diagonal onsite
matrices, use heat-bath directed loops including bounce. A site-sign gauge is
solved on the actual finite periodic graph. An inconsistent exchange cycle
reports a sign problem; an odd antiferromagnetic periodic chain is an example.

Real transverse onsite matrix elements select the transverse-Ising cluster
rules. Then each onsite diagonal must be a scalar, and every pair must be
diagonal with entries `[a,b,b,a]`. Mixed transverse and exchange vertices,
longitudinal fields in this cluster route, complex matrices, and other pair
offdiagonal entries are unsupported. Unsupported weak terms are retained and
rejected, never silently discarded. Finite-image terms on identical supports
are summed before these checks.

Ordinary bilinear spin models require an explicit `spin: 0.5`. Their complete
exchange tensors are represented by spin matrices in the global Cartesian
frame and pass the same vertex/sign checks. This route measures physical
spin z in hbar units. Retained models require an explicit observable ID and
component from `local-observables/v1`; the selected matrices must be diagonal
in the supplied basis. Without a selection only energy and heat capacity are
reported. No magnetic moment is inferred from the local dimension.

## Estimators and evidence

The Hamiltonian is represented as its recorded scalar offset minus a sum of
positive-semidefinite, entrywise nonnegative local kernels. The expansion
order has a positive mixture-of-Poisson distribution. The mean is bounded by
inverse temperature times the sum of kernel spectral norms, permitting a
fixed string cutoff with a recorded Poisson upper-tail bound (default at most
1e-12). This bounds omitted partition weight, not an arbitrary unbounded
observable's absolute error. It is independent of the observed maximum order.

Energy includes the exact scalar offset. Heat capacity uses expansion-order
variance minus mean order. Magnetic susceptibility uses the connected
imaginary-time Kubo estimator, including nonconserved moments in transverse
fields. Equal-time moment pairs, order-parameter second/fourth moments and
the explicitly defined Binder cumulant are also available. Requested moments
are normalized by the number of sites carrying their supplied operators;
energy and heat capacity use the total physical site count.

Every temperature uses fresh initial states and independent RNG streams for
at least two chains. All sufficient statistics undergo autocorrelation,
effective-sample, and split-chain Rhat checks. A numerically frozen statistic
is accepted only if its constancy is established from its operator. Blocks
are at least ten estimated autocorrelation times, never cross chain
boundaries, and must number at least eight per chain. Nonlinear errors use a
delete-one-block jackknife. Final incomplete blocks are excluded consistently
from both estimates and retained resampling data. Failing checks produce
`inconclusive`, with actual samples and failure reasons retained.

Each grid row exports `mc-independent-blocks/v1` second/fourth order moments
with block lengths, independent chain seeds and normalization, for subsequent
finite-size resampling. `thermodynamics_v1` provides common energy, heat
capacity and susceptibility fields. Entropy is explicitly unavailable.
These diagnostics are evidence, not a proof of equilibration or a claim
about the thermodynamic limit. Local heat-bath directed loops may have many
bounces; slow runs require more sampling or a more efficient future update.

References for the SSE weights, linked-vertex construction and Kubo estimator:
[Sandvik lecture notes](https://www.cond-mat.de/events/correl19/manuscripts/sandvik.pdf),
[Syljuåsen and Sandvik directed loops](https://arxiv.org/abs/cond-mat/0202316),
[Sandvik transverse-Ising SSE](https://arxiv.org/abs/cond-mat/0303597).
