---
name: 01-wannier-intake
description: Parse Wannier90 files (hr.dat, win, wout, POSCAR/centres) into a standardized intake_spec.json, select the active orbital manifold and electron filling, and lock physical inputs before downfolding.
---

# 01 - Wannier Intake

**Stage**: S1 (Wannier90 -> standardized intake specification)
**Trigger**: The user provides `wannier90_hr.dat` (plus `.win`, `.wout`, and optionally `POSCAR` / `centres.xyz`) and wants a strongly correlated effective model.

## Inputs and Outputs

| Input | Notes |
| --- | --- |
| `wannier90_hr.dat` | Required; real-space Wannier90 hopping Hamiltonian |
| `wannier90.win` / `.wout` | Recommended; projections, spin/SOC flags, lattice vectors, convergence |
| `POSCAR` / `centres.xyz` | Recommended; crystal structure and Wannier centers |

Output `intake_spec.json`:

```json
{
  "schema": "mott-agent-kit/intake/v1",
  "lattice_vectors": [[...], [...], [...]],
  "positions": [...],
  "orbitals": [{"index": 0, "label": "Mn-d", "angular": "d", "site": 0}],
  "active_space": {"selected_orbitals": [...], "criterion": "d-manifold", "cutoff_eV": 3.0},
  "electron_count": {"active_electrons": 3, "filling": "d3"},
  "interactions": {"U_eV": 4.0, "J_H_eV": 0.9, "source": "user-supplied"},
  "spin": {"soc": false, "quantization_axis": "z"},
  "hoppings": {"t_scale_eV": 0.2, "bandwidth_eV": 1.1, "fermi_gap_eV": 1.2},
  "provenance": {"files": {...}, "git": "...", "generated_at": "..."}
}
```

## Workflow

1. Parse `*_hr.dat` with `dft2model`'s built-in reader (do **not** write a custom parser):
   ```bash
   cd "${DFT2MODEL_ROOT:-../dft2model}"
   PYTHONPATH=src python - <<'PY'
   import json
   from dft2mott_model.io import read_wannier_hr
   from dft2mott_model.wannier import build_problem_from_wannier

   hr = read_wannier_hr("examples/srmno3_mott/inputs/SrMnO3_hr.dat")
   with open("examples/srmno3_mott/config.json") as f:
       config = json.load(f)
   problem, bonds = build_problem_from_wannier(hr, config)
   PY
   ```
2. Read projections, spin polarization, and SOC flags from `.win` and cross-check Wannier count and spread convergence in `.wout`.
3. Select the active manifold (typically transition-metal `d` orbitals or user-specified indices) and measure active/inactive hybridization (`d-p` leakage). If leakage exceeds the threshold, warn the user and request confirmation rather than silently expanding the active space.
4. Estimate the characteristic hopping scale `t` and active bandwidth for the Stage S2 strong-coupling gate.
5. Ask the user **only** for the minimal physical parameters not present in Wannier90 files:
   - Active-manifold electron count (e.g., `Mn^{4+} d^3 -> 3`);
   - Interaction parameters `U` (eV), `J_H` (eV), and whether SOC (`lambda_SOC`) is enabled.
   If the user asks for defaults, propose standard literature values, mark `"source": "assumption"` in `intake_spec.json`, and state them prominently in the report.
6. Write `intake_spec.json` and run `python mott-agent-kit/scripts/doctor.py --json`.

## Fail-Closed Conditions

- Missing `R = 0` block or orbital count mismatch against projections -> stop and report input inconsistency.
- Active manifold cannot be separated from spectator orbitals (hybridization leakage > 2x threshold) -> stop and ask the user to choose the active space.
- Missing electron count or `(U, J_H)` when assumptions are not permitted -> stop with `needs_input`.

## Acceptance Criteria

- `intake_spec.json` includes full provenance (input paths, git commit, timestamp).
- `t_scale_eV`, bandwidth, and `t/U` estimate are recorded.
- Every parameter not directly supplied by the user or data is explicitly tagged as `assumption`.

## Known Limits

- Reference example is cubic `SrMnO3` (`d^3`, `S = 3/2`); `f`-electron or multi-site correlated clusters require custom `config.json` setup.
- Only Wannier90 `*_hr.dat` format is parsed directly; other DFT tight-binding formats must be converted first.
