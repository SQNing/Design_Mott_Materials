# Explicit conserved charges for MPS

Retained levels can carry explicitly supplied additive integer charges. The
charge operator must be diagonal in the supplied local basis; local dimension
alone never implies a physical spin or particle number. Complete onsite/pair
Hamiltonian matrices are checked before using ITensor QN blocks. This extends
the ordinary spin backend's existing `sz_total` option to retained multiplets.

For `quantum_ground_state_dmrg`, a spin-one basis ordered as -1, 0, +1 can use:

```json
{
  "supercell_shape": [64, 1, 1],
  "charge_sectors": [{"name": "Sz", "local_values": [-1, 0, 1], "total": 0}],
  "dmrg_maxdim": 128,
  "dmrg_sweeps": 16,
  "max_memory_mb": 8192,
  "observables": ["local_density_matrices", "physical_observables"]
}
```

These are example numerical controls, not recommended universal convergence
settings. DMRG minimizes energy within the requested sector; it does not prove
that another sector has higher energy. Compare sectors explicitly when needed.
The optional `dmrg_noise` density-matrix perturbation can help expand a stuck
variational subspace. It defaults to zero and is disabled for the final three
sweeps. Energy stability alone is insufficient: inspect variance and truncation
as well, and compare independently initialized or refined runs when necessary.

Each record chooses exactly one layout: `local_values` shared by every site,
`values_by_site` in original finite-cluster site order, or `values_by_basis`
repeated in the unit-cell basis order. Multiple records impose simultaneous
charges. Values and totals are integers; rescale half-integer labels explicitly.
Charge origins and common divisors are normalized internally and reported along
with the original totals. The installed ITensors QN representation supports at
most four named charges; this is a backend constraint, not a site-number cap.

## Two different thermal ensembles

For `quantum_thermodynamics`, the following requests mean different traces:

```json
{
  "quantum_method": "mps",
  "supercell_shape": [32, 1, 1],
  "betas": [0.0, 0.5, 1.0],
  "conserved_charges": [{"name": "Sz", "local_values": [-1, 0, 1]}],
  "mps_maxdim": 64,
  "max_memory_mb": 8192
}
```

`conserved_charges` uses QN blocks for the **full Gibbs trace** over all physical charge
sectors. Its fused physical/ancilla index carries the difference of their charges.
The infinite-temperature state is a product of local Bell states. No physical
total is fixed; supplying `total` in this setting is an error.

Replace `conserved_charges` with `charge_sectors` and add `total` to every record
to compute the **fixed physical-charge trace**. An exact dynamic program counts
the selected states and constructs their uniform canonical Bell MPS, without
enumerating the Hilbert basis. The initial partition function is the dimension
of that sector. Its initial exact bond dimension must fit `mps_maxdim`; otherwise
preparation refuses the request rather than truncating the requested ensemble.

An `auto` thermal request containing either charge setting selects MPS explicitly.
It never silently falls back to an unrestricted exact, TPQ or SSE ensemble. These
charge controls are currently unsupported by the exact/TPQ thermal entrypoint.
The lower-level `solve_local_purification` interface also accepts mixed local
dimensions, open edges and arbitrary onsite/pair matrices with explicit factors.

## Measurements and resources

The complete Hamiltonian must conserve every supplied charge. Forbidden matrix
elements are summed on their exact supports, including hidden onsite pieces of
pair terms. Weak symmetry-breaking terms are not hidden behind a norm tolerance.
Only when their complete sum is the zero operator are those term pieces removed
to form individually conserving MPO/gate inputs.

Within a fixed-charge state or a symmetry-invariant Gibbs ensemble, nonneutral
operator expectations vanish. The compiler keeps the neutral part of each
**complete query** after forming correlation products and bond-dressed sums.
For example, two individually nonneutral factors can have a nonzero neutral
correlation. Off-diagonal density entries within degenerate local charge labels
remain measurable. Cross-charge dynamics is not connected on this MPS route and
is refused; use a supported unrestricted route for that task.

Outputs distinguish `full_gibbs` from `fixed_charge`, retain the charge certificate,
and report actual MPS/MPO tensor bytes, nonzero block counts and achieved bond
dimensions. Tensor bytes include tensor/index metadata but exclude temporary
contractions and the Julia runtime; they are not peak process memory. Conservative
preflight estimates still charge a dense upper bound and may exceed actual QN
storage. Users control the memory budget, bond dimension and refinement settings.
There is no new site-number, strip-width or Hilbert-dimension cutoff. Entanglement,
MPO width, available memory and verified convergence still determine useful size.

The canonical initialization follows the ensemble distinction discussed by
[Barthel, PRB 94, 115157 (2016)](https://doi.org/10.1103/PhysRevB.94.115157).
The implementation and benchmark inputs use generic supplied matrices rather
than matching model names or literature identifiers.
