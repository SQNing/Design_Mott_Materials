# Mott / Strongly Correlated Materials Agent Kit

> Language: **English** (default) | [简体中文](zh/AGENTS.md)

This directory is the cross-repository agent orchestration layer on top of
`dft2model` and `spinforge`. It defines physics iron rules, a five-stage
fail-closed workflow, an environment probe, and six modular skills so an agent
can go from raw Wannier90 files to reproducible thermodynamics and inelastic
neutron scattering (INS) spectra without black-box guessing.

- **`dft2model`**: Wannier90 tight-binding data -> local multi-orbital cluster
  problem -> Schrieffer-Wolff downfolding -> `canonical-hamiltonian/v1`
  effective model with explicit `local-observables/v1` magnetic-moment
  operators.
- **`spinforge`**: Canonical-model solvers (symmetry/charge-blocked ED and
  cross-sector Lanczos, TPQ, Python SSE, ITensor DMRG and purification MPS with
  gate/warm-started TDVP, NetKet VMC, C++/MPI DSQSS directed-loop SSE, and
  covariance-whitened SAC/MaxEnt) plus validation scripts.

## 1. Five-Stage Workflow (Gated)

```text
S0 Environment    scripts/doctor.py --json -> report missing backends, never guess
S1 Wannier Intake wannier90_{hr.dat,win,wout} -> intake_spec.json
S2 Downfolding    intake_spec.json -> effective_model.json (canonical-hamiltonian/v1)
S3 Solver Routing model properties + doctor report -> solver_id + explicit limits
S4 Physics Run    thermodynamics (04) or INS spectroscopy (05) with error bars
S5 Verification   independent method/size crosscheck (<= 2 sigma) -> report
```

Each stage is owned by its corresponding skill. **Do not advance to the next
stage if the current stage's fail-closed gate fails.**

## 2. Physics Iron Rules (Fail-Closed)

1. **Contract first**: Solvers accept only validated `canonical-hamiltonian/v1`
   models (with `local-observables/v1` moment operators when computing magnetic
   response). Reject malformed inputs instead of inventing couplings.
2. **Localized Mott-insulator validity**: Schrieffer-Wolff downfolding requires
   a well-separated local multiplet and a charge gap much larger than `|t|` and
   `|J_eff|`. If `t/U`, `|J_eff|/charge_gap`, or multiplet separation fails the
   gate in Skill 02, **stop** and report that the material is outside the
   strong-coupling regime.
3. **Units and energy offsets**: Energies follow the model's input unit
   (typically `meV`). Keep two-body pair constants (Schrieffer-Wolff `c` term)
   in the spin energy; drop pure scalar onsite charge-reference shifts as
   defined by the spinforge contract. When moments carry a `g`-factor
   (`m = g * S`), `chi_moment = g^2 * chi_spin`. Always state units and
   conventions explicitly.
4. **Periodic cluster size**: Any periodic axis with bonds must have `L >= 3`
   to avoid the `L = 2` double-bond ring artifact. For DSQSS finite-size
   scaling, use `L >= 4` along every bonded periodic direction.
5. **Ordering temperature (`T_N`) criterion**: **Never** extrapolate
   antiferromagnetic `T_N` from the peak of the uniform susceptibility
   `chi(q = 0, T)` (in 3D it converges to `~1.2-1.4 T_N`, not `T_N`). Use
   spin-stiffness crossings `L * rho_s(L, T)`, Binder cumulant crossings, or
   staggered structure-factor scaling with `L_eff^{-1/nu}`.
6. **QMC sign-problem boundary**: DSQSS/DLA is a sign-free directed-loop SSE
   engine for unfrustrated Heisenberg/XXZ + single-ion anisotropy `D (S^z)^2` +
   longitudinal field `h S^z`. Reject frustrated geometries, DMI, Kitaev, or
   transverse fields for DSQSS instead of silently dropping terms; route those
   to ED, MPS/DMRG, or VMC.
7. **INS polarization factor**: Convert fractional reciprocal coordinates `q`
   to Cartesian using the reciprocal lattice basis before normalizing `q_hat`.
   Whenever `SU(2)` is broken (field, anisotropy, DMI), include off-diagonal
   cross terms `S^{ab}` (`a != b`) in `S_perp = Tr((I - q_hat q_hat^T) S)`.
   For isotropic Heisenberg models, `Tr(S) = 3 S^{zz}` while the transverse INS
   intensity is `S_perp = 2 S^{zz}`.
8. **SAC discipline**: Sample only on the final Sandvik isotherm (not across
   high-temperature annealing snapshots), account for `tau-tau` covariance from
   independent QMC runs, report spectral error bars, and use spectral moments
   (total weight, `<omega>`) rather than peak positions alone for quantitative
   checks.
9. **Independent crosscheck**: Every material-level numerical claim must be
   checked against at least one independent method or system-size family
   (e.g., ED/TPQ anchor vs. DSQSS within `2 sigma`). Without an independent
   check, label the result `inconclusive`.
10. **Scope boundary**: This kit targets localized strong-coupling spin and
    multiplet models from second-order perturbation theory. Itinerant metals,
    heavy fermions, and fermionic DMFT are out of scope.

## 3. Agent Operating Rules

- Always run `python mott-agent-kit/scripts/doctor.py --json` first and record
  `required_missing`. If a backend is missing, report the exact environment
  variable or install blocker rather than silently substituting another solver.
- Advance one stage at a time. Run large MPS/DMRG/QMC jobs with explicit
  timeouts and recorded random seeds.
- Diagnose numerical failures (dimension, memory, sign problem, convergence)
  instead of loosening tolerances to force a pass.
- Write all outputs to a dedicated run directory without overwriting user
  inputs. Every claim must be reproducible (command, git commit, host, seed).

## 4. Quick Start

Run from the parent directory containing sibling checkouts of `spinforge` and
`dft2model` (or set `DFT2MODEL_ROOT` and `SPINFORGE_SCRIPTS`):

```bash
# 0) Probe local backends
python spinforge/mott-agent-kit/scripts/doctor.py --json

# 1) Public end-to-end downfolding example (SrMnO3)
cd "$DFT2MODEL_ROOT" && PYTHONPATH=src python examples/srmno3_mott/run_e2e.py

# 2) Spinforge solver test suite
cd "$SPINFORGE_SCRIPTS" && PYTHONPATH=. python -m pytest tests/ -q
```

## 5. Skill Index

| Skill | Stage | Primary Artifact |
| --- | --- | --- |
| [01-wannier-intake](skills/01-wannier-intake/SKILL.md) | S1 | `intake_spec.json` |
| [02-dft2model-downfolding](skills/02-dft2model-downfolding/SKILL.md) | S2 | `effective_model.json` + diagnostics |
| [03-solver-selection](skills/03-solver-selection/SKILL.md) | S3 | solver/backend choice + declared limits |
| [04-thermodynamics-tn](skills/04-thermodynamics-tn/SKILL.md) | S4a | `E(T)`, `C_v(T)`, `chi(T)`, `rho_s(T)`, `T_N` |
| [05-spectroscopy-ins](skills/05-spectroscopy-ins/SKILL.md) | S4b | `S_perp(q, omega, T)` / SAC spectra |
| [06-crosscheck-report](skills/06-crosscheck-report/SKILL.md) | S5 | reproducible verification report |

## 6. Environment Variables

| Variable | Meaning |
| --- | --- |
| `DFT2MODEL_ROOT` | Path to `dft2model` checkout (defaults to sibling `../dft2model`) |
| `SPINFORGE_SCRIPTS` | Path to `spinforge/.../scripts` (auto-detected relative to this kit) |
| `SPINFORGE_JULIA_CMD` | Julia executable or fast wrapper (ITensor MPS/DMRG) |
| `SPINFORGE_DMRG_PROJECT` | Julia project directory containing `ITensors` / `ITensorMPS` |
| `SPINFORGE_NETKET_PYTHON` | Python executable inside the NetKet/JAX virtualenv |
| `SPINFORGE_DSQSS_ROOT` | Built DSQSS root containing `build/src/dla/dla` and `build/tool/dla_pre` |
| `SPINFORGE_PYTHON` | Python with `numpy`, `scipy`, `toml` used by `dla_pre` |
| `SPINFORGE_MPIRUN` | MPI launcher override (defaults to `mpirun` on `PATH`) |

## 7. Known Pitfalls

- **Pair constants**: `dft2model` pair matrices often include a Schrieffer-Wolff
  constant shift (e.g., `-1.899 meV/bond` for SrMnO3); this is part of the spin
  Hamiltonian and must be kept in `E/N`.
- **Pure scalar onsite shifts**: Charge-reference constants (e.g.,
  `30720.714 meV/site` in SrMnO3) are dropped by the spinforge contract; do not
  add them back into spin energies.
- **`g^2` susceptibility factor**: Model moments are `g * S`, whereas DSQSS
  measures dimensionless spin `m`; multiply DSQSS `chi` by `g^2` when comparing.
- **`L = 2` periodic double bonds**: A 2-site periodic axis counts each bond
  twice; start finite-size scaling at `L >= 4`.
- **3D finite-T MPS**: Bond dimension grows too fast for 3D finite-T clusters;
  use DSQSS for unfrustrated 3D models and reserve MPS for 1D and quasi-2D.
- **SAC ill-conditioning**: Peak positions are underdetermined at sparse `tau`
  or small `beta`; validate quantitatively via spectral moments and error bars.
