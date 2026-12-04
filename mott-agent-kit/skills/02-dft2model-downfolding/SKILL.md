---
name: 02-dft2model-downfolding
description: Run dft2model local-cluster exact diagonalization and second-order Schrieffer-Wolff downfolding from intake_spec.json to produce a canonical-hamiltonian/v1 effective model and strong-coupling diagnostics; fail-closed if the localized Mott-insulator hierarchy fails.
---

# 02 - dft2model Downfolding

**Stage**: S2 (Downfolding + strong-coupling applicability gate)
**Trigger**: Stage S1 produced a valid `intake_spec.json`, and a validated `effective_model.json` is needed.

## Inputs and Outputs

| Input | Notes |
| --- | --- |
| `intake_spec.json` | Output from Stage S1 (orbitals, `U`, `J_H`, filling, SOC) |
| `config.json` | Cluster/downfolding config following `examples/srmno3_mott/config.json` |

Outputs:
- `effective_model.json`: `canonical-hamiltonian/v1` (`lattice_structure`, `local_hilbert`, `terms`, `units`, `provenance`);
- Magnetic-moment operators: `local-observables/v1` for both `observable_order = 0` (bare moment) and `observable_order = 2` (Schrieffer-Wolff dressed moment);
- `diagnostics.json`: local multiplet spectrum, Mott charge gap, `J_eff`, `H_2` residual, `t/U`, and basis-rotation checks.

## Workflow

1. Run the public `dft2model` end-to-end template (adapt `config.json` for a new material):
   ```bash
   cd "${DFT2MODEL_ROOT:-../dft2model}"
   PYTHONPATH=src python examples/srmno3_mott/run_e2e.py   # exports order0 and order2
   PYTHONPATH=src python examples/srmno3_mott/run.py       # single-run report
   ```
2. **Strong-coupling applicability gate** -- verify every item:
   - Local multiplet isolation: `gap_multiplet / |J_eff| >= 3` (or material-appropriate threshold);
   - Mott charge gap (`N +/- 1` sectors) `> 0` and `|J_eff| / gap_Mott <= 0.1` (record exact ratio);
   - `t / U <= 0.3` and clear scale separation between `|J_eff|` and bandwidth;
   - Bond-matrix residual against isotropic Heisenberg form:
     `||H_2 - (c I + J S . S)|| / ||H_2||`. If residual `> 1e-6`, report the
     anisotropic/DMI components explicitly -- never discard them.
3. Export both `observable_order = 0` and `observable_order = 2` and verify that
   the **Hamiltonian terms are bit-identical** (only the observable matrices
   change).
4. Record `J`, pair constant `c`, Mott gap, `|J_eff| / gap`, and `t / U`.

## Fail-Closed Conditions

- Unisolated low-energy multiplet or `gap_Mott <= 0` -> stop: "outside the localized Mott-insulator regime."
- `t / U` or `|J_eff| / gap_Mott` exceeds threshold -> stop and report breakdown of second-order perturbation theory.
- `order0` and `order2` Hamiltonians differ -> stop (implementation or export bug).
- Non-negligible DMI/non-XXZ terms present while user requests DSQSS QMC -> reject QMC route cleanly (see Skill 03).

## Acceptance Criteria

- `effective_model.json` passes `spinforge`'s canonical validator
  (`common.canonical_hamiltonian.compile_canonical_hamiltonian`).
- Diagnostics report `J`, `c`, `gap_Mott`, `|J_eff| / gap_Mott`, `t / U`, and
  `H_2` residual.
- Both `order0` and `order2` observables are exported with full provenance.

## Known Limits

- Covers second-order Schrieffer-Wolff downfolding (including the pair constant
  `c`); higher-order and multi-body terms are reported as `H_residual`.
- Itinerant metals and heavy-fermion systems are out of scope (see `AGENTS.md` Rule 10).
