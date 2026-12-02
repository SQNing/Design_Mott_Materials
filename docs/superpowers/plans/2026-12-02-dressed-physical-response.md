# Corrected physical response (F5)

Worktree `/Users/mengsu/soft/spinforge-dressed-response`, branch
`codex/dressed-physical-response`, base `d25ec14`. The F4b MPS work remains in
`/Users/mengsu/soft/spinforge` on `codex/thermal-mps-runtime`; its large benchmark
is running from a frozen remote snapshot. F5 has no numerical dependency on F4b.
After F5's own benchmark/review, merge it first while the F4b N16 arithmetic
comparison is investigated; preserve the separate F4b branch and all live runs.
All numerical work is via ssh studio2. Preserve branches, worktrees and artifacts.

Remote F5 source: `/Users/zhanghuanli/.codex-validation/dressed-response-GKzNcf/work`.
No localization or assistant-imposed calculation cutoff.

## Implementation and acceptance

1. ED/MPS use `physical_local_terms` to expand each logical observable into its
   complete onsite and ordered pair corrections. Fourier phases follow its
   declared anchor, normalization counts measured logical sites. Compensated
   grouping preserves cancellation; exact scalar identities stay outside the
   connected evolution seed and are restored only for the reported mean.
2. ED applies arbitrary finite support by ordered tensor contraction; independent
   occupation-basis embedding must reproduce Lehmann spectra and sum rules at
   nonzero momentum. Existing charge/irrep dynamics still requires explicit
   target channels; do not project a charge-changing operator into its source.
3. MPS compiles the same weighted terms into an exact operator MPO, remaps all
   support sites, and budgets its actual structural width and exact seed before
   allocation. Compare real-time correlations to full ED, including nontrivial
   MPS ordering, truncation failure and large identity backgrounds.
4. GSWT contracts spectator ground rays to obtain both endpoint linear vertices
   for each pair correction. Preserve logical anchor, magnetic-cell image phases
   and explicit local-frame phase rules. Independent one-excitation projections
   test magnetic cells 1/2/3 and chiral/nonzero momentum weights. Include only the
   linear one-boson channel; explicitly exclude quadratic/multiboson weight.
5. Keep SSE's refusal for unsupported corrected-operator estimators. Update stale
   refusal tests for newly supported ED/MPS/GSWT only. Benchmark generic product
   routes; no literature/model-ID routing or oracle values in production code.
6. Run affected tests and existing literature harmonic benchmarks, independent
   review, retain source hashes and raw results, then merge local main. No push
   is implied by the earlier one-off push request.

## Evidence so far

`dressed-response-red.log`: 3 new ED/anchor/workspace tests fail on the old
explicit refusal. After the first implementation, `dressed-ed-first.log`:
17 passed, 4 deselected. `dressed-response-first.log`: 4 passed; the actual MPS
test's equal-time weight differed from exact ED by 1.43e-9 against a 1e-9 assertion.
The time correlation itself passed. Tightened DMRG sweeps/cutoff and requested
ground-state variance/energy checks before rerunning; no product criterion relaxed.
`dressed-gswt-red.log`: 3 magnetic-cell cases fail on the old harmonic refusal.
The final ED/MPS/GSWT implementation closes the independently discovered
reassembled-scalar and periodic-phase failures. Independent final review Ready,
72 multibasis/phase cases with maximum moment error9.24e-14. The main affected
suite passed65 before the unconfigured NetKet environment blocked the next test;
the remainder with the established environment passed55 with2 upstream skips.
There are102 unique passing tests across those two overlapping runs. The last
integer-phase/JSON fixes passed24 targeted tests. Upstream HR integration
against frozen dft2model91e296b passed2, closing both skips (104 unique
affected tests total). TFIM6 ED/MPS and
square/cubic Heisenberg harmonic benchmarks passed; complete raw results and
source distinctions are in the F5 validation README. No tolerances were relaxed.
