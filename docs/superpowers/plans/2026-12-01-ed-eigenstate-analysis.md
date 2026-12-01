# ED eigenstate analysis

Base: spinforge `3e20a63`. User requested quantum numbers and other properties of ED eigenstates. Numerical validation runs only on studio2. Integrate this phase into local main after validation and independent review; do not push or clean branches/artifacts.

## Scope and contract

Add opt-in `settings.eigenstate_analysis` (true or an object) to both ordinary-spin and retained-local `quantum_low_energy` paths. Return `eigenstate-analysis/v1` with a record for every returned eigenvector: energy, residual, degeneracy group, quantum-number diagnostics, and requested per-state properties. Ordinary spins supply total Sz, total S squared and primitive-cell translations. Retained states supply translations and explicitly requested sums of physical-observable components. Optional retained-space site permutations supply explicit spatial symmetry candidates, without inferring internal rotations or irreps.

The object accepts `resolve_degeneracies`, `tolerance`, `degeneracy_tolerance`, `charges` (retained only: name/observable_id/component), and `permutations` (retained only: name/sites, where sites[i] is the destination of tensor factor i). Existing top-level `observables` select the properties repeated for each eigenstate, excluding spectral-only statistics/gaps. No spin representation is inferred from retained dimension.

An expectation alone is not a quantum number. Report the operator's conservation evidence, per-state eigenvector residual/variance and sharpness. Only a sharp value with certified conservation in the stated space is a good quantum number. Certify with full operator checks in small solved spaces or sufficient local/translation identities; a failed sufficient check is `not_verified`, not proof of nonconservation. Resolve conserved operators within energy-degenerate spaces, preserve previously resolved labels, and check subspace leakage and energy residual after rotations. Do not claim complete multiplets from an incomplete low-energy spectrum; the upper boundary remains uncertified unless the entire solved space was returned.

## Deliverables

- [x] Shared bounded analysis engine: validation, diagnostics, degeneracy resolution and explicit incomplete-spectrum metadata.
- [x] Ordinary-spin and retained-local adapters, public result/report integration, per-state properties (including comparison sectors).
- [x] Independent exact-oracle tests and public workflow tests on studio2, including nonconservation, missing operators, partial degeneracies, complex momentum, reduced sectors and representation/energy-origin invariance.
- [x] User documentation and independent review. Final review: ready within reviewed scope. Integration target is the already authorized local main, with the feature branch preserved.

Final verification: 158 passed, 2 existing benchmark skips, 7 unavailable real DMRG/VMC integrations deselected. The 37 new eigenstate tests are included. See [validation record](../validation/2026-12-01-ed-eigenstate-analysis/README.md). Local and studio2 source hashes match. No change to dft2model was necessary for this phase.

## Validation

Start with remote failing singlet/triplet and retained-charge tests. Validate state residuals and labels against independent small dense matrices. Test a two-site anisotropic model where expectations can be sharp without global conservation; verify that incomplete or noncommuting labels are not invented. Re-run affected ED, observables and physical-operator/public research tests after implementation. Keep source fixed while subprocess workers perform provenance checks. Preserve logs in `docs/superpowers/validation/2026-12-01-ed-eigenstate-analysis/` and the isolated studio2 directory.

## Boundaries

No general non-Abelian irrep decomposition or antiunitary parity inference. A supplied spatial permutation includes no unprovided on-site representation phases. No new finite-temperature solver is part of this phase. dft2model's existing fixed-N/axial/parity local-sector ED remains the producer; this feature analyzes the resulting interacting lattice model in spinforge.
