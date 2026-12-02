# General harmonic spectral weights

Implemented in `scripts/lswt/general_spectral_weights.py`; connected to the
public research `harmonic_spectrum` / `spin_wave_spectrum` action. This document
supersedes the exploratory G5 notes and their incorrect FM factor of two and
AFM momentum/form-factor normalization.

## Request and result

After saving a stationary classical reference, request:

```json
{
  "action_id": "response", "type": "calculate", "task": "harmonic_spectrum",
  "reference_result": "ground", "reason": "Evaluate supplied magnetic response.",
  "settings": {
    "reduced_momenta": [[0.173, 0, 0]],
    "spectral_weights": {"observable_id": "magnetic_moment", "component": "x"}
  }
}
```

Retained-local models use the supplied `physical_observables` matrices in their
actual local basis. No spin/moment is inferred from dimension. `true` selects
the sole observable and its component trace; multiple observable IDs require
an explicit selection. Ordinary spin models use the spin matrices of the
explicit requested S, observable ID `spin`, in units of hbar.

Results live in `calculation.observables.dynamic.spectral_weights`, with full
complex component tensors, scalar selected weights, frequency-sorted bands,
degenerate-subspace sums, and an independently evaluated equal-time sum rule.
The observables provenance records the saved magnetic cell, harmonic reference
scope, backend and numerical status. The static energy is the classical
reference energy per primitive cell, not a quantum-corrected vacuum energy.

## Momentum and normalization

The convention matches the retained ED/static physical observable consumer:
`O(q) = sum_r exp(-2*pi*i*q.r) O_r / sqrt(N_measured)`.
Positions are primitive fractional coordinates including basis offsets; q is
in primitive reciprocal-lattice units. Only sites with explicitly supplied
operators enter N_measured. Internally the magnetic momentum is q times the
supercell shape. Form factors retain the full primitive q after folding.

The positive-frequency tensor is `<0|O_alpha(-q)|n><n|O_beta(q)|0>`.
The existing quadratic kernel uses Nambu `(b_q, b_dagger_-q)` with positive
bond Fourier phases. Consequently O(q) creates positive modes at **-q**.
Each spectral point records `mode_q=-q` and its folded magnetic momentum.
Its bands align with dispersion at mode_q, not generally with the unweighted
dispersion at q. This distinction matters for nonreciprocal couplings and is
verified against an independently constructed finite hopping Hamiltonian.

For spin S polarized along z, a single transverse component exhausts S/2 per
site. Both transverse components together give S. For an isotropic AFM chain
with physical primitive phase k, the single-component harmonic weight is
`(S/2)*(1-cos(k))/abs(sin(k))`, and energy `2*J*S*abs(sin(k))` away from the
singular points. Uniform and staggered momenta have different weights despite
identical folded energies. Weights are independent of the overall J scale.
The standalone legacy AFM helper takes magnetic-cell phase q=2*k in radians.

## Modes, vertices and independent check

For a positive-definite Hermitian bosonic H, use Cholesky H=L L† and the
Hermitian eigensystem of L† eta L, eta=diag(I,-I). Transform its positive modes
back with `(L†)^-1` and sqrt(frequency). This yields a Krein-orthonormal basis
even at exact degeneracy. Check residuals and metric orthogonality.

For number-conserving positive-semidefinite H, diagonalize A directly. For a
semidefinite H with anomalous entries, separate its numerical null space Z and
diagonalize the restricted Krein metric G=Z† eta Z. If G is nonsingular, keep
its finite-norm zero modes in the minimum Euclidean-norm Krein basis. The other
modes follow from the Hermitian square-root construction. Report the explicit
roundoff energy tolerance and number of zero modes. This handles arbitrarily
rotated FM references without deleting their small anomalous entries or adding
a fictitious gap. A singular G (paired AFM Goldstone mode) has no normalized
vacuum in this construction and remains explicitly unsupported.

Rotate each supplied local matrix with the same local frame as the quadratic
Hamiltonian. Its vacuum/excited-state elements give the annihilation and
creation vertices. Explicit block phase dressing applies the matching linear
channel phases to vertices; the hole channel must preserve A-transpose(-q).
The annihilation/creation vertex row c multiplies the particle-hole conjugate
of positive modes at -q. The spectral tensor is their outer product.

For supplied `bond_corrections`, the Fourier phase follows the logical source
or target anchor, while the actual pair acts at both endpoints. Sum equivalent
Fourier supports before contracting spectator reference rays. Fold endpoint
images with their magnetic-cell Bloch phase, combine the resulting local
matrices, and strip newly formed scalar identities before rotating frames.
Integer cell shifts and fractional basis positions are kept separate during
phase evaluation. Corrections can excite an endpoint that has no independent
measured onsite record; only the logical anchors count toward `N_measured`.
This produces the complete *linear* one-boson channel of the supplied operator.
Pair operators can also create quadratic and higher-boson response, which this
harmonic result and its equal-time sum rule both explicitly exclude.

Independently form H's Hermitian square root R, the Hermitian K=R eta R and
its matrix absolute value |K|. The creation covariance is
`Cminus=(R^-1 |K| R^-1 - eta)/2`. Contract c Cminus c†, transpose component
indices, and compare it with the sum over all spectral tensors. For semidefinite H, use the equivalent pseudoinverse expression
`(eta R |K|^+ R eta + Z |G|^-1 Z† - eta)/2`, with the same explicitly chosen
finite-norm null-sector vacuum. The number-conserving vacuum uses
Cminus=diag(0,I). This check does not just sum
weights twice; direct truncated-Fock tests separately fix its normalization.

This sum rule is for the **connected linear one-boson harmonic channel**.
Elastic order and quadratic-operator/multiboson weight are excluded from both
sides. It is not the full finite-spin local moment sum rule or a certificate
of long-range order. No Mermin-Wagner conclusion is inferred from this check.

## Limits and verification

- Dense harmonic matrix allocation is preflighted against max_memory_mb.
- Finite periodic local-ray references only; incommensurate z-harmonic
  sideband response is explicitly unsupported.
- Exact degeneracies have invariant group sums; individual band weights are
  basis dependent. Cross-momentum eigenvector tracking remains deferred.
- No line broadening in the harmonic result; its weights multiply delta peaks.
- Scientific verification includes complex squeezing against truncated Fock
  space, degenerate rotations, nonreciprocal Fourier sign, complex local basis
  covariance, explicit/gauge phase dressing, multiple basis-site interference,
  selectively measured sites, one-to-four-cell folding, onsite-only qutrits,
  FM and AFM physical normalization and actual public research entrypoints.

## Primary references

- Toth and Lake, *Linear spin wave theory for single-Q incommensurate magnetic
  structures*, J. Phys.: Condens. Matter 27, 166002 (2015),
  https://arxiv.org/abs/1402.6069 (Nambu/Colpa construction and correlations).
- Sunny momentum conventions,
  https://sunnysuite.github.io/Sunny.jl/dev/examples/08_Momentum_Conventions.html
  (its positive Fourier phase and chemical-cell normalization differ from the
  explicit negative-phase/per-measured-site contract above).
