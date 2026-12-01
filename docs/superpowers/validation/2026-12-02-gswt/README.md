# GSWT Goldstone stability and literature-model benchmarks

Base: spinforge `4a16c81`. Branch: `codex/gswt-goldstone-stability`.
All numerical work ran through `ssh studio2`, primarily at
`/Users/zhanghuanli/.codex-validation/spinforge-gswt-8URL3H7p`.

The unchanged baseline fails the original cubic-AF CLI test (`gswt-baseline.log`).
The previous failure had an artificial Goldstone imaginary frequency around
1.31e-7. The completed implementation uses the Hermitian nonzero spectrum of
sqrt(K) eta sqrt(K) for an arithmetic positive-semidefinite bosonic Hessian K.
The positive range is used explicitly; null directions are not given an
artificial gap. A negative-curvature Hessian is never square-root regularized
into a stable answer. Nonreciprocal positive/negative frequencies at one q need
not pair, and independently resolvable weak gaps are retained.

Roundoff diagnostics are componentwise. They include centered local-frame
contractions, subtraction of the reference expectation, accumulation of each
source term, Fourier sums and the Hermitian eigenproblem. Scalar identities are
removed before frame contraction, so a large scalar origin does not erase a
small offdiagonal splitting. Norms use stable hypot accumulation and nonfinite
intermediates cause an explicit numerical-range failure. These arithmetic
estimates describe unresolved numerical directions, not rigorous physical error
bounds or a changed stability tolerance.

Both the local-ray direct driver and spin/retained-model adapters require stationarity.
The retained adapter uses the same PSD certificate instead of a second,
unit-dependent absolute Hessian threshold. The specialized single-q harmonic
solver and spectral-weight vacuum construction were not replaced by this
frequency-only kernel.

## Independent physical comparison

`literature-gswt-arithmetic.json` stores complete models, requests, results,
package versions, references and numerical source hashes. Validation script:
`scripts/validation/gswt_goldstone_benchmark.py --output result.json`.
This is test/audit infrastructure: model inputs enter the public canonical
workflow and symmetry gate; reference formulas never enter solver dispatch.

Both models have H=J sum_<ij> Si.Sj, J=1, S=1/2, each nearest-neighbor bond once.
Square/cubic magnetic cells are 2x2x1 / 2x2x2. Primitive reciprocal coordinates
are used throughout. With spatial dimension D, z=2D and
gamma(q)=sum_a cos(2*pi*q_a)/D, the independent one-magnon formula is
omega(q)=z*J*S*sqrt(1-gamma(q)^2). Each magnetic-cell branch is compared with
the correctly folded q+G result. Three global reference directions are tested:
z, x and normalized (0.23,0.67,0.71), including exact Goldstone points.

| Model | Max folded-frequency error | Max same-mesh zero-point error | Max transverse-weight error | Max weighted-first-moment error |
| --- | ---: | ---: | ---: | ---: |
| Square AF | 6.22e-15 | 5.56e-17 | 3.89e-16 | 1.12e-15 |
| Simple-cubic AF | 1.03e-14 | 1.67e-16 | 2.36e-16 | 5.00e-16 |

The trace of the two transverse weights at nonsingular physical q is compared
with S*(1-gamma)/sqrt(1-gamma^2); its first energy moment is also checked.
An intentionally ferromagnetic reference for the AF Hamiltonian remains
inconclusive. An exact paired Goldstone point has real zero frequency, but the
requested finite-norm vacuum spectral weights remain unsupported, explicitly
reported through an inconclusive enclosing calculation. That physical limit is
not hidden by the frequency fix.

Zero-point corrections per primitive cell (one spin) use magnetic-BZ midpoint
meshes. The independent oracle integrates 0.5*(omega-z*J*S) over a primitive
mesh with twice as many points per active direction.

| Model | mesh 4 | mesh 8 | mesh 16 |
| --- | ---: | ---: | ---: |
| Square AF | -0.1567277444580133 | -0.1578003369203354 | -0.1579291944100913 |
| Simple-cubic AF | -0.1455540620879760 | -0.1457264097851201 | -0.1457363555138127 |

The last changes are about 1.29e-4 and 9.95e-6. Agreement with the same-mesh
oracle checks normalization and bands; it does not eliminate quadrature error,
prove the thermodynamic limit or turn harmonic energies into exact many-body
energies. No exact interacting square/cubic ground-state comparison is claimed.

## Regression and independent review

The original public CLI failure is reproduced in `gswt-baseline.log`, and the
first new tests failed before the kernel was available (`gswt-red.log`).
`gswt-green.log` first passed 33 cases and exposed one Fourier-cancellation
failure in spin-one FM; `gswt-green-assembly.log` then passed all 34.
These intermediate logs are retained as historical evidence.

Independent review probes are saved in `review-probes/`. Four concrete findings
were addressed: nonstationary direct-driver success; retained-model absolute
curvature gate; lost scalar/contraction/source-cancellation error history; and
overflow being misreported as stable zero modes. `gswt-review-red.log` and
`gswt-arithmetic-red.log` show the corresponding failures before corrections.
`gswt-arithmetic-green.log` passes all 28 focused regressions, including local
dimensions 2/3/4, onsite and pair identities, cancelled terms, resolvable
1e12*I+1e-12*X splitting, independent negative curvature of 1e-20, and finite
energy scales 1e-200 / 1e200.

Final broader validation: **73 passed**, with two spglib deprecation warnings
(`gswt-final-regression.log`). This includes all 28 new tests, the original
cubic-AF CLI, existing spin-one FM, three-dimensional workflows, Bogoliubov
modes, spectral-weight contracts/cases and public scientific research journeys.
Independent review: **ready within E4 local-ray scope**, all four findings
closed. Review probes also check weak positive/negative 1e-20 blocks through
the complete local-ray pipeline. `review.md` records the disposition.

`source-audit.json` matches all **128 numerical source files** in the final
benchmark to the committed work. Python 3.11.16 / NumPy 2.4.6 / SciPy 1.17.1
ran the benchmark; Python 3.14.6 ran pytest. Test sets overlap; historical counts
must not be added together.
Earlier `literature-gswt*.json` snapshots are preserved; use the arithmetic
snapshot above for the final numerical implementation.

Final regression command (inside the studio2 skill root, with `PYTHONPATH=scripts`,
`PYTHONDONTWRITEBYTECODE=1`, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`):

```bash
/opt/homebrew/anaconda3/bin/python -m pytest -q \
  tests/test_semidefinite_bosonic_spectrum.py \
  scripts/three_dimensional/tests/test_workflow.py \
  tests/test_python_glswt_bogoliubov_modes.py \
  tests/test_spectral_weights_g5a.py tests/test_spectral_weights_g5a_afm.py \
  scripts/research/tests/test_spectral_weights_contract.py \
  scripts/research/tests/test_research_workflow.py \
  scripts/research/tests/test_scientific_journeys.py
```

References:
- [Anderson, An Approximate Quantum Theory of the Antiferromagnetic Ground State (1952)](https://journals.aps.org/pr/abstract/10.1103/PhysRev.86.694).
- [Colpa, Diagonalization of the quadratic boson Hamiltonian (1978)](https://doi.org/10.1016/0378-4371(78)90160-7).
- [Colpa, Diagonalization of the quadratic boson Hamiltonian with zero modes (1986)](https://doi.org/10.1016/0378-4371(86)90057-9).

The implementation does not rely on a literature registry or registered answer.
Numerical package versions and exact source hashes are in the JSON artifact;
all computations used studio2 without an assistant-imposed job time limit.
