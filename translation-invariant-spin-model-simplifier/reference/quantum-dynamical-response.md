# Finite-cluster dynamical response

Use the research `quantum_low_energy` (ED) or `quantum_ground_state_dmrg`
(MPS) action on a retained-local model containing explicit
`physical_observables`. Supply the optional `settings.dynamics` object:

```json
{
  "observable_id": "magnetic_moment",
  "component": "z",
  "momenta": [[0.25, 0, 0]],
  "frequency_grid": [0, 0.1, 0.2, 0.3, 0.4],
  "broadening": {"kind": "lorentzian", "gamma": 0.05},
  "convergence_tolerance": 0.000001,
  "lanczos_steps": 128,
  "lanczos_tolerance": 0.000000000001
}
```

For MPS replace the two Lanczos settings with `time_step`, `time_steps`,
`maxdim`, `cutoff` and `truncation_tolerance`. MPS response
currently accepts finite periodic chains with supercell shape `[L,1,1]` and
multiple basis sites. It runs a fresh variational DMRG ground state followed
by actual ITensorMPS local-gate time evolution; it does not substitute ED dynamics.
Ordinary spin-only payloads must first explicitly declare retained matrices
and physical observable matrices; unsupported task/backend combinations are
rejected instead of silently ignoring the response request.

Output is `calculation.observables.dynamic.response`, schema
`dynamical-response/v1`. Frequencies and Lorentzian half-width gamma are in
the input Hamiltonian energy unit; time is in hbar divided by that energy unit.
No physical spin or magnetic moment is inferred from the local dimension.

## Definition and normalization

The Fourier operator is
`O(q)=sum_r exp(-2*pi*i*q.r) O_r/sqrt(N_measured)`, including basis positions.
Momenta use primitive reciprocal-lattice coordinates and N_measured counts
only sites where the chosen operator was supplied. The connected seed is
`|f>=(O(q)-<O(q)>)|ground>`. The spectral response is
`<f|delta(omega-H+E0)|f>` and its integral over all frequencies equals
`<O(q)^dagger O(q)>-|<O(q)>|^2`. It describes one returned pure ground state;
transitions within a degenerate ground space may remain at zero frequency.

Each logical `O_r` includes its supplied onsite matrix and every ordered
`bond_corrections` matrix. The Fourier phase follows the declared `anchor`,
including its fractional basis position; both endpoints remain in the actual
operator action. Corrections do not increase `N_measured`. Onsite/pair matrices
are merged on their actual finite support with compensated sums. Exact identity
factors and scalar offsets, including scalars formed only after different
anchors are combined, are separated before connected subtraction. The returned
`identity_offset` and `centered_expectation` preserve that distinction; the
reported `expectation` includes both. Integer cells stay separate from fractional
positions while phases are evaluated modulo one turn, without snapping a small
nonzero momentum to zero.

ED dynamics currently uses the full finite product space. Charge/irrep-restricted
response still needs explicit source and target channels and is rejected by
those routes; a charge-changing operator is never projected back into its source
sector as a substitute. This response is at zero temperature; finite-temperature
static measurements have a separate contract.

ED applies the complete finite Hamiltonian to Krylov vectors, performs two
passes of reorthogonalization, diagonalizes the tridiagonal projection and
forms its positive-weight Lorentzian poles. The projected weight is compared
with the independent connected equal-time contraction. That identity alone
does not establish convergence: finite iteration results additionally compare
the last two Krylov truncations on the requested broadened grid. Exact Krylov
breakdown is accepted; insufficient iterations remain inconclusive. The
preflight includes stored Krylov vectors, eigensystems and serialized spectra.

## MPS time and frequency checks

Apply the complete Fourier observable as an MPO to the final DMRG state,
subtract its expectation and evolve that seed using a symmetric second-order
product of every full onsite/pair gate. Each gate is the matrix exponential of
the original retained operator with half a time step; apply the gates forward
then in reverse order. Nonadjacent pairs are made contiguous by ITensorMPS site
moves and returned to the original order. This permits entanglement to grow
from product seeds, including across nonlocal bonds. Return `C(t)=exp(i*E0*t)<f|exp(-i*H*t)|f>` on the fine grid. Both dt and dt/2
evolutions run from the same seed. Check their agreement, norm and energy
drift and the actual norm squared discarded by each gate (including site moves). The exact MPO
second moment independently checks the seed norm. Ground-state convergence
also gates response convergence.

The frequency result evaluates
`Re integral_0^T exp((i*omega-gamma)*t) C(t) dt / pi` by trapezoid quadrature.
Compare the coarse and fine transforms, and report the omitted-time bound
`C(0)*exp(-gamma*T)/(pi*gamma)` for exact unitary evolution from the supplied
variational seed. A short time window can have converged time evolution while
the broadened frequency response remains inconclusive. Product-formula and truncation errors
are checked separately; the exponential bound does not certify those errors.
The MPS workspace estimate includes initial/evolving states, exact operator
application, gate workspaces, raw and summarized time data and the stored output.
For corrected probes it additionally bounds the response MPO width across every
MPS cut and the exact connected seed before constructing the MPO. All support
indices are remapped under `mps_order`, preserving their matrix tensor-factor
order. No new fixed site-count cap is imposed.

## Harmonic corrected weights

The GSWT `spectral_weights` route accepts the same anchored corrections. It
assembles their Fourier supports before contracting spectator reference rays
and rotating local frames. Translated endpoints retain their magnetic-cell
image phase, including endpoints without their own measured onsite observable.
It then keeps the linear creation/annihilation vertices at both endpoints.
The result explicitly has `scope: connected_linear_one_boson_zero_temperature`;
elastic order and quadratic/multiboson response are excluded from both the bands
and the independent harmonic equal-time sum rule. The budget includes copied
pair matrices per magnetic cell as well as the harmonic eigensystems and output.

Before evolution, sum the spectral range of every local Hamiltonian term with
its finite-cell multiplicity. This upper-bounds the full Hamiltonian bandwidth.
Require `dt*(bandwidth_bound+max(abs(frequency_grid))) < pi`; both the signal
and Fourier kernel must be resolved on the coarse grid. Step halving alone
would not detect a frequency that aliases on both grids.

Neither backend renormalizes a finite frequency window to the full sum rule.
Lorentzian tails outside that window are real missing weight; the returned
finite-grid integral makes this visible. All results concern the reported
finite periodic cluster, not a thermodynamic-limit spectrum.

Implementation reference: installed ITensorMPS `src/abstractmps.jl`,
`product(o::ITensor, psi::AbstractMPS, ...)`, and the official source at
https://github.com/ITensor/ITensorMPS.jl and the official time-evolution tutorial
https://itensor.github.io/ITensorMPS.jl/stable/tutorials/MPSTimeEvolution.html .
The gate method was selected after a
real nonlocal hopping/product-seed regression showed that unexpanded two-site
TDVP could freeze while passing step-halving and conservation checks.
