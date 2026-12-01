# Remaining quantum capabilities and literature benchmarks

Base: spinforge da2cb14; dft2model 18c8194 remains available as an independent
handoff source. All numerical work runs via ssh studio2. Each phase includes
its benchmark, independent review and authorized local-main merge. Preserve
branches and artifacts; no pushes, cleanup or Wannier localization.

## E1: general local unitary symmetry actions (complete)

Extend product-sector ED with uniform or site-dependent local unitary matrices,
combined with a site permutation. Certify the complete Hamiltonian and closure
of the selected charge basis before projecting. Retain the sparse monomial fast
path; use an explicitly budgeted dense finite-group representation otherwise.
Support existing generator characters, complete irreps and non-Abelian rows.
Files: quantum/mixed_symmetry.py, product_sectors.py, ed_solver.py, tests.
Benchmark a locally rotated spin-one AKLT chain against independently assembled
QuSpin spectra and its exact zero-energy projector-Hamiltonian ground state.

Accepted on studio2: 131 related tests; AKLT N=4/6 complete spectra agree with
QuSpin to 1.07e-14 / 4.80e-14. Independent review ready after amplitude-level
leakage, weak group phases and unresolved group-table fixes. Evidence:
docs/superpowers/validation/2026-12-02-mixed-symmetry/.

## E2: cross-sector eigenstate properties (complete)

Apply physical operators into their full reachable product-state support,
including states outside the initial charge/irrep. Report expectations,
variances, transitions and entanglement without confusing P O P with O.
Add explicit target-sector transition matrices and completeness/sum-rule scope;
reuse conservation checks and physical observable metadata. Resource checks
must cover reachable support and output, not expand blindly to d**N.
Benchmark AKLT/Heisenberg selection rules, spin sum rules, correlations and
spectral weights against independent full-space ED/QuSpin.

Accepted on studio2: 130 related tests plus 3 live DMRG/VMC regressions;
Heisenberg/AKLT N=4/6 transition bins agree with QuSpin to 2.03e-14 in
energy and 6.33e-15 in weight. Independent review ready after six boundary
corrections. Evidence: docs/superpowers/validation/2026-12-02-cross-sector/.

## E3: finite-temperature MPS (complete)

Implement a generic purification backend with ITensorMPS/ITensors, preserving
complete onsite/pair matrices, local basis and physical observables. Imaginary
time propagation must track normalization/log partition function and expose
Trotter, bond-truncation and refinement diagnostics. Connect through the public
quantum_thermodynamics pipeline. No chain-length/width caps or implicit timeout.
Benchmark finite transverse-field Ising/XX chains against QuSpin; compare larger
XX-chain thermal results with the independently evaluated free-fermion solution.
Include a three-level AKLT thermal comparison to test genuine multiplets.

Accepted on studio2: 48 short routing/thermal tests and four unique live controls;
TFIM, XX and AKLT periodic chains plus open XX N=20/40 all pass independent
reference comparisons. Maximum per-site E/C/S error 5.62e-5. Independent review
ready; all three findings closed. Evidence: docs/superpowers/validation/2026-12-02-thermal-mps/.

## E4: GSWT zero modes (complete)

Reproduce the cubic-AF baseline failure. Diagnose the non-Hermitian dynamical
matrix near Goldstone modes; use the Hermitian positive-semidefinite quadratic
form where justified, keeping negative-curvature/complex instabilities visible.
Do not enlarge the physical stability tolerance or silently gap zero modes.
Cover frequencies and spectral-weight consistency, rotated reference states,
real unstable modes, zero-point quadrature, and the original public CLI test.
Benchmark square/simple-cubic Heisenberg LSWT dispersion against analytic
literature formulas, with the exact normalization and momentum folding stated.

Accepted on studio2: 73 related tests; final square/cubic dispersion error
6.22e-15 / 1.03e-14, same-mesh zero-point error <=1.67e-16, and finite-momentum
transverse-weight error <=3.89e-16. Original cubic-AF CLI passes. Four independent
review findings closed; ready within the local-ray scope. No tolerance increase
or artificial gap. Evidence: docs/superpowers/validation/2026-12-02-gswt/.

## Evidence and integration

Literature model definitions and software references are validation inputs, not
product routing keys. Save citations, parameters, finite sizes, source hashes,
versions, convergence scans, outputs and observed differences for every phase.
Distinguish reproducing a paper's model from reproducing its thermodynamic-limit
claim. Update capability docs after each phase and publish a final local report.
