# Effective observables and larger quantum calculations

Goal: implement virtual-charge corrections to physical operators in dft2model,
consume them faithfully in spinforge, and increase useful simulation sizes with
conserved-charge MPS and multilevel sign-free SSE. The user explicitly deferred
the broad downfolding-model benchmark campaign. Keep only correctness controls
needed for these changes and the requested size/temperature performance studies.

Bases: dft2model `18c8194`; spinforge `0df3cd0`. Numerical execution is exclusively
through ssh studio2. Preserve files, artifacts and local phase branches. Each
phase gets relevant verification, a scoped benchmark, independent review and an
authorized merge to local main. No Wannier localization or imposed job walltime.

## F1: second-order effective physical operators (complete)

- Extend dft2model's direct projection with the same canonical Schrieffer-Wolff
  convention as its second-order Hamiltonian. Retain charged-state admixture,
  normalization and second-order coupling to discarded neutral states when a
  supplied operator connects those states. Arbitrary retained multiplets,
  nondegenerate retained energies, complex hopping and Hermitian observables
  must be supported; physical operators are never inferred from dimension.
- Implement a sparse, memory-budgeted finite-pair kernel using projected linear
  solves, with residual/gap diagnostics and no dense full-space unitary. Preserve
  the bare projection API. Expose an explicit observable-order setting in the
  pipeline/Wannier configuration and report which order was used.
- Extend the shared observable contract with ordered two-site corrections,
  explicit bond identity and source/target anchor. Corrections use physical
  observable units, not Hamiltonian energy units. Selecting exported bonds must
  select matching corrections without doubling reverse images.
- Connect corrected measurement plans to classical rays, ED including sectors,
  DMRG/VMC and exact/TPQ/MPS thermal routes. Handle products of local sums without
  silently dropping bond terms. Any backend unable to consume a correction must
  fail explicitly before execution. Distinguish low-energy transition products
  from a separately downfolded full electronic equal-time product.
- Files: dft2mott_model/observables.py, new observable_dressing.py, pipeline.py,
  wannier.py, export.py and examples; spinforge common/physical_observables.py,
  cpn contracts, quantum consumers and relevant harmonic consumers.
- Acceptance: independent small-matrix exact-rotation controls (including a
  case that requires the neutral complement), identity/conserved-operator
  cancellation, Hermiticity/basis covariance, budget/denominator failures,
  Hubbard local moment/charge correction, and actual exported-model handoff.
  This is implementation verification, not a new materials/parameter campaign.

Producer merged to local main as `91e296b`; consumer merged as `b1fdd30` after
independent review. Final frozen live suite has 40 passed, final static suite
104 passed, and shared support consumers 104 passed (overlapping sets).
Evidence is in the companion virtual-charge directories. Both commits remain
local; no further git push was requested for these new phases.

## F2: conserved-charge MPS (complete)

- Generalize the present spin-Sz-only DMRG option to explicitly supplied local
  integer charges, with complete-matrix conservation certification. Use ITensor
  QN indices and block-sparse MPS/MPO/gates. Preserve unconstrained execution.
- Support charge-aware finite-temperature purification, distinguishing the
  physical-minus-ancilla conservation of a full Gibbs ensemble from an explicitly
  fixed physical-charge ensemble. Do not silently fix charge to zero.
- Preserve site ordering, mixed local dimensions and applicable physical queries;
  report actual bond/block sizes, convergence and workspace. No site/width caps.
- Files: quantum/dmrg_driver.py, run_dmrg_itensor.jl, thermal_mps.py,
  run_thermal_mps.jl, thermal_driver.py and shared charge validation.
- Acceptance: identical finite-size observables against unconstrained/exact
  controls; fixed-charge traces agree with ED; rejected broken charges; larger
  spin-one/XX or Heisenberg runs show measured resource and accuracy differences.

Implementation notes (verify against the installed ITensor APIs): reuse explicit
`charge_sectors` with totals for retained DMRG/fixed-charge purification; use
`conserved_charges` without totals for full Gibbs purification. Normalize local
integer origins before serializing QNs, preserve requested original labels in
metadata, and refuse nonconservation rather than silently zero Hamiltonian
entries. The installed ITensors QN type has four named components; this is a
backend constraint, not a new site or Hilbert-size cutoff.

Full Gibbs uses physical-minus-ancilla labels and a Bell product, so all physical
charges remain in the trace. Fixed physical charge needs a budgeted dynamic
program for feasible prefix/suffix charges and an exactly normalized canonical
Bell MPS; use the constrained state count in log Z. Keep charge-neutral pieces
of complete observable products only after products are formed; nonneutral
expectations vanish by the certified ensemble symmetry, while two nonneutral
factors may have a neutral product. Do not apply this static rule to cross-charge
dynamics. Record actual tensor storage and process peak memory separately from
conservative preflight estimates.

Verification: frozen backend suites 18+15+14 passed; the final explicit-noise
subset has 16 passed, 2 deselected (overlapping coverage). Independent review
closed two routing findings and independently compared complete AKLT QN/dense
MPOs. Scaling controls reached AKLT256 with its exact zero ground energy and
bond4, full Gibbs XX128 and canonical spin-one N128 with independent thermal
references. XX64 finite-bond controls retain their actual inconclusive flags.
Evidence and source hashes: `../validation/2026-12-02-charge-mps/README.md`.

F2 was committed and fast-forward merged to local main as `75df603`.

## F3: multilevel sign-free SSE and scale study (complete)

- Compile full finite onsite/pair matrices for explicit local dimensions into
  nonnegative vertices. Generalize linked worldlines and directed-loop detailed
  balance beyond bit flips/two levels. Preserve every term and enforce actual
  sign and vertex-connectivity checks; no model-name dispatch or silent sign fix.
- Retain statistical diagnostics, independent chains, expansion-tail control and
  memory preflight. Unsupported/sign-problem cases retain explicit refusal or
  existing auto fallback to TPQ/MPS. No universal sign-problem solution claim.
- Files: quantum/sse_qmc.py, sse_driver.py, thermal_driver.py and validation tools.
- Acceptance: vertex-level detailed balance and closure, small multilevel thermal
  comparisons to exact traces, conserved observables, autocorrelation/chain
  diagnostics and larger size/temperature scans. Record wall time, peak/resource
  memory scope, sampling/truncation errors and observed usable sizes.

Implementation design to verify in F3: use multivalued directed worms for a
certified nondegenerate additive local integer charge. A changed entrance leg
defines an intermediate vertex; heat-bath exits are all single-leg replacements
that restore a positive legal vertex. Forward/reverse scattering then shares the
same intermediate vertex and denominator. Propagate the actual new digit along
the linked worldline, not XOR bit flips; verify every final link and trace.
Use an explicitly supplied charge when needed; an ordinal digit label may be
tried only as a fully checked algebraic symmetry, never called a physical spin.
Local real sign gauges can be solved as binary linear constraints on each
local-basis phase and checked against every matrix element. Unsupported charge
or sign/vertex classes must still use the established TPQ/MPS alternative, not
be coerced into an invalid loop rule. Existing binary transverse-field cluster
updates remain a separate supported path. Arbitrary uncharged multilevel
vertices need a different worm source/termination construction and are not
made correct by merely replacing XOR with a larger local digit.

F3 implementation and independent review are ready. Final multilevel tests:
24 passed; public/generic thermal controls: 38 passed, 1 skipped; actual
retained DMRG/VMC consumers: 30 passed (overlapping earlier coverage).
Independent QuSpin controls and N64/N256/16x16 SSE runs are complete; final
compensated measurement rerun on the 16x16 spin-one square passes too. Seven
review findings, including trace-cut invariance and representable weak fourth
moments, have closed with red/green and independent evidence.

The refined spin-one N64 QN MPS benchmark completed without a time cutoff:
bond128/256, beta-step0.025/0.0125, beta0.5/1; 12407.81 seconds and 8.50 GB
child peak RSS. Beta0.5 passes the requested 1e-4/site refinement and 1e-8
truncation checks; beta1 fails them, so the run retains `inconclusive`.
At beta0.5 SSE/MPS energy and heat capacity differ by 1.10/1.68 SSE standard
errors. The beta1 MPS bond differences remain 1.04e-3/2.08e-3 per site and are
not promoted to converged reference values. Both initial and refined attempts
are retained; the regenerated comparison has no missing cases and includes
per-temperature convergence flags. No unresolved implementation defect was
identified by this scale study.
Complete source and benchmark audit is under
`../validation/2026-12-02-multilevel-sse/`; remote root
`/Users/zhanghuanli/.codex-validation/multilevel-sse-yCW5QbsU`.

## Completion audit

The complete physical-operator handoff and both scaling capabilities have scoped
numerical evidence and independent review. Final production source hashes match
the tested studio2 snapshot; numerical logs and capability documentation include
both successful and inconclusive cases. Each phase is integrated into local main.
Finite-temperature dynamics remains a later feature, not the resource scaling
deliverable of this goal.
