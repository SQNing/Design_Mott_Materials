"""Small, explicit contracts shared by the workflow and subprocess workers."""
import hashlib
import json
import math
import re
import sys
import os
from pathlib import Path
from importlib import metadata

SCRIPTS = Path(__file__).resolve().parents[1]
TASK_ALIASES = {"harmonic_spectrum": "spin_wave_spectrum",
                "thermodynamics": "classical_monte_carlo"}
DEFAULT_BUDGET = {"max_solver_runs": 16, "max_wall_time_seconds": None,
                  "max_memory_mb": 4096}
OBSERVABLES_SCHEMA_VERSION = "observables/v1"
# General harmonic weights are connected under observables.dynamic.
# Cross-momentum eigenvector tracking remains a separate deferred feature.
DEFERRED_OBSERVABLE_FEATURES = ("eigenvector_continuous_tracking",)


def validate_observables_block(block, backend=None):
    """Minimal observables/v1 shape check; raises ValueError on violation."""
    if not isinstance(block, dict):
        raise ValueError("observables block must be an object")
    if block.get("schema_version") != OBSERVABLES_SCHEMA_VERSION:
        raise ValueError("observables schema_version must be " + OBSERVABLES_SCHEMA_VERSION)
    provenance = block.get("provenance")
    if not isinstance(provenance, dict):
        raise ValueError("observables block requires provenance")
    for key in ("backend", "cluster", "sector", "convergence", "state"):
        if key not in provenance:
            raise ValueError("observables provenance missing " + key)
    if backend is not None and provenance["backend"] != backend:
        raise ValueError("observables provenance backend mismatch")
    if not isinstance(block.get("static"), dict) or "energy" not in block["static"]:
        raise ValueError("observables block requires static.energy")
    if "dynamic" not in block:
        raise ValueError("observables block requires a dynamic field (may be deferred)")
    dynamic = block.get("dynamic")
    if isinstance(dynamic, dict) and "spectral_weights" in dynamic:
        validate_spectral_weights_block(dynamic["spectral_weights"])
    return block


def validate_spectral_weights_block(block):
    """Shape check for observables.dynamic.spectral_weights (stage G5).

    The weights are only trustworthy when they add up: at every q the weights
    summed over bands have to reproduce the static structure factor carried in
    ``sum_rule``. That is the check that catches an observable operator dressed
    in a different frame than the dynamical matrix, which no amount of
    plausible-looking dispersion would reveal.
    """
    if not isinstance(block, dict):
        raise ValueError("spectral_weights must be an object")
    status = block.get("status")
    if status not in {"ok", "deferred", "unsupported"}:
        raise ValueError("spectral_weights status must be ok, deferred or unsupported")
    if status != "ok":
        if not block.get("reason"):
            raise ValueError("spectral_weights %s requires a reason" % status)
        return block
    if not block.get("polarization"):
        raise ValueError("spectral_weights requires a polarization")
    broadening = block.get("broadening")
    if not isinstance(broadening, dict) or broadening.get("kind") not in {"none", "lorentzian"}:
        raise ValueError("spectral_weights broadening must be none or lorentzian")
    if broadening.get("kind") == "lorentzian" and not isinstance(broadening.get("gamma"), (int, float)):
        raise ValueError("lorentzian broadening requires a numeric gamma")
    if broadening.get("kind") == "lorentzian" and (not math.isfinite(broadening["gamma"]) or broadening["gamma"] <= 0):
        raise ValueError("lorentzian broadening requires a finite positive gamma")
    points = block.get("q_points")
    if not isinstance(points, list) or not points:
        raise ValueError("spectral_weights requires q_points")
    totals = []
    for point in points:
        if not isinstance(point, dict) or not isinstance(point.get("q"), list):
            raise ValueError("spectral_weights q point requires a q vector")
        if len(point["q"]) != 3 or not all(math.isfinite(float(q)) for q in point["q"]):
            raise ValueError("spectral_weights requires finite 3D q vectors")
        bands = point.get("bands")
        if not isinstance(bands, list):
            raise ValueError("spectral_weights q point requires bands")
        total = 0.0
        for band in bands:
            if not isinstance(band, dict) or "omega" not in band or "weight" not in band:
                raise ValueError("spectral_weights band requires omega and weight")
            weight = float(band["weight"])
            if weight < 0.0 or not math.isfinite(weight):
                raise ValueError("spectral_weights band weight must be finite and non-negative")
            if not math.isfinite(float(band["omega"])) or float(band["omega"]) < 0:
                raise ValueError("spectral_weights frequencies must be finite and non-negative")
            total += weight
        totals.append(total)
    sum_rule = block.get("sum_rule")
    if not isinstance(sum_rule, dict) or sum_rule.get("kind") != "static_structure_factor":
        raise ValueError("spectral_weights requires a static_structure_factor sum_rule")
    values = sum_rule.get("values")
    if not isinstance(values, list) or len(values) != len(totals):
        raise ValueError("spectral_weights sum_rule must carry one value per q point")
    for value, total in zip(values, totals):
        if not math.isfinite(float(value)) or abs(float(value) - total) > 1.0e-8 * max(1.0, abs(total)):
            raise ValueError("spectral_weights sum_rule disagrees with the band weights")
    return block


def json_safe(value):
    if isinstance(value, complex):
        return {"kind": "complex", "re": value.real, "im": value.imag}
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if hasattr(value, "tolist"):
        return json_safe(value.tolist())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def digest(value):
    data = json.dumps(json_safe(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()


def restore_complex(value):
    if isinstance(value, dict):
        if value.get("kind") == "complex":
            return complex(value.get("re", value.get("real", 0.)),
                           value.get("im", value.get("imag", 0.)))
        return {k: restore_complex(v) for k, v in value.items()}
    if isinstance(value, list):
        return [restore_complex(v) for v in value]
    return value


def validate_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value):
        raise ValueError("action_id must be a short filename-safe identifier")
    return value


def task_name(name):
    return TASK_ALIASES.get(name, name)


def budget_for(request):
    result = {**DEFAULT_BUDGET, **request.get("budget", {})}
    for key in DEFAULT_BUDGET:
        value = result[key]
        if key == "max_wall_time_seconds" and value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError("budget must be positive and finite: " + key)
    if int(result["max_solver_runs"]) != result["max_solver_runs"]:
        raise ValueError("max_solver_runs must be an integer")
    result["max_solver_runs"] = int(result["max_solver_runs"])
    return result


def runtime_identity():
    versions = {}
    for package in ("numpy", "scipy"):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    # sys.executable can be a relative path in the launching process and an
    # absolute one in the worker; identity must not depend on that spelling.
    # abspath (not realpath) keeps a virtualenv's bin/python symlink intact:
    # resolving it would select the base interpreter and drop site-packages.
    executable = os.path.abspath(sys.executable) if sys.executable else sys.executable
    return {"python": sys.version.split()[0], "executable": executable,
            "packages": versions,
            "backend_environment": {k: os.environ[k] for k in ("SPINFORGE_JULIA_CMD",
                "SPINFORGE_JULIA_BIN", "SPINFORGE_JULIA_DEPOT", "SPINFORGE_DMRG_PROJECT", "SPINFORGE_NETKET_PYTHON",
                "DESIGN_MOTT_JULIA_BIN", "DESIGN_MOTT_JULIA_DEPOT") if k in os.environ}}


CODE_GROUPS = ("research", "common", "input", "simplify", "classical",
               "lswt", "three_dimensional", "cli", "quantum")

# Each task only depends on a subset of the source tree. Hashing per task scope
# keeps validation caches and reference chains valid when an unrelated backend
# changes. Groups are names of immediate subdirectories of scripts/.
TASK_CODE_GROUPS = {
    "classical_ground_state": ("common", "classical", "three_dimensional", "research"),
    "spin_wave_spectrum": ("common", "lswt", "three_dimensional", "research"),
    "classical_monte_carlo": ("common", "three_dimensional", "research"),
    "classical_finite_size": ("common", "three_dimensional", "research"),
    "quantum_low_energy": ("common", "three_dimensional", "quantum", "research"),
    "quantum_thermodynamics": ("common", "three_dimensional", "quantum", "research"),
    "quantum_finite_size": ("common", "three_dimensional", "quantum", "research"),
    "quantum_ground_state_dmrg": ("common", "three_dimensional", "quantum", "research"),
    "quantum_ground_state_vmc": ("common", "three_dimensional", "quantum", "research"),
    "fourier_exchange_spectrum": ("common", "three_dimensional", "research"),
    "dipolar_ewald": ("common", "three_dimensional", "research"),
    # Comparison tasks touch every registered solver backend plus the full
    # research layer; keep them on the widest scope.
    "reduction_validation": CODE_GROUPS,
    "mechanism_test": CODE_GROUPS,
}


def task_code_groups(task):
    return tuple(TASK_CODE_GROUPS.get(task, CODE_GROUPS))


def _group_hashes(selected):
    hashes = {}
    for directory in selected:
        root = SCRIPTS / directory
        if not root.is_dir():
            continue
        per_group = {}
        for p in sorted(p for p in root.iterdir() if p.suffix in {".py", ".jl", ".sh"}):
            per_group[str(p.relative_to(SCRIPTS))] = hashlib.sha256(p.read_bytes()).hexdigest()
        hashes[directory] = digest(per_group)
    return hashes


def code_identity(groups=None):
    """Identity of the selected code groups plus the runtime.

    With ``groups=None`` every known group is hashed (legacy full identity).
    A scoped identity stays valid when unrelated backend code changes, so
    validation caches and reference chains survive edits to other solvers.
    """
    selected = tuple(groups) if groups is not None else CODE_GROUPS
    unknown = sorted(set(selected) - set(CODE_GROUPS))
    if unknown:
        raise ValueError("unknown code group: " + ",".join(unknown))
    group_hashes = _group_hashes(selected)
    identity = {"groups": sorted(selected), "group_hashes": group_hashes,
                "source_hash": digest(group_hashes), "runtime": runtime_identity()}
    if groups is None:
        # Legacy shape: no explicit scope means "the full tree".
        identity.pop("groups")
    return identity


def same_code_identity(recorded):
    """A recorded identity is reusable iff its scoped code is unchanged."""
    if not isinstance(recorded, dict) or "source_hash" not in recorded:
        return False
    groups = recorded.get("groups")
    if groups is None or "group_hashes" not in recorded:
        # Legacy full-tree record: compare against the full identity.
        return recorded == code_identity()
    fresh = code_identity(groups=groups)
    if recorded.get("runtime") != fresh.get("runtime"):
        return False
    return all(recorded["group_hashes"].get(group) == fresh["group_hashes"].get(group)
               for group in groups)

