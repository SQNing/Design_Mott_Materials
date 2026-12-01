# Generic finite-temperature acceptance

Numerical work ran only on studio2. Base: ec73b6c. Source snapshot:
`/Users/zhanghuanli/.codex-validation/spinforge-thermal-sFHtNvpm`.
Every Python source hash in `thermal-benchmark-acceptance.json` was compared
against the final local source and matched. Benchmark inputs, versions, computed
grids, errors and Krylov diagnostics are included in that file.

Final affected regression: **173 passed, 2 skipped, 1 deselected**. The skips
are the existing optional larger FTLM benchmarks. The deselected pre-existing
GSWT CLI test is documented below, not counted as passing. Coverage includes:

- exact complex traces, stochastic random-phase TPQ, full reorthogonalization,
  nested-space diagnostics, jackknife ratios, genuine computational-basis draws;
- dense/sparse/matrix-free inputs, mixed local dimensions, ordered higher-body
  matrices, physical moments and complex noncommuting products;
- scalar cancellation, constant-shift-independent statistics, matrix-free
  precision limits, incremental memory checks, explicit dimension limits and
  very large SSE Hilbert metadata without giant JSON integers;
- exact/TPQ CLI, public research/3D routes, structural repair provenance,
  legacy FTLM routing and complex inner products;
- real repository wannier90_hr.dat -> dft2model export -> finite-temperature
  spinforge calculation, retaining mu_B normalization and local moment Casimir;
- existing research, SSE, quantum routing and relevant 3D/ED regression.

Independent software benchmarks:

| Case | Observed agreement |
| --- | --- |
| Rotated complex three-level N=4, exact vs QuSpin | max E/C/S per-site difference 5.94e-15 |
| Same family N=6, TPQ vs QuSpin full spectrum | all 12 E/C/S values within 1 standard error (max 0.998 sigma) |
| Mixed dimensions 2x3x2, ordered three-body matrix vs SciPy Padé expm | E/C/probability max error 6.67e-16 |
| Actual SSE N=4 at two temperatures vs QuSpin | E/C within 1.52 standard errors |

TPQ used 96 random phases and up to 100 Lanczos vectors. SSE used four chains,
2000 warmup and 12000 production sweeps per temperature. These are finite-size
accuracy checks, not controlled speed comparisons or thermodynamic-limit claims.
Packages: Python 3.11 benchmark environment, QuSpin 1.0.1, NumPy 2.4.6,
SciPy 1.17.1, spglib 2.8.0; regression used Python 3.14.6.

Independent read-only review identified and drove regressions for scalar
origins, observable statistics, opaque matrix-free precision, diagnostic name
collisions, CLI field handling, large-dimension serialization and route limits.
Final review disposition: ready for the authorized local merge. The reviewer
checked the 173-test acceptance, the final legacy-route correction and six core
and integration source hashes against the benchmark record.
Review probes are retained under
`/Users/zhanghuanli/.codex-validation/review-phase-c-gYOoSq/`.
Opaque matvecs with unresolved scalar-origin cancellation return inconclusive;
already-centered operators with an explicit energy_offset remain usable.

## Baseline limitation kept visible

An expanded 3D check exposed two failures already present at ec73b6c. A separate
unchanged checkout at `/Users/zhanghuanli/.codex-validation/spinforge-baseline-cSB52zqa`
reproduced both; see `baseline.log`. The ED test incorrectly required a
256-dimensional block to avoid dense LAPACK. Its assertion is updated and
passes; the larger 65536-dimensional test still checks iterative storage.

The existing cubic-AF GSWT CLI example reports inconclusive at its default
1e-7 frequency tolerance: stationary residual 9.36e-14, Hessian minimum
-2.97e-16, but a raw imaginary Goldstone frequency 1.3055e-7. Its complete
baseline output is `gswt-result.json`. This harmonic numerical-precision issue
predates the thermal route and was not changed or converted into a passing
claim. The final affected suite explicitly excludes that one baseline test.
This report does not claim that every test in the entire repository passes.

Existing upstream isotropic-axis and spglib warnings remain in the logs;
the live handoff assertions pass. No Wannier localization was performed.
