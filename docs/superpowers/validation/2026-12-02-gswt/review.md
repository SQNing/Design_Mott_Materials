# Independent E4 review

Scope: uncommitted E4 change relative to `4a16c81`, including the new
`semidefinite_spectrum.py`, local-ray solver, spin/retained adapters,
`test_semidefinite_bosonic_spectrum.py` and final validation report.
The independent reviewer was read-only; all numerical probes ran on studio2
in `/Users/zhanghuanli/.codex-validation/review-gswt-mdDjq7`.

Four findings, all fixed and independently rechecked:

1. P1: pre-rotation scalar origins and source cancellation lost their arithmetic
   scale. Centered local matrices and explicit per-source error maps now preserve
   that history. Original onsite identities and cancellation probes return zero
   spectra; onsite/pair identities at dimensions 2/3/4 are regression-tested.
2. P1: a nonstationary local-ray reference could return direct-driver success.
   The local-ray driver now includes stationarity in its status gate; the
   offdiagonal onsite counterexample returns inconclusive.
3. P2: retained-model absolute curvature tolerance conflicted with the shared
   arithmetic PSD certificate. Retained AF at J=1e10 now passes with the same
   certificate as the spin adapter; raw minimum remains a diagnostic.
4. P2: residual norm overflow could turn finite frequencies into stable zeros.
   Stable hypot norms and finite-intermediate checks resolve this. A finite PSD
   matrix at scale 1e200 has the expected finite spectrum; unrepresentable
   intermediates fail explicitly.

Independent probes additionally confirm that complete local-ray matrices
diag(0,+/-1e-20,1) preserve the positive weak gap and reject negative curvature;
the error estimate has not introduced a global scale floor. Original and fixed
probe scripts/logs are retained in `review-probes/`.

Final assessment: **ready within E4 local-ray scope, no remaining blockers**.
Reviewer inspected 73-passed regression evidence, final square/cubic analytic
comparisons and whitespace checks. The unchanged specialized single-q harmonic
solver is outside this conclusion. Paired Goldstone vacuum spectral weights
retain their explicit physical unsupported case.
