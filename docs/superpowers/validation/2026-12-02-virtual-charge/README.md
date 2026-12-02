# F1: consumption of dressed physical operators

Base: `0df3cd061cec6562a441cddc79b324f758e2ad93`. All numerical execution used
`ssh studio2` and the combined snapshot
`/Users/zhanghuanli/.codex-validation/virtual-charge-observables-WAsRwbOF`.
The upstream benchmark and exact-dimer values are preserved in
[dft2model's evidence](../../../../../dft2model/docs/superpowers/validation/2026-12-02-virtual-charge/README.md).

## Contract and scope

`local-observables/v1` keeps the local bare `matrices` and adds optional
`bond_corrections`. Each correction explicitly specifies `source`, `target`,
integer `translation`, `anchor: source|target`, `matrices`, and `order: 2`.
The first pair factor is always the source. The anchor identifies the logical
observable receiving that pair term. The physical units do not follow an energy
unit conversion. Periodic images that collapse a pair onto one site are refused.

The measurement plan expands each logical observable into a linear combination
of local queries. Correlations multiply every term pair, using ordered matrix
products on overlapping supports; disjoint bond terms give four-site queries.
Classical rays, ED and selected sectors, NetKet, exact/TPQ thermal traces, and
ITensor DMRG/thermal MPS consume those queries. Shared Julia block expansion
handles arbitrary finite support without coefficient/rank truncation. Physical
basis changes transform the pair corrections with the ordered pair isometry.

Equivalent supports use componentwise stable summation. Only exact identity
tensor factors are stripped; general pair matrices are kept intact. Scalar
subtraction is allowed under Sterbenz's condition so the represented subtraction
is exact. This preserves both small remainders after large-term cancellation and
weak matrix entries such as 1e-20 next to a unit entry. Measurement products are
built after these exact simplifications. Metadata/array conversion, anchored
charge expansion, scalar query splitting and correlation products have explicit
workspace checks before expansion.

Sampling errors of a sum use the conservative sum of primitive standard errors
when their covariance is unavailable. Correlations describe products of supplied
effective low-energy operators. They are not a separately downfolded full
electronic equal-time product. Higher powers implicit in multiplying truncated
operators are not claimed to be the full higher-order electronic expansion.

Dressed charges in eigenstate analysis act with all pair terms. The old onsite
commutator certificate is not reused: affordable complete blocks receive the
existing exact check; other cases report the conservation as unverified, and
do not claim a good quantum number. Zero-temperature dynamics, harmonic spectral
weights and the existing SSE response estimator explicitly refuse corrected
operators until their bond response vertices are implemented. Their Hamiltonian
solves remain available with appropriate unrequested/unsupported measurements.

## Verification

- `measurement-red.log`: the original consumer ignored all seven new tests.
- `measurement-backends.log`: 40 passed, including existing real DMRG, NetKet
  Metropolis/full-sum, and finite-temperature MPS controls. The handoff in this
  run used the pre-existing order-0 case.
- `dressed-backends.log`: 11 passed; independent dense reference for corrected
  four-site DMRG/VMC correlations, exact action of a dressed charge, and a live
  four-site thermal observable with mixed local dimensions and a non-Hermitian
  matrix. DMRG comparison tolerance 1e-8; VMC tolerance .004; thermal matrix
  expectation tolerance 2e-12. These tolerances are checks, not reported errors.
- `dressed-handoff-synced.log`: 2 passed: actual square-Hubbard Wannier import,
  producer export and public ED, for both order 0 and order 2. The latter has
  four anchored corrections for two selected positive-direction bonds, reduced
  local magnetic weight, and conserved total singlet moment.
- `operator-consumer-regression.log`: 113 passed, 3 live tests deselected because
  they were executed above. Covers eigenstates, charge/irrep sectors, cross-sector
  properties, SSE, harmonic spectral weights and explicit response refusal.
- `operator-static-final.log`: 104 passed, 6 live checks deselected, on the final
  arithmetic/resource implementation. Includes cancellation, weak diagonal and
  pre-expansion full/sector charge budget controls and both actual hr handoffs.
- `operator-frozen-live.log`: 40 passed on the final frozen version, including
  corrected DMRG/VMC, four-site mixed-dimension thermal MPS, existing physical
  estimator checks and both real Wannier-file handoffs. This supersedes the
  earlier live snapshots for the changed measurement-plan arithmetic.
- `operator-support-regression.log`: 104 passed for shared support diagnostics,
  charge/irrep analysis, SSE and harmonic weights after stable support summation.
- `operator-cancellation-red.log`: two real numerical failures on the former
  ordinary-sum path. The intermediate green/weak logs preserve the correction
  history; the final static log supersedes them for current readiness.

These sets overlap. They are not a summed count of unique repository tests.
The initial handoff exposed the valid upstream convention that a density
callback may return `None`; the wrapper now preserves it. A later handoff run
used an outdated remote exporter; after syncing the already-changed exporter,
the source/target selection check passed. No validator was relaxed for that.

An initial charge-budget test patched the wrong import location and failed with
AttributeError; it was not evidence of a successful regression reproduction.
The original defect was independently measured before the fix, and the corrected
guard tests are included in the final static run. Independent read-only review
closed the mathematical and resource findings and reported ready for the final
live run. The retained probe scripts/logs are under
`/Users/zhanghuanli/.codex-validation/review-observable-BNSa4c` on studio2.

Final live execution uses the frozen sibling `final-spinforge` snapshot. The
17 changed Python/Julia files match the local files in `source-audit.json`.
The already-merged upstream producer commit is `91e296b`.

Python checks used Python 3.14.6, NumPy 2.4.6 and SciPy 1.18.0; the live NetKet
route uses its separate Python environment. Julia 1.12.5, ITensors 0.9.32 and
ITensorMPS 0.3.45 ran the tensor calculations. Environment paths:

```text
SPINFORGE_JULIA_CMD=/Users/zhanghuanli/soft/julia-1.12.5/bin/julia
SPINFORGE_DMRG_PROJECT=/Users/zhanghuanli/.julia-env-dmrg
SPINFORGE_NETKET_PYTHON=/Users/zhanghuanli/.codex-validation/spinforge-mps-rArIFSl6/venv-netket/bin/python
```

Reproduce from the remote `translation-invariant-spin-model-simplifier` with
`PYTHONPATH=scripts` and these environment settings:

```bash
python -m pytest -q scripts/quantum/tests/test_dressed_observables.py
python -m pytest -q scripts/quantum/tests/test_physical_observables.py -k actual_hr
```
