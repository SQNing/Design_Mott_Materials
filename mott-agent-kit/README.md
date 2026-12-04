# mott-agent-kit

> Language: **English** (default) | [简体中文](zh/README.md)

Cross-repository agent orchestration suite for `dft2model` and `spinforge`:
physics iron rules, a gated five-stage workflow, a one-command environment
doctor, and six modular skills. Designed so an agent can turn Wannier90 outputs
(`wannier90_hr.dat`, `.win`, `.wout`) into validated effective spin models,
finite-temperature thermodynamics, ordering temperatures (`T_N`), and inelastic
neutron scattering (INS) spectra in a reproducible, fail-closed way.

## Layout

```text
mott-agent-kit/
├── AGENTS.md                     # Entry point: iron rules, 5-stage gates, env vars, pitfalls
├── README.md                     # Overview and quick start
├── scripts/
│   └── doctor.py                 # Environment probe (Python/Julia/NetKet/MPI/DSQSS/GPU -> JSON)
└── skills/
    ├── 01-wannier-intake/SKILL.md          # Wannier90 -> intake_spec.json
    ├── 02-dft2model-downfolding/SKILL.md   # Downfolding + strong-coupling gate -> canonical model
    ├── 03-solver-selection/SKILL.md        # Solver routing (ED/TPQ/SSE/MPS/DMRG/VMC/DSQSS)
    ├── 04-thermodynamics-tn/SKILL.md       # E(T), C_v(T), chi(T), L*rho_s -> T_N
    ├── 05-spectroscopy-ins/SKILL.md        # T=0 / finite-T INS + SAC + S^{ab} cross terms
    └── 06-crosscheck-report/SKILL.md       # Crosscheck report template and checklist
```

## Quick Start

```bash
# 1) Probe available backends (JSON; reports missing env vars cleanly)
python mott-agent-kit/scripts/doctor.py --json
python mott-agent-kit/scripts/doctor.py --deep      # also import ITensor and NetKet/JAX

# 2) Run the public dft2model example (SrMnO3: Wannier -> ED -> downfolding -> export)
cd "${DFT2MODEL_ROOT:-../dft2model}"
PYTHONPATH=src python examples/srmno3_mott/run_e2e.py

# 3) Run the spinforge solver test suite
cd "${SPINFORGE_SCRIPTS:-translation-invariant-spin-model-simplifier/scripts}"
PYTHONPATH=. python -m pytest tests/ -q
```

## `doctor.py` Output (`mott-agent-kit/doctor/v1`)

Each component reports `status` in `{ok, degraded, missing, unknown}`:

- `python`: Python, `numpy`, `scipy`, and `toml` versions;
- `spinforge`: scripts path and import checks for core modules
  (`quantum.retained_ed`, `quantum.thermal_driver`, `quantum.dsqss_driver`,
  `quantum.sac`, `quantum.scattering`, `research.adapters`);
- `dft2model`: repository path (auto-detected via `DFT2MODEL_ROOT` or sibling
  `../dft2model`) and example availability;
- `julia`: `SPINFORGE_JULIA_CMD` / `julia` version (`--deep` imports `ITensors`);
- `netket`: `SPINFORGE_NETKET_PYTHON` availability (`--deep` imports `netket`
  and `jax` and reports devices);
- `mpi` / `dsqss`: MPI launcher, `SPINFORGE_DSQSS_ROOT` binaries (`dla`,
  `dla_pre`), and preprocessing Python dependencies;
- `gpu`: `nvidia-smi` detection;
- `required_missing` and `advice`: actionable summary (`--strict` exits 1 when
  any required backend is missing).

## Five Stages and Gates

| Stage | Skill | Fail-Closed Gate |
| --- | --- | --- |
| S0 Environment | `doctor.py` | Required backend missing -> report blocker |
| S1 Intake | 01 | `R = 0` block present, active space separated, assumptions tagged |
| S2 Downfolding | 02 | Isolated multiplet, Mott gap > 0, `t/U` & `\|J_eff\|/gap` valid, order-0/2 `H` bit-identical |
| S3 Routing | 03 | `capability_for` supported; no DMI/frustration routed to DSQSS |
| S4 Compute | 04 / 05 | Units, offsets, sizes, error bars complete; `T_N` via `L * rho_s` |
| S5 Report | 06 | At least one independent crosscheck `<= 2 sigma`, else `inconclusive` |

## Relationship to the Two Repositories

- `dft2model`: owns S1-S2 (Wannier90 I/O, local cluster problem,
  Schrieffer-Wolff downfolding, `canonical-hamiltonian/v1` and
  `local-observables/v1` export).
- `spinforge/translation-invariant-spin-model-simplifier/scripts`: owns S3-S4
  (`quantum/retained_ed.py`, `thermal_driver.py`, `sse_driver.py`,
  `dmrg_driver.py`, `vmc_driver.py`, `dsqss_driver.py`, `sac.py`,
  `scattering.py`, `research/adapters.py`, and `e2e/*`).

## Maintenance Rules

- Every command and import shown in a skill must match a real entry point in
  `dft2model` or `spinforge`.
- When adding a solver or observable, add unit tests and an e2e check first,
  then update Skills 03/04/05 and `AGENTS.md`.
- Keep this kit thin: do not duplicate solver code here.
