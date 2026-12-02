# Finite-temperature SSE

The public research task `quantum_thermodynamics` accepts
`quantum_method: "sse"` (aliases `qmc`, `directed_loop`) or `backend: "sse"`.
The computation samples stochastic-series-expansion operator strings and
periodic imaginary-time worldlines; it does not substitute ED results.

Example settings for an exported retained model with supported vertices:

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
It also preflights local-charge metadata, input decoding and model-hash copies.

## Parallel execution and checkpoints

`workers` selects the number of spawn processes (default 1), capped at the
number of independent chains. Chain seeds and output order do not depend on
worker scheduling. The memory preflight includes concurrent parent/worker
plans, samples and communication buffers; interpreter/library baseline RSS is
reported separately by benchmarks. Parallel execution does not change sample
counts, equilibration checks or error estimation.

To save progress, add settings such as:

```json
{
  "workers": 4,
  "checkpoint_dir": "/absolute/path/to/new-sse-run",
  "checkpoint_interval": 100,
  "resume": false
}
```

These are added to the normal SSE physics/sampling settings. Checkpoints are
saved after complete closed-worldline sweeps, every `checkpoint_interval`
sweeps and at each chain's completion. They include the RNG, operator string,
local states, recorded samples and accumulated diagnostics. Atomic replacement
preserves the last completed checkpoint if a write is interrupted. There is no
automatic walltime cutoff and no checkpoint I/O unless a directory is supplied.

Run the same request with `resume: true` to continue. A completed chain is
loaded without further sweeps. Worker count and checkpoint interval may change;
the compiled model, sampling target, source files and Python/NumPy versions
must match. Changing temperatures or increasing sweeps requires a new directory
in this version. Incompatible, corrupt or over-budget checkpoints are errors,
not instructions to silently restart. Array headers are checked before loading
data; a content checksum and full vertex/periodic-trace validation apply even
to already completed chains. Counts, cache keys and RNG state are validated too.
Checkpoints contain no Python pickle objects. Directory and individual
chain locks prevent concurrent writes, including a worker surviving its parent.
Resume is supported on platforms providing POSIX file locks.

`quantum_finite_size` binds the complete size list in a parent manifest and uses
a distinct `size-LxLyLz` subdirectory per requested shape. Resume can initialize
sizes from that same list that had not started when the job was interrupted.
For the generic thermal `auto` route, put these controls in `sse_settings`;
they are rejected if auto selects another backend, so checkpoint/parallel
requests are not silently ignored. The explicit SSE public route takes them
directly. Output `execution` records the effective workers and checkpoint identity.

## Verified classes

The compiler checks the complete supplied onsite and pair matrices. Local
dimension names a computational basis, not a physical spin. For dimension two,
general real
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

For higher local dimensions, or when `sse_charges` is supplied, multivalued
directed worms use a **nondegenerate additive integer charge**. The full finite
Hamiltonian must conserve this charge, and each local state at a site must have
a different label. The compiler checks forbidden transitions including exact
cancellation between supplied terms. It then solves local real basis phases
of +1/-1 and verifies that every transformed offdiagonal Hamiltonian entry is
nonpositive. Failure of this restricted gauge search is not a proof that no
other representation can remove a sign problem.

The default candidate charge is the basis digit 0,1,...,d-1. This candidate is
verified against the complete Hamiltonian and is never interpreted as physical
spin. For a reordered three-level basis, for example, add:

```json
"sse_charges": [{"name": "Q", "local_values": [0, -1, 1]}]
```

Exactly one definition is supported; `values_by_site` and `values_by_basis`
are alternative layouts. Labels must be integers (rescale half-integers
explicitly), distinct on each site, and must **omit `total`**. These labels
guide the updates; the simulation still samples the full Gibbs ensemble.
This is different from a fixed-charge MPS request. There is no local-dimension,
site-count or width cutoff apart from validated input and memory resources.

This route covers, for example, suitable spin-one / spin-three-halves exchange
and multicolor permutation matrices, including transitions beyond adjacent
digits. Complex matrices, degenerate charge labels, and arbitrary uncharged
multilevel vertices require another solver. Merely finding nonnegative matrix
entries does not validate a worm construction. Explicit SSE requests refuse
unsupported models; generic `quantum_method: "auto"` can use TPQ or MPS instead.
For that generic route put explicit labels in `sse_settings.sse_charges`.

Ordinary bilinear spin models require an explicit positive integer or
half-integer `spin`. Their complete
exchange tensors are represented by spin matrices in the global Cartesian
frame and pass the same vertex/sign checks. This route measures physical
spin z in hbar units. Retained models require an explicit observable ID and
component from `local-observables/v1`; the selected matrices must be diagonal
in the supplied basis and may depend nonlinearly on the local digit. Bond-dressed
response operators are not yet supported by this estimator and are explicitly
refused; exact/TPQ/MPS static measurements support them. Without a selection only energy and heat capacity are
reported. No magnetic moment is inferred from the local dimension.
Local values, update increments and imaginary-time moment sums retain floating
point compensation, so cancelling large moments do not lose small contributions
when the periodic trace is read from a different cut.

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
Multilevel scattering tables are memoized within the memory budget; reaching
that budget disables further caching without changing or truncating the Markov
chain. Each closed update verifies linked digits and the periodic trace.

Multilevel implementation checks, independent QuSpin/MPS comparisons and
measured scaling results are recorded in the
[F3 benchmark audit](../../docs/superpowers/validation/2026-12-02-multilevel-sse/README.md).

References for the SSE weights, linked-vertex construction and Kubo estimator:
[Sandvik lecture notes](https://www.cond-mat.de/events/correl19/manuscripts/sandvik.pdf),
[Syljuåsen and Sandvik directed loops](https://arxiv.org/abs/cond-mat/0202316),
[Sandvik transverse-Ising SSE](https://arxiv.org/abs/cond-mat/0303597).
