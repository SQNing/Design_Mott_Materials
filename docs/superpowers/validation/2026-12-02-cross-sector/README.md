# Cross-sector eigenstate properties and transitions

All numerical work ran over `ssh studio2`, at
`/Users/zhanghuanli/.codex-validation/spinforge-cross-sector-Dbkxel8O`.
Base: spinforge `37b3665`. New work: `codex/cross-sector-properties`.

The product charge/irrep solver now applies operators into their entire reachable
support. Variance includes components outside the selected charge and irrep;
selected-state entanglement uses the actual sparse product amplitudes. Explicit
target-sector transitions retain unresolved spectral weight. Ordinary physical
spins additionally retain total-spin and total-Sz analysis.

Initial behavior tests: 7 failed before implementation (`cross-red.log`), then
7 passed (`cross-green.log`). The expanded relevant suite passed 100 tests,
skipped 1 optional handoff without an upstream checkout (`cross-regression.log`).
Final acceptance: 130 passed including the actual dft2model hr handoff; three
DMRG/NetKet live cases passed separately with the established backend environment
variables (`cross-final-routing.log`, `cross-backends.log`). An earlier combined run
had 3 backend-not-connected failures because those environment overrides were
missing; the log is preserved. It was an environment discovery issue, not a
physics discrepancy. The later E2-only fixes do not affect those DMRG/VMC paths.
This is an affected-suite claim, not an entire-repository claim.

## Independent literature model benchmark

Periodic antiferromagnetic spin-half Heisenberg and spin-one AKLT chains use
N=4 and N=6, J=1. The AKLT convention is
H=sum[Si.Sj+(Si.Sj)^2/3+2/3], whose exact VBS ground energy is zero.
The source uses total magnetization zero and its translation character; the
S+ operator on one site connects to the complete magnetization +1 space.
QuSpin constructs its Hamiltonian and operators independently in full space.
Spectral weights are summed within degenerate energies to remove arbitrary
phase and basis choices. No benchmark answer enters the solver.

| Case | Ground-energy error | Transition-energy error | Spectral-weight error | Entropy error (bits) |
| --- | ---: | ---: | ---: | ---: |
| Heisenberg N=4 | 6.66e-16 | 2.66e-15 | 3.89e-16 | 0 |
| Heisenberg N=6 | 1.33e-15 | 4.44e-15 | 5.69e-16 | 8.88e-16 |
| AKLT N=4 | 4.05e-15 | 3.77e-15 | 6.33e-15 | 8.88e-16 |
| AKLT N=6 | 7.36e-15 | 2.02e-14 | 6.33e-15 | 6.66e-16 |

All zz-correlation errors are below 1.34e-15; local raising-operator sum-rule
errors are below 1.12e-15. Unresolved weight is below 7.6e-30 for these complete
target sectors. Separate tests deliberately select a wrong target and retain
its missing weight. A one-dimensional sector of 80 two-level sites is analyzed
without allocating the full 2**80 Hilbert space.

Raw input, calculations, independent references, package versions and hashes
of 103 numerical source files are in `literature-cross-sector-final.json`.
The earlier `literature-cross-sector.json` remains as pre-review evidence.
The recorded hashes match the local source snapshot used for this benchmark.
Python 3.11.16, QuSpin 1.0.1, NumPy 2.4.6, SciPy 1.17.1; regression tests use the
studio2 Python 3.14.6 environment.

References:
- [Affleck, Kennedy, Lieb and Tasaki, PRL 59, 799 (1987)](https://journals.aps.org/prl/abstract/10.1103/PhysRevLett.59.799).
- [QuSpin documentation](https://quspin.github.io/QuSpin/).
- Reproducer: `scripts/validation/cross_sector_benchmark.py --output result.json`.

These are finite-size comparisons. They do not certify a thermodynamic-limit
gap, extrapolation, or completeness of targets that were not requested. The
new interface returns discrete Lehmann matrix elements, not automatic spectral
broadening or a cross-sector real-time evolution algorithm.

## Review corrections

- Use a scale-independent relative unresolved norm for transition completeness;
  a tiny operator with 100% missing weight must still report incomplete.
- Keep full-cluster certificates separate from each irrep block’s certificates.
  A periodic Ising counterexample has total-spin conservation in some blocks
  and failure in another; none may overwrite the other.
- Count retained vectors cumulatively across blocks and target spaces, including
  multi-column reachable actions used in exact commutator checks. Gaps alone
  do not retain product-basis state vectors.
- Failed source eigensolvers retain structured inconclusive transitions and their
  ARPACK diagnostics; duplicate built-in/charge/permutation names are rejected.
- Both public capability and direct workflow reject transition requests on
  non-ED tasks instead of silently ignoring them.

Independent reviewer final assessment: **ready within E2 scope**. All six
reported findings are closed; 130 relevant plus 3 live backend tests passed.
