"""DMRG backend driver (ITensor.jl) — stage D.

Mirrors the Sunny driver contract: probe the Julia route, fail closed with
``backend-not-connected`` when ITensor cannot be reached, never fall back to
another backend. The heavy lifting lives in ``run_dmrg_itensor.jl``; this
module compiles the OpSum payload, manages the subprocess, and maps the
result onto the solver response conventions used by ``ed_solver``.

Task entry: ``solve_quantum_dmrg(system, request)`` (workflow dispatch).
"""

import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path

from common.julia_environment import probe_julia_environment
from quantum.mpo_compiler import compile_opsum, compile_retained_opsum,estimate_spin_mps_workspace
from quantum.retained_operators import positive
from common.physical_observables import summarize_physical_measurements

_SCRIPT_DIR = Path(__file__).resolve().parent
_DMRG_SCRIPT = _SCRIPT_DIR / "run_dmrg_itensor.jl"
_PROJECT_ROOT = _SCRIPT_DIR.parents[1]
_DMRG_ENV = Path(os.environ.get("SPINFORGE_DMRG_PROJECT",str(_PROJECT_ROOT / ".julia-env-dmrg")))

_CONTRACT = "dmrg_ground_state/v1"


def _not_connected(detail):
    return {
        "status": "backend-not-connected",
        "backend": {"name": "ITensor.jl", "mode": "DMRG"},
        "blocker": detail,
        "limitations": ["DMRG backend requires a Julia interpreter with the "
                        ".julia-env-dmrg environment instantiated (ITensors + "
                        "ITensorMPS); no silent fallback to another backend."],
    }


def _julia_command():
    """(command_prefix, env_extra, available, detail) for the DMRG Julia route."""
    probe = probe_julia_environment()
    override = os.environ.get("SPINFORGE_JULIA_CMD") or os.environ.get("DESIGN_MOTT_JULIA_CMD")
    if override:
        # A wrapper *script* (shebang line) is used verbatim: it selects its own
        # project and compilation flags.  A bare interpreter path, however, must
        # still be given the DMRG project, otherwise the caller silently loses
        # the environment and ITensors cannot be loaded.
        parts = shlex.split(override)
        script = False
        try:
            with open(parts[0], "rb") as handle:
                script = handle.read(2) == b"#!"
        except OSError:
            script = False
        if script:
            return (parts, {}, probe["available"], probe["detail"])
        parts += ["--project=%s" % _DMRG_ENV, "--startup-file=no",
                  "--history-file=no", "--compiled-modules=no", "--pkgimages=no"]
        return (parts, {}, probe["available"], probe["detail"] + " (override)")
    if probe["source"] == "project-wrapper":
        # The wrapper selects the project via SPINFORGE_JULIA_PROJECT.
        return ([probe["command"]], {"SPINFORGE_JULIA_PROJECT": str(_DMRG_ENV)},
                probe["available"], probe["detail"])
    prefix = shlex.split(probe["command"])
    prefix += ["--project=%s" % _DMRG_ENV, "--startup-file=no",
               "--history-file=no", "--compiled-modules=no", "--pkgimages=no"]
    return (prefix, {}, probe["available"], probe["detail"] + (" (override)" if override else ""))


def solve_quantum_dmrg(system, request):
    """DMRG ground state of the periodic cluster (chains and 2D strips)."""
    retained = isinstance(system, dict) and system.get("schema_version") == "canonical-hamiltonian/v1"
    spin = None if retained else float(request["spin"])
    prefix, env_extra, julia_ok, detail = _julia_command()
    if not julia_ok:
        return _not_connected("julia route unavailable: " + detail)
    if not (_DMRG_ENV / "Manifest.toml").is_file():
        return _not_connected(
            "ITensor environment not instantiated: %s has no Manifest.toml; "
            "run `julia --project=%s -e 'using Pkg; Pkg.instantiate()'`"
            % (_DMRG_ENV, _DMRG_ENV))

    try:
        spec = compile_retained_opsum(system, request) if retained else compile_opsum(system, spin, request)
        if spec["site_count"]<2:
            raise ValueError("two-site DMRG requires at least two sites; quantum_low_energy supports a single site")
        if not retained:
            spec.update(estimate_spin_mps_workspace(spec,request))
    except ValueError as exc:
        return {"status": "invalid_request", "task": "quantum_dmrg_ground_state",
                "blocker": str(exc)}
    spec["parameters"] = {
        "nsweeps": int(request.get("dmrg_sweeps", 12)),
        "maxdim": int(request.get("dmrg_maxdim", 200)),
        "cutoff": float(request.get("dmrg_cutoff", 1e-12)),
        # Optional density-matrix perturbation expands the optimization space;
        # the backend turns it off for the final three sweeps.
        "noise": float(request.get("dmrg_noise", 0.0)),
        # Extensive criteria are enforced per site (see run_dmrg_itensor.jl).
        "energy_tol": float(request.get("dmrg_energy_tol", 1e-10)),
        "variance_tol": float(request.get("dmrg_variance_tol", 1e-6)),
        "truncation_tol": float(request.get("dmrg_truncation_tol", 1e-10)),
        "observables": (request.get("observables", True) is True or bool(
            set(request.get("observables") or []) & {"local_density_matrices", "entanglement"}))
                       if retained else bool(request.get("observables", True)),
        "seed": int(request.get("seed", 0)),
    }

    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8",
                                     delete=False) as handle:
        payload_path = Path(handle.name)
        json.dump(spec, handle)
    env = dict(os.environ)
    env.update(env_extra)
    command = prefix + [str(_DMRG_SCRIPT), str(payload_path)]
    timeout = None if request.get("dmrg_timeout_seconds") is None else positive(request["dmrg_timeout_seconds"],"dmrg_timeout_seconds")
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"status": "inconclusive", "backend": {"name": "ITensor.jl", "mode": "DMRG"},
                "blocker": "dmrg subprocess exceeded timeout_seconds=%g" % timeout}
    if completed.returncode != 0:
        return {"status": "error",
                "backend": {"name": "ITensor.jl", "mode": "DMRG"},
                "error": {"code": "dmrg-subprocess-failed",
                          "message": completed.stderr.strip()[-2000:]}}
    result = json.loads(completed.stdout.strip().splitlines()[-1])

    diag = result["diagnostics"]
    converged = bool(result["converged"])
    correlations = result.get("correlations") or {}
    n = spec["site_count"]
    sz_sz = correlations.get("sz_sz")
    dot = correlations.get("dot")
    observables = None
    if dot is not None:
        observables = {
            "correlation_dot_flat": dot,
            "correlation_sz_sz_flat": sz_sz,
            "correlation_layout": correlations.get("layout"),
            "mps_order": spec["mps_order"],
            "bond_entropies": result["entanglement"]["bond_entropies"],
        }
    if retained and spec["parameters"]["observables"]:
        density = result.get("local_density_matrices", [])
        observables = {"basis": "input retained basis", "mps_order": spec["mps_order"],
                      "local_density_matrices": [
                          {"site": spec["mps_order"][i], "matrix": record}
                          for i, record in enumerate(density)],
                      "bond_entropies": result["entanglement"]["bond_entropies"],
                      "entropy_base": "e"}
    def _num(value):
        # null (None) marks non-finite diagnostics from starved runs.
        return float(value) if value is not None else float("nan")
    physical = spec.get("physical_measurement")
    physical_result = summarize_physical_measurements(physical,
        [complex(z["real"], z["imag"]) for z in result.get("physical_values", [])],
        state="expectation on the final variational MPS") if physical else None
    dynamics = None
    if spec.get("dynamics"):
        from quantum.dynamical_response import summarize_mps_dynamics
        dynamics = summarize_mps_dynamics(spec["dynamics"], result.get("dynamical_response", []),
                                          _num(result["energy"]), converged)
        if observables is None:
            observables = {}
        observables["dynamic"] = {"response": dynamics}

    return {
        "status": "ok" if converged and (dynamics is None or dynamics["status"] == "ok") else "inconclusive",
        "schema_version": _CONTRACT,
        "method": "dmrg-itensor",
        "backend": {"name": "ITensor.jl", "mode": "DMRG",
                    "environment": str(_DMRG_ENV)},
        **({"local_dimension": spec["local_dim"], "term_mapping": spec["term_mapping"],
            "onsite_term_count": spec["onsite_term_count"], "pair_term_count": spec["pair_term_count"],
            "estimated_workspace_bytes": spec["estimated_workspace_bytes"],
            "input_payload_path": str(payload_path)} if retained else {"spin": spin}),
        "supercell_shape": spec["supercell_shape"],
        "site_count": n,
        "geometry": spec["geometry"],
        "conserve_sz": spec["conserve_sz"],
        "charge_symmetry": spec.get("charge_symmetry"),
        "tensor_storage": result.get("tensor_storage"),
        "has_u1_symmetry":spec.get("has_u1_symmetry"),"sz_total":spec.get("sz_total"),
        "mps_order":spec["mps_order"],
        "estimated_workspace_bytes":spec["estimated_workspace_bytes"],
        "energy": _num(result["energy"]),
        "energy_per_site": _num(result["energy_per_site"]),
        "converged": converged,
        "claim_level": "variational_upper_bound",
        "convergence": {
            "variance": _num(diag["variance"]),
            "variance_per_site": _num(diag["variance_per_site"]),
            "delta_e_last_sweep": _num(diag["delta_e_last_sweep"]),
            "delta_e_per_site": _num(diag["delta_e_per_site"]),
            "truncation_discard": _num(diag["truncation_discard"]),
            "criteria": diag["criteria"],
            "sweep_energies": [_num(v) for v in diag["sweep_energies"]],
            "sweep_maxlinkdim": [int(v) for v in diag["sweep_maxlinkdim"]],
            "sweep_max_truncation_error": [_num(v) for v in diag["sweep_max_truncation_error"]],
            "final_maxlinkdim": int(diag["sweep_maxlinkdim"][-1]),
        },
        "parameters": spec["parameters"],
        "observables": observables,
        "physical_observables": physical_result,
        "limitations": [
            "Finite periodic cluster; no thermodynamic-limit extrapolation is performed or implied.",
            "Any finite geometry can be mapped to this MPS ordering; wider cuts may require much larger bond dimension.",
            "Variational DMRG energy is an upper bound; convergence diagnostics do not certify the global minimum.",
            "Extensive convergence diagnostics (variance, sweep energy change) "
            "are certified per site; totals are reported for provenance.",
        ],
    }
