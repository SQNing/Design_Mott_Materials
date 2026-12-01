# Lattice solver expansion

Predecessor: dft2model atomic-spectrum phase merged to its local main as
18c8194 (152 tests, QuSpin spectra, independent review). Continue the user's
remaining requests here. Numerical work stays on studio2; each verified
subphase merges to local main without pushing or cleaning branches.

## B1: full ED and sector-aware resources (complete)

Remove fixed routing/retained Hilbert caps. `max_dimension` remains an optional
explicit user constraint on the selected solver space. Add `eigenvalues="all"`
and `eigenvalues_only=True`, completeness metadata and honest dense allocation
flags. Budget basis enumeration before allocation using the actual charge
sector. Preserve ordinary ED and retained-multiplet behavior, including state
analysis, observables, dynamics and research provenance. Replace overflowing
base-D integer codes with Python integers where necessary. Test full spectra,
energy-only restrictions, resource rejection and tiny sectors in huge product
spaces. Compare to independent dense/QuSpin results and run affected regression.

Verified on studio2: 153 affected tests passed, with the initially skipped live
dft2model handoff passing separately after setting its checkout path. QuSpin
full spectra (N=4,6), N=24 Sz=0/k=0 low energies and the Bethe benchmark passed.
Independent review found no remaining blocker within B1 scope. Evidence lives
in `docs/superpowers/validation/2026-12-01-lattice-full-spectrum/`.

## B2: generic charge and finite-group irrep sectors (complete)

Support explicitly supplied conserved local charges and compatible finite-group
representations for retained models; keep physical operator identities explicit.
Verify global Hamiltonian symmetries, full sector coverage, irreps and row
decomposition. Reuse validated finite-group mathematics without an implicit
sibling checkout dependency. Benchmark actual symmetry reduction and energies.

Implemented explicit simultaneous integer charges, inequivalent-site labels,
unitary monomial groups, non-Abelian irrep rows and the ordinary-spin fast path
for additional generator characters. Full-Hamiltonian certificates precede
projection. Operators leaving a spin irrep retain their outside-sector variance.
Verified 177 affected tests plus independent QuSpin N=12/24 symmetry blocks and
the full qutrit L=6 charge-sector spectrum. Independent review: ready within
reviewed scope. Evidence: `docs/superpowers/validation/2026-12-01-lattice-irrep-sectors/`.
General local mixing unitaries and cross-sector property operators are explicit
remaining capabilities, not implied by the monomial-group implementation.

## B3: MPS geometry and VMC limitations (complete)

Expose general finite-cell site orderings; remove the fixed shape[2]==1 rule.
Bond dimension, truncation, convergence and estimated memory remain explicit
user controls. Document VMC ansatz, optimization and sampling bias separately.
Verify actual optional backends in isolated studio2 environments where feasible.

Implemented finite 3D/custom orderings, explicit rather than implicit Sz sectors,
ergodic fixed-magnetization updates for higher spins, complete Hamiltonian MPOs,
resource checks including backend index intermediates, and unlimited default
wall-clock execution (explicit user budgets remain effective). Actual backends:
45 DMRG/research tests and 58 VMC-related tests passed, each with one optional
larger benchmark skipped; final resource refinements passed 25 focused tests.
QuSpin independently checked 3D DMRG, full-space ferromagnetic DMRG and VMC.
Independent final review: ready. Evidence is under
`docs/superpowers/validation/2026-12-01-mps-vmc/`.

## C: general finite temperature and automatic method selection (complete)

Route the complete canonical Hamiltonian through verified sign-free QMC or
generic complex-Hermitian exact/Krylov thermal methods. Support arbitrary finite
local multiplets and a matrix/operator-level API. Report stochastic uncertainty,
Krylov convergence, finite-size limits and method provenance. Never discard a
term or promise a universal efficient solution to the sign problem.

Implemented complex-safe full traces and random-phase thermal vectors, actual
Gibbs-basis measurements, mixed-dimension/higher-body finite operator APIs,
strict complete-model routing to exact/TPQ or verified SSE, and physical
observables. Scalar offsets, stochastic errors, Krylov convergence and opaque
matvec precision are handled separately. Public model and JSON interfaces are
documented in reference/quantum-thermal.md. Final affected acceptance is 173
passed, two optional skips and one independently reproduced pre-existing GSWT
CLI exclusion. Independent QuSpin and SciPy expm benchmarks pass. Source hashes
match. Evidence: docs/superpowers/validation/2026-12-01-generic-thermal/.

## D: benchmark evidence and integration (complete)

Use analytic limits, literature and independent software for energies, sector
dimensions and thermodynamics.
Save source hashes, versions, inputs, convergence/errors and logs. Tests/audit
oracles stay outside product routing. Review before each authorized local merge.

Completed the Chinese capability/benchmark report at
docs/solver-capabilities-and-benchmarks.md, linked from README. Independent
QuSpin full/sector spectra and SciPy matrix-exponential references cover the
atomic, ED, DMRG/VMC and finite-temperature phases. Static integration checks
matched all recorded sources at their phase commits, with the documented B3
post-benchmark preflight/environment refinements checked against its final
21-file manifest. The source/evidence audit is retained under
docs/superpowers/validation/2026-12-01-solver-integration/.
Independent final review: ready; benchmark values, test scope, baseline GSWT
exclusion and source provenance checked. Twenty-two local documentation links
resolve. This final documentation phase changes no numerical code, so previous
studio2 numerical acceptance remains applicable. No whole-repository green or
universal efficient sign-problem solution is claimed.
