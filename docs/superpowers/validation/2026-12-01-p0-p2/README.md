# P0–P2 final validation record

The implementation plan is [2026-12-01-p0-p2-model-solvers.md](../../plans/2026-12-01-p0-p2-model-solvers.md).
Each phase is committed and merged into local main; development branches are
preserved. No remote publication is part of this work.

P0 retained-local ED, ITensor DMRG and NetKet VMC were validated with their
actual backends and independent matrix references. P1 physical observables,
general harmonic weights, ED/MPS dynamics and actual SSE have separate recorded
evidence in the plan. The SSE phase was merged as `03f63e1`; dft2model main is
`4f5ef16`. Earlier phase hashes and validation counts are recorded in the plan.

After the user's calculation-location instruction, numerical runs used SSH to
studio2. The isolated remote validation root is:

```
/Users/zhanghuanli/.codex-validation/spinforge-p2-i4uggn2q
```

Python: `/opt/homebrew/anaconda3/bin/python` (3.14.6). The directory retains the
source snapshot, logs and actual public calculation results. Original remote
project checkouts were not used for edits.

- [Full regression log](validation-02.log): **140 passed**, 62.57 seconds.
  This covers FSS, existing classical MC, SSE, canonical/symmetry/retained
  contracts and the real dft2model-export-to-ED integration.
- [Final input preflight log](validation-03-preflight.log): **4 passed**,
  0.87 seconds. These followed reproduced failures for malformed scaling
  settings and a zero measurement interval. The two final guard changes do
  not change the algorithms or valid-input calculations in the full run.
- [Public calculation evidence](public-evidence.json): both classical and
  quantum workflows completed **four sizes by five temperatures**; every
  selected sampling diagnostic passed and data reached the scaling fit.
  Both physical examples correctly remained inconclusive. Classical and
  quantum goodness-of-fit p values were approximately 8.78e-18 and 5.45e-9;
  crossing, fitted-window and stability checks also prevented a transition
  claim. Full result JSON files are retained at the remote root.
- [Source hashes](source-manifest.json) compare each changed Python source/test
  against the final remote validation snapshot.

Synthetic tests recover the specified critical temperature with parameter
intervals and correlated crossing errors. Counterexamples cover wrong forms,
unidentifiable slopes, incompatible geometry/model/units/operators, reused
random streams, illegal moments, zero denominators, partial chain freezing,
old thermalization failures, and memory budgets checked before sampling or
array copying. A separate independent reviewer accepted the final phase after
rechecking the fixes and inspecting the actual remote results and logs.

External warnings: the remote spglib version emits a deprecation warning for
its old error-handling interface. The existing dft2model analysis.py:97
normalization warning also appears in its integration fixture. Neither failed
the numerical assertions; this phase did not change those unrelated routines.

Scientific limits remain explicit: QMC covers the verified real, sign-free
binary XXZ/transverse-Ising classes, not arbitrary sign problems. Retained
dimensions do not imply a physical spin. Critical-temperature inference is
conditional on the chosen exponents, form, sizes and temperature window;
`critical_temperature_certified` stays false. No Wannier localization was run.
