# P0–P2: complete model solving and physical observables

Goal authorized on 2026-12-01: finish P0–P2 of the dft2model/spinforge roadmap.
Each completed phase is tested, independently reviewed, committed and merged
into local `main`. Keep development branches; remote publication is not part
of this instruction. A partial milestone does not complete the parent priority.

## Invariants

- dft2model derives the model from hr data plus explicit physical configuration;
  spinforge solves the supplied model. No Wannier localization.
- Preserve complete complex onsite/pair operators, input bases, constants,
  units, site ordering and periodic multiplicities. Never infer a physical spin
  or magnetic moment from the retained dimension.
- Use the public research pipeline, full-Hamiltonian symmetry checks and
  explicit unsupported/needs_input results. No material-name solver dispatch.
- Report numerical scope, convergence and uncertainty. Finite results and a
  converged variational state do not prove the thermodynamic ground state.
- Slurm work, if needed, has no assistant-imposed wall-time limit.
- The user subsequently requested numerical calculations over `ssh studio2`;
  all calculations and calculation-driven tests after that instruction ran
  there, in a separate validation directory.

## P0: general quantum-model handoff

- [x] ED: raw dft2model export to complete local-operator finite periodic ED,
  residual/orthogonality/resource checks and basis-independent observables.
  Merged in `a57b285`; 204 selected tests passed, 8 opt-in benchmarks skipped.
- [x] DMRG: compile the same onsite/pair matrices into ITensor MPOs without
  a spin-only rewrite; support multiple basis sites, chains and strips, complex
  local matrices and constants; reject unsupported settings before execution.
  Validate operator reconstruction and real ITensor runs against independent
  dense references/ED, including a non-spin three-level model and weak terms.
  Verified: 136 targeted regression checks; 5 actual ITensor runs (complex
  retained dimer/strip, a deliberately starved Bell-projector MPS, ordinary
  spin dimer/N8). Independent review passed. Final-MPS expectation energies
  and actual sweep discarded weights prevent false convergence after truncation.
- [x] VMC: use the same full operators in NetKet's discrete local Hilbert
  space with a complex expressive ansatz; preserve site/basis ordering; run
  actual optimization, energy/variance/error diagnostics and ED crosschecks.
  Verify complex three-level and multisublattice cases, under-optimization and
  large-Hilbert routing without an ED dimension cap.
  Verified: 19 checks passed (including actual NetKet retained/spin optimization
  and sampling), 1 opt-in benchmark skipped; 136 related regressions passed.
  Independent review passed. Full sums and sampled estimates have distinct
  claim levels; energy-chain mixing/effective samples gate sampled convergence.

Primary files: scripts/quantum/{retained_ed,mpo_compiler,dmrg_driver,
vmc_driver,run_vmc_netket}.py, run_dmrg_itensor.jl, research/adapters.py.

## P1: physical observables, dynamics and quantum Monte Carlo

- [x] Project and export explicit physical observable matrices from dft2model;
  preserve them through the canonical model, basis changes, reductions and
  solver adapters. Compute magnetic moment expectations, correlations,
  response/structure factors using these supplied operators.
  Verified: producer 129 tests passed; consumer 152 selected regressions passed
  (one cache-accounting fixture updated for earlier request validation), plus
  three real ITensor/NetKet measurement runs. Independent review passed.
  Covers complex-basis covariance, same-site noncommuting correlations, CP
  product states, primitive-reciprocal static structure factors, hr-to-ED
  magnetic normalization, and per-observable VMC sampling diagnostics. Dynamic
  response remains the separate phase below.
- [x] Connect general LSWT/GSWT scattering weights and magnetic-cell folding
  weights to the research workflow. Verify equal-time spectral sum rules,
  complex bases, degenerate modes and folded/unfolded total weight.
  Verified: 63 focused and workflow regressions passed; independent review
  accepted after two resource-accounting fixes. Physical operators use the
  same local frames/phases, per-measured-site normalization and primitive q;
  response mode_q=-q is explicit and independently checked for nonreciprocal
  hopping. Covers complex squeezing/Fock oracle, magnetic folding, multibasis
  interference, qutrits, arbitrary FM directions and finite-norm zero modes.
  Paired singular Krein zero modes are unsupported; elastic/multiboson weight
  and cross-q eigenvector tracking are outside this linear response scope.
- [x] Add ED Lanczos dynamical response with explicit observable operators,
  frequency grids/broadening, finite-cluster provenance and sum-rule checks.
  Follow with finite-chain MPS time evolution/response, checked against ED.
  Verified: 58 Python regression checks and four actual ITensor public runs
  passed; independent review accepted. Complex qutrit N=2/N=4 responses match
  dense ED; nonlocal product-seed propagation matches its analytic oracle
  (2.9e-14 final correlation error), while maxdim=1 reports truncation failure.
  MPS uses symmetric full local evolution gates with nonadjacent site moves;
  a detected TDVP tangent-space blind spot was removed from the final route.
  Full-H bandwidth constrains time sampling; step halving, discarded norm,
  norm/energy drift, frequency quadrature and a finite-time tail bound gate
  convergence. ED uses full reorthogonalization and independent connected
  equal-time weight. Both expose finite-cluster, pure-state and window limits.
- [x] Connect SSE/directed-loop finite-temperature QMC for verified sign-free
  Heisenberg/XXZ/transverse-field-Ising subclasses. Verify applicability from
  the supplied matrices/graph, expose unsupported sign problems, include
  thermalization, autocorrelation, independent chains and uncertainty.
  Compare energy, heat capacity, magnetization/susceptibility and correlations
  with exact finite-temperature small-cluster results. No ED substitution for
  the QMC computation.
  Verified: 23 SSE tests and 83 affected canonical/symmetry/retained-model
  regressions passed; independent review accepted after frozen-chain and
  scalar-offset numerical fixes. Actual XXZ+field, TFIM and ferromagnetic
  chain estimators agree with independent thermal ED for E/C/M/Kubo response
  and correlations. Both retained and ordinary-spin public workflows pass;
  a real 32-site short run correctly remains inconclusive. Complete finite
  graph sign checks, PSD-kernel Poisson cutoff bound, physical diagonal
  operators, independent-chain/split diagnostics and resampling blocks are
  recorded. Coefficient serialization no longer silently clears weak terms.

Primary integration: research/adapters.py and contracts.py, classical/LSWT
operator and spectral modules, new quantum dynamics/QMC modules, and the
dft2model projection/export code. Inspect exact producer APIs before edits.

## P2: thermodynamic-limit and transition analysis

- [x] Carry comparable sizes, temperatures, observables, uncertainty and
  sampling provenance through classical and quantum finite-size workflows.
- [x] Fit crossing drift/critical temperature and finite-size scaling using
  explicitly chosen scaling forms, fit windows and required exponents;
  propagate Monte Carlo errors (resampling with independent-run/block data).
- [x] Expose goodness of fit, stability to size/window changes, uncertainty
  and identifiability; insufficient sizes or unconverged sampling remain
  inconclusive. Verify recovery on controlled synthetic scaling data and
  actual solver-generated small-system data without claiming an unsupported
  thermodynamic result.

Verified: studio2 completed 140 regression checks plus four final preflight
checks; independent review accepted. Classical MC now pools the same complete
blocks from both independent chains used in its final observables; quantum
SSE exports compatible blocks. The public classical_finite_size and new
quantum_finite_size tasks accept explicit scaling settings. Binder fits and
adjacent-size crossing-drift GLS retain shared-size covariance through joint
moment-block bootstrap, report parameter intervals/covariance/rank/fit quality,
and test paired size/window stability. Known-Tc synthetic data are recovered;
wrong forms, zero/unphysical moments, insufficient data, invalid provenance,
frozen or unequilibrated sampling remain rejected or inconclusive. Actual
classical and quantum four-size/five-temperature workflows pass sampling and
reach fitting but correctly remain inconclusive about a positive-temperature
transition. No thermodynamic transition is automatically certified. Evidence:
[P0–P2 validation record](../validation/2026-12-01-p0-p2/README.md).

## Completion audit

For every unchecked item, retain actual implementation, public-entrypoint
evidence and scientifically independent references/tests. Run affected
regressions and optional-backend calculations; environment availability alone
is not evidence of a working backend. Record limits and external warnings.
Do not mark the goal complete until all P0–P2 items above are verified and
merged locally in the applicable repositories.
