---
name: 04-thermodynamics-tn
description: Compute finite-temperature E(T), C_v(T), chi(T), spin stiffness rho_s(T), and the ordering temperature T_N using L * rho_s(L, T) crossings and finite-size scaling (never the uniform chi peak), with explicit g^2 and energy-offset conventions.
---

# 04 - Thermodynamics and Ordering Temperature (`T_N`)

**Stage**: S4a
**Trigger**: Finite-temperature thermodynamics, susceptibility, or antiferromagnetic ordering temperature `T_N` is requested.

## Inputs and Outputs

- **Inputs**: `effective_model.json`, `supercell_shape`, temperature grid, and solver selection from Stage S3.
- **Outputs**: `{E(T), C_v(T), chi(T), rho_s(T), T_N}` with statistical/systematic error bars and finite-size scaling notes.

## Workflow

1. **Small-cluster anchor**: Run exact ED or TPQ (`quantum.thermal_driver`) on a small cluster (e.g., `2 x 2 x 2` or 8-site chain) to verify high-T limits, pair-constant offsets, and `g^2` susceptibility normalization against QMC.
2. **Large-scale QMC**: For unfrustrated 2D/3D models, run DSQSS/DLA:
   ```python
   from quantum.dsqss_driver import solve_dsqss
   result = solve_dsqss(model, {
       "supercell_shape": [L, L, L],
       "temperatures": temperatures,
       "processes": 8,
       "dsqss": {"nset": 10, "npre": 200, "ntherm": 300, "nmcs": 300, "seed": 7},
   })
   ```
   Or dispatch through the unified research layer:
   `run_calculation({... "capability": {"solver_id": "quantum-dsqss-dla"}})`.
3. **Mandatory `T_N` criterion**:
   - Compute `L * rho_s(L, T)` (`spin_stiffness` from DSQSS) across `L = 4, 6, 8, (10)` with true periodic lattice encoding.
   - Locate pairwise crossings `T_cross(L1, L2)` and extrapolate with
     `T_cross = T_N + a * L_eff^{-1/nu}` (`nu = 0.711` for 3D Heisenberg).
   - **Never** use the peak of the uniform susceptibility `chi(q = 0, T)` to estimate `T_N` (it stays at `~1.2-1.4 T_N` in the thermodynamic limit).
4. Report `E/N`, `C_v`, `chi` (explicitly noting `chi_moment = g^2 * chi_spin`), `rho_s`, and `T_N +/- error`.
5. Use `C_v(T)` peaks and staggered `S(Q)` growth only as supporting consistency checks, not as standalone `T_N` estimators.

## Reference Script

```bash
cd "${SPINFORGE_SCRIPTS:-spinforge/translation-invariant-spin-model-simplifier/scripts}"
SPINFORGE_DSQSS_ROOT=/path/to/dsqss PYTHONPATH=. python e2e/srmno3_3d_scaling.py \
  --model /path/to/order0/effective_model.json --sizes 4 6 8 --outdir /tmp/scaling
```

## Fail-Closed Conditions

- Extrapolating `T_N` from the uniform `chi(q = 0)` peak -> reject and switch to `L * rho_s` crossings.
- Including `L = 2` periodic clusters in finite-size scaling -> reject (`L = 2` double-bond artifact).
- Missing unit, pair-constant, onsite-drop, or `g^2` convention -> do not publish report.
- Missing error bars or independent anchor -> label `inconclusive`.

## Acceptance Criteria

- `L * rho_s` crossings converge smoothly with `L`; small-cluster `E/N` matches ED/TPQ within `2 sigma`.
- Report documents temperature grid, random seeds, MC sweeps, error bars, and finite-size uncertainty.

## Known Limits

- DSQSS supports only sign-free XXZ (+ `D (S^z)^2`, `h S^z`); frustrated or DMI models must use ED, MPS, or VMC.
- Finite-size scaling with `L <= 8` typically carries `~2-3%` systematic uncertainty in `T_N`; tighter bounds require larger `L` and longer runs.
