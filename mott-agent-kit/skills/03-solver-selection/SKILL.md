---
name: 03-solver-selection
description: Select the appropriate quantum solver (ED/TPQ, Python SSE, ITensor DMRG/MPS, NetKet VMC, C++/MPI DSQSS, or Sunny) from model properties and the doctor.py report, and explicitly declare solver limits; fail-closed on unsupported requests.
---

# 03 - Solver Selection

**Stage**: S3 (Routing + explicit capability declaration)
**Trigger**: A validated `effective_model.json` is ready and a solver backend must be chosen for ground-state, thermodynamic, or dynamical calculations.

## Decision Matrix (Model First, Then Hardware)

| Regime / Goal | Primary Solver | Fallback / Crosscheck |
| --- | --- | --- |
| Small clusters (<= 12-16 sites, exact spectrum / low T) | **Blocked ED / Lanczos** (`quantum.retained_ed`) | Exact/TPQ (`quantum.thermal_driver`) |
| 1D chains (including DMI / long-range bonds) | **DMRG** (ITensor) | Purification MPS (gate + warm-started TDVP) |
| Quasi-2D ladders/strips, complex DMI, finite-T thermodynamics | **Purification MPS** (`gate` default, `tdvp` opt-in) | Python SSE (sign-free only) |
| Large 2D/3D unfrustrated Heisenberg/XXZ + `D (S^z)^2` + `h S^z` | **DSQSS/DLA (MPI)** (`quantum.dsqss_driver`) | Python SSE (small clusters) / TPQ |
| 2D/3D frustrated ground state (GPU host) | **NetKet VMC** (`require_gpu=True` fails closed on CPU) | Small-cluster ED / DMRG |
| Classical / large-S limit | **Sunny** (Julia, environment-gated) | -- |

Explicit refusal list (never silently downgrade):
- **Frustrated geometry, DMI, Kitaev, or transverse fields -> DSQSS**: sign problem or unsupported terms; refuse cleanly and route to ED, MPS/DMRG, or VMC.
- **Itinerant electrons / fermionic DMFT**: out of scope for this kit.

## Workflow

1. Read `python mott-agent-kit/scripts/doctor.py --json` to confirm which backends are `ok`.
2. Query `spinforge`'s capability registry directly (do not guess support):
   ```python
   from research.adapters import capability_for
   capability_for(model, "quantum_thermodynamics", {"backend": "dsqss", ...})
   ```
3. Declare explicit limits: maximum cluster size, sign-problem constraints, finite-size gaps as `T -> 0`, and GPU requirements.
4. For DSQSS specifically, verify:
   - Pair terms are isotropic Heisenberg or XXZ (residual within tolerance);
   - Onsite terms are `C + D (S^z)^2 + h S^z`;
   - Periodic clusters have `L >= 4` along every bonded direction;
   - `SPINFORGE_DSQSS_ROOT` and MPI are available.
5. Record the selected `solver_id` (e.g., `quantum-dsqss-dla`) and rationale.

## Fail-Closed Conditions

- `capability_for` returns `unsupported` or `backend-not-connected` -> report the exact blocker; do not silently substitute an unapproved backend.
- Model terms conflict with solver assumptions (e.g., DMI sent to DSQSS) -> stop.
- `require_gpu=True` on a CPU-only host -> return `gpu-unavailable` and stop.

## Acceptance Criteria

- Selection record states `solver_id`, hardware target, rationale, limits, and failure modes.
- At least one independent second solver or smaller exact cluster is planned for Stage S5 crosscheck.

## Known Limits

- 3D finite-temperature MPS does not scale past tiny clusters; use DSQSS for unfrustrated 3D models.
- DSQSS `ck.dat` (transverse `G(k, tau)`) supports only `S = 1/2`; longitudinal `sf.dat` (`S^{zz}(k, tau)`) supports arbitrary spin `S`.
