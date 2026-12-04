---
name: 05-spectroscopy-ins
description: Compute T=0 and finite-temperature dynamical structure factors and INS intensities S_perp(q, omega, T) via exact Lehmann, purification MPS real-time dynamics, or DSQSS S(q, tau) + covariance-whitened SAC/MaxEnt, with reciprocal-lattice polarization factors and off-diagonal S^{ab} cross terms.
---

# 05 - Spectroscopy and Inelastic Neutron Scattering (INS)

**Stage**: S4b
**Trigger**: Spin dynamical structure factors, INS intensities `S_perp(q, omega, T)`, or spectral functions are requested.

## Method Selection

| Regime | Route |
| --- | --- |
| Small clusters (exact) | `quantum.finite_temperature_response` (diagonal) or `finite_temperature_tensor_response` (full `S^{ab}` tensor) |
| 1D / quasi-2D `T = 0` or finite-T real-time dynamics (incl. complex DMI) | `quantum.dynamical_response` (`mps_dynamics.jl` for `T = 0`) and `quantum.finite_temperature_mps_response.mps_finite_temperature_response` (`run_thermal_mps_dynamics.jl` for finite `T`) |
| 3D finite-T spectra (sign-free) | DSQSS `S^{zz}(q, tau)` (`sf.dat`) + **SAC** (`quantum/sac.py`, Sandvik isotherm + `tau-tau` covariance) with MaxEnt crosscheck |
| Classical / linear spin-wave limit | Sunny / LSWT (optional, outside core gate) |

## Critical Physics Checks

1. **Reciprocal-lattice momentum conversion**: Input `q` is in fractional reciprocal lattice units (r.l.u.). Always convert `q` to Cartesian via `scattering.reciprocal_basis` / `unit_wavevector(q, reciprocal_lattice)` before normalizing `q_hat` -- especially for non-cubic (hexagonal, monoclinic, orthorhombic) lattices.
2. **Transverse INS projection**:
   `S_perp(q, omega) = sum_{a,b} (delta_{ab} - q_hat_a q_hat_b) S^{ab}(q, omega)`.
   - Isotropic `SU(2)`-symmetric models without field: off-diagonal terms cancel and `S^{xx} = S^{yy} = S^{zz}`, so `Tr(S) = 3 S^{zz}` while the transverse INS intensity is **`S_perp = 2 S^{zz}`**.
   - Broken `SU(2)` (field, anisotropy, DMI): **must** set `include_cross_terms=True`; omitting `S^{ab}` (`a != b`) causes severe systematic error.
3. **`q = 0` handling**: The polarization factor is undefined at `q = 0` and raises by default; `on_zero_q="mean"` is allowed strictly for diagnostics.
4. **SAC discipline**: Sample on the final Sandvik isotherm (`sac_solve`), estimate the `tau-tau` covariance matrix across independent QMC runs (`estimate_covariance`), and report spectral error bars.
5. **Ill-conditioning**: Peak positions in SAC are indicative only; validate quantitatively using spectral moments (total weight and `<omega>`) and `chi^2 / pt`.
6. **DSQSS channel note**: `sf.dat` gives longitudinal `S^{zz}(k, tau)` for arbitrary spin `S`; `ck.dat` gives transverse `G(k, tau)` for `S = 1/2` only.

## Workflow

1. **Exact small-cluster benchmark** (always run first when feasible):
   ```python
   from quantum.finite_temperature_response import (
       finite_temperature_response, finite_temperature_tensor_response)
   from quantum.scattering import finite_temperature_ins

   payload = finite_temperature_ins(model, request, include_cross_terms=True)
   # payload["q_points"][i]["temperatures"][j]["s_perp"] and ["cross_terms"]
   ```
   Compare `observable_order = 0` vs. `2` when studying virtual-charge dressing effects.
2. **3D finite-temperature spectra (DSQSS + SAC)**:
   ```bash
   cd "${SPINFORGE_SCRIPTS:-spinforge/translation-invariant-spin-model-simplifier/scripts}"
   SPINFORGE_DSQSS_ROOT=/path/to/dsqss PYTHONPATH=. python e2e/srmno3_3d_ins_sac.py \
     --model /path/to/order0/effective_model.json --size 4 --temperature 4.3 --ntau 40
   ```
3. **Built-in verification scripts**:
   - `e2e/verify_sac.py` (SAC vs. exact Lehmann moments)
   - `e2e/verify_sac_covariance.py` (covariance-whitened SAC + error bars)
   - `e2e/verify_cross_ins.py` (off-diagonal `S^{ab}` tensor contraction)
   - `e2e/verify_finite_t_mps.py` (finite-T MPS real-time response incl. complex DMI)
4. Export `S_perp(q, omega, T)` via `write_spectrum_table` (CSV) and `write_ins_json` (JSON), documenting channel, `g`-factor, broadening, and SAC parameters.

## Fail-Closed Conditions

- Normalizing fractional `q` directly without reciprocal-lattice conversion on a non-orthogonal lattice -> reject.
- Using diagonal-only INS on an `SU(2)`-broken model -> reject and recompute with `include_cross_terms=True`.
- SAC output without isotherm sampling, error bars, or an independent check -> label `inconclusive`.
- Attempting 3D finite-T MPS without explicit cluster-size feasibility check -> stop.

## Acceptance Criteria

- Exact clusters: `S_perp >= 0` (within broadening tolerance); diagonal tensor entries match single-component response; `S^{ab} = conj(S^{ba})`.
- DSQSS + SAC: reasonable `chi^2 / pt`, spectral moments agree with independent reference, and `q`/`T` trends are physically consistent (e.g., softening at the antiferromagnetic zone corner as `T -> T_N`, near-elastic weight at `Gamma`).

## Known Limits

- Frustrated/DMI QMC dynamics are blocked by the sign problem (cannot use DSQSS).
- Dense `(q, T)` 3D SAC scans are compute-intensive; budget MPI cores and multiple independent seeds accordingly.
