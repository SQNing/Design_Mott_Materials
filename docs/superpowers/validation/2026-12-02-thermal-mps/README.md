# Finite-temperature MPS purification

Base: spinforge `4b59139`. Branch: `codex/thermal-mps-purification`.
All numerical work ran through `ssh studio2` at
`/Users/zhanghuanli/.codex-validation/spinforge-thermal-mps-rhpMEkwV`.

The public `quantum_thermodynamics` route accepts `quantum_method: mps` (alias
`purification`); auto may select it when full-vector thermal storage does not
fit and the verified SSE route is inapplicable. Complete onsite/pair matrices,
explicit local dimensions, physical observables, and computational-basis Born
samples are supported. The lower-level finite-graph API supports mixed local
dimensions and open edges. No spin, charge sector, or dropped term is inferred.

The physical and ancilla indices are fused at each site. Normalized Bell pairs
represent infinite temperature; second-order imaginary-time propagation evolves
the ket by exp(-beta H/2). Scalar origins are stored separately and gate norms
accumulate logZ. Measurements include energy, fluctuation heat capacity,
entropy, free energy, logZ and supplied observables. Complex observable offsets
are separated before contraction and restored after refinement comparisons.

Every temperature has three runs: requested beta step and chi; half step with
the same chi/cutoff; half step with doubled chi and cutoff/10. Reported values
come from the third run. Differences are empirical convergence diagnostics,
not statistical errors or rigorous bounds. Unresolved cases remain inconclusive.
For nonadjacent gates, moving sites, applying the local gate, and restoring
site order have separate norm-loss checks; physical imaginary-time norm change
is not mistaken for truncation. The memory preflight includes double-MPO
variance environments, MPS/MPO/gates, observables and output; it is a workspace
estimate, not an OS RSS limit including the Julia compiler/runtime.

## Literature-model comparisons

`literature-mps-reviewed.json` contains the complete inputs, results, references,
package versions and source hashes. `*.raw.json` records the independent coarse,
fine and bond-refined Julia output; `*.inputs.json` records the backend input.
All models use coupling J=1 and k_B=1.

| Model | Size / boundary | max energy/site error | max heat capacity/site error | max entropy/site error |
| --- | --- | ---: | ---: | ---: |
| TFIM, -sum SzSz - 0.7 sum Sx | 4 / periodic | 1.02e-6 | 4.36e-6 | 2.98e-6 |
| XX, sum(SxSx+SySy) | 6 / periodic | 5.84e-7 | 2.86e-6 | 1.43e-6 |
| Spin-one AKLT, sum[Si.Sj+(Si.Sj)^2/3+2/3] | 4 / periodic | 1.48e-5 | 2.56e-5 | 5.62e-5 |
| XX | 20 / open | 9.59e-7 | 3.05e-6 | 6.71e-6 |
| XX | 40 / open | 1.06e-6 | 3.25e-6 | 7.12e-6 |

Small periodic models use independent full-space QuSpin thermal spectra.
Open XX chains use finite free-fermion levels epsilon_m=cos(pi*m/(N+1)); their
partition function is the product of 2*cosh(beta*epsilon_m/2). This is a finite
open chain reference, without periodic parity-sector ambiguities. No reference
energies, formulas or model names enter product solver dispatch.

The periodic grids have beta=0,0.5,1,2; open chains also include beta=4. Requested
beta step is 0.1, final step 0.05. Initial/final chi is 64/128 for TFIM and periodic
XX, 81/162 for AKLT, and 32/64 for open XX. The actual Schmidt dimensions can be
smaller. Cutoff is 1e-13 (periodic) or 1e-12 (open), divided by 10 in the final
run. Each case passes refinement tolerance 2e-4 and truncation tolerance 1e-8.

The first periodic XX run with chi=32/64 returned inconclusive: the coarse/fine
truncation exceeded tolerance and the heat-capacity bond difference was 3.29e-4
per site. That snapshot is retained in `literature-mps.json`. Increasing chi to
64/128 resolved it; no acceptance threshold was loosened. `literature-mps-refined.json`
retains the intermediate accepted snapshot before observable/memory review fixes.

## Validation and review

- Initial new tests: 5 failed before implementation, then 5 passed including a
  live mixed 2x3 decoupled thermal trace, infinite-temperature entropy and samples.
- Final short suite: **48 passed**, covering MPS routing/resources and existing
  generic thermal functionality, including the actual dft2model hr handoff.
- Four unique live controls passed across the recorded runs: mixed decoupled
  levels, public complex qutrit physical/noncommuting correlations, mixed 2x3x2
  nonadjacent directed pairs with a 1e12 scalar energy origin, and a single-site
  observable 1e14 I+iX with a nonzero imaginary response. Some logs overlap; do
  not add all historical test counts.
- Independent review: **ready within E3 scope**. Fixed double-MPO workspace,
  centered complex observable handling, and rejection of irrelevant TPQ/SSE
  controls on explicit MPS requests. Automatic routing retains backup controls.
- `source-audit.json` matches all benchmark numerical kernels. Only the final
  `thermal_driver.py` request-validation guard changed after the benchmark;
  the 48-test routing suite covers that guard. Numerical benchmarks were not
  needlessly repeated for a change outside their executed kernel.

Julia 1.12.5, ITensors 0.9.32, ITensorMPS 0.3.45; independent Python reference
uses QuSpin 1.0.1, NumPy 2.4.6 and SciPy 1.17.1. Reproducer:
`scripts/validation/thermal_mps_benchmark.py --large --output result.json`, with
`SPINFORGE_JULIA_CMD` and `SPINFORGE_DMRG_PROJECT` set to the installed studio2
backend. No assistant-imposed execution timeout was used.

References:
- [Verstraete, García-Ripoll and Cirac, thermal matrix product density operators](https://arxiv.org/abs/cond-mat/0406426).
- [Lieb, Schultz and Mattis, Two Soluble Models of an Antiferromagnetic Chain (1961)](https://www.math.ucdavis.edu/~bxn/lieb1961.pdf).
- [Affleck, Kennedy, Lieb and Tasaki, PRL 59, 799 (1987)](https://journals.aps.org/prl/abstract/10.1103/PhysRevLett.59.799).
- [Pfeuty, The one-dimensional Ising model with a transverse field (1970)](https://www.sciencedirect.com/science/article/pii/0003491670902708).
- [QuSpin](https://quspin.github.io/QuSpin/).

This validates finite-model purification, not an efficient solution of all
Hamiltonians or a thermodynamic-limit result. Large entanglement, wide spatial
cuts, low temperature and large fused local dimensions may require substantial
resources. Higher-body tensor terms remain supported by exact/TPQ APIs; the
MPS gate implementation currently accepts onsite/pair terms.
