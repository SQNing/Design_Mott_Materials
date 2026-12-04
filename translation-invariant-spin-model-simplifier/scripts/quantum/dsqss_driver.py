"""DSQSS (Discrete Space Quantum Systems Solver) backend for spin models.

DSQSS is a C++/MPI directed-loop SSE engine.  This module compiles a
``canonical-hamiltonian/v1`` model into DSQSS/DLA input and runs it, so that
large 2D/3D spin models can be simulated far beyond the reach of the pure-Python
SSE.  The supported model class is intentionally narrow and checked up front:

* one common local dimension ``d`` per site, i.e. a spin ``S = (d-1)/2``;
* scalar onsite terms (their trace is returned as an energy offset);
* two-body terms that are a linear combination of ``Sz Sz`` and
  ``(S+ S- + S- S+)/2`` (XXZ form), with a residual check.

The environment must provide a built DSQSS tree.  ``SPINFORGE_DSQSS_ROOT``
points at it (it must contain ``build/src/dla/dla`` and ``build/tool/dla_pre``);
``SPINFORGE_MPIRUN`` optionally overrides the MPI launcher.  Without them the
driver reports ``backend-not-connected`` instead of failing obscurely.
"""

import json
import math
import os
import sys
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

_SCHEMA = "canonical-hamiltonian/v1"
_MAX_RESIDUAL = 1e-8


def _dsqss_root():
    root = os.environ.get("SPINFORGE_DSQSS_ROOT")
    if not root:
        return None
    path = Path(root)
    if not (path / "build" / "src" / "dla" / "dla").is_file():
        return None
    return path


def _mpirun():
    override = os.environ.get("SPINFORGE_MPIRUN")
    if override:
        return override
    found = shutil.which("mpirun")
    if found:
        return found
    for candidate in ("/opt/homebrew/bin/mpirun", "/usr/local/bin/mpirun"):
        if Path(candidate).is_file():
            return candidate
    return None


def spin_operators(dimension):
    """Standard Sx, Sy, Sz, Sp, Sm for spin S = (d-1)/2 (m = S..-S order)."""
    if dimension < 2:
        raise ValueError("DSQSS spin models need local dimension 2S+1 >= 2")
    spin = 0.5 * (dimension - 1)
    magnetization = np.array([spin - i for i in range(dimension)])
    sz = np.diag(magnetization)
    sp = np.zeros((dimension, dimension))
    sm = np.zeros((dimension, dimension))
    for i in range(dimension):
        m = magnetization[i]
        # S+ |m> = sqrt(S(S+1) - m(m+1)) |m+1>; m+1 sits at i-1 in this order
        if i - 1 >= 0:
            sp[i - 1, i] = math.sqrt(spin * (spin + 1) - m * (m + 1))
        # S- |m> = sqrt(S(S+1) - m(m-1)) |m-1>; m-1 sits at i+1
        if i + 1 < dimension:
            sm[i + 1, i] = math.sqrt(spin * (spin + 1) - m * (m - 1))
    return {"Sz": sz, "Sp": sp, "Sm": sm}


def xxz_decomposition(matrix, dimension):
    """Return (Jz, Jxy, residual, offset) for h ~= Jz SzSz + Jxy (SxSx+SySy).

    The residual is the relative Frobenius norm of the remainder; a scalar
    identity part is returned separately as ``offset``.
    """
    operators = spin_operators(dimension)
    sz, sp, sm = operators["Sz"], operators["Sp"], operators["Sm"]
    h = np.asarray(matrix, dtype=complex)
    if h.shape != (dimension * dimension, dimension * dimension):
        raise ValueError("pair matrix shape does not match the local dimension")
    if np.max(np.abs(h - h.conj().T)) > 1e-10:
        raise ValueError("DSQSS pair matrix must be Hermitian")
    offset = float(np.trace(h).real / h.shape[0])
    h = h - offset * np.eye(h.shape[0])
    zz = np.kron(sz, sz)
    xx_yy = 0.5 * (np.kron(sp, sm) + np.kron(sm, sp))
    jz = float(np.real(np.sum(zz * h) / np.sum(zz * zz)))
    jxy = float(np.real(np.sum(xx_yy * h) / np.sum(xx_yy * xx_yy)))
    residual = float(np.linalg.norm(h - jz * zz - jxy * xx_yy) / max(np.linalg.norm(h), 1e-30))
    return jz, jxy, residual, offset


def model_spin_operators(model, dimension):
    """Spin operators in the model's retained local basis, from its moment.

    dft2model exports the magnetic-moment matrices in the retained basis; they
    are ``g * S`` for the multiplet, so the spin operators are ``m / g``.  The
    local basis may be rotated relative to the textbook ``m = S..-S`` ordering,
    which does not affect an isotropic Heisenberg Hamiltonian's thermodynamics.
    Returns (operators dict, g, source) where source is "observable" or
    "standard".
    """
    spin = 0.5 * (dimension - 1)
    operators = spin_operators(dimension)
    block = (model or {}).get("physical_observables") or {}
    records = block.get("operators") or []
    for record in records:
        components = [str(c) for c in (record.get("components") or [])]
        matrices = record.get("matrices") or []
        if not {"x", "y", "z"} <= set(components) or len(matrices) != len(components):
            continue
        index = {component: components.index(component) for component in ("x", "y", "z")}
        return ({"x": np.asarray(matrices[index["x"]], dtype=complex),
                 "y": np.asarray(matrices[index["y"]], dtype=complex),
                 "z": np.asarray(matrices[index["z"]], dtype=complex)},
                1.0, "observable")
    # Fallback: standard S matrices (g = 1); g is recovered by the caller from
    # the moment spectrum when available.
    return ({"x": 0.5 * (operators["Sp"] + operators["Sm"]),
             "y": -0.5j * (operators["Sp"] - operators["Sm"]),
             "z": operators["Sz"]}, 1.0, "standard")


def isotropic_decomposition(matrix, spin_operators_dict):
    """Fit h ~= c sum_a m_a (x) m_a and return (c, g, residual).

    ``g`` is read from the maximum |m_z| eigenvalue so that the spin-spin
    coupling ``J = c g^2`` is in the same units as the model Hamiltonian.
    """
    h = np.asarray(matrix, dtype=complex)
    dimension = h.shape[0]
    if dimension != int(round(math.sqrt(h.shape[0]))) ** 2:
        raise ValueError("pair matrix shape is not (d^2, d^2)")
    d = int(round(math.sqrt(h.shape[0])))
    basis = (np.kron(spin_operators_dict["x"], spin_operators_dict["x"]) +
             np.kron(spin_operators_dict["y"], spin_operators_dict["y"]) +
             np.kron(spin_operators_dict["z"], spin_operators_dict["z"]))
    offset = float(np.trace(h).real / h.shape[0])
    h = h - offset * np.eye(h.shape[0])
    coefficient = float(np.real(np.sum(basis * h) / np.sum(basis * basis)))
    residual = float(np.linalg.norm(h - coefficient * basis) / max(np.linalg.norm(h), 1e-30))
    return coefficient, residual, offset


def cluster_terms(model, shape, boundary="open"):
    """Site-indexed (sites, matrix) terms of the finite cluster."""
    from quantum.retained_operators import compile_retained_operators
    operators = compile_retained_operators(model, list(shape), boundary=boundary,
                                           max_memory_mb=8192)
    return operators


def _site_positions(model, shape, basis_count):
    positions = []
    for cell in np.ndindex(*shape):
        for basis in range(basis_count):
            position = model["lattice_structure"]["basis_sites"][basis].get("position") or [0.0, 0.0, 0.0]
            positions.append([float(cell[i] + position[i]) for i in range(3)])
    return positions


def compile_dsqss_inputs(model, request):
    """Build the DSQSS std.toml dictionary for every temperature."""
    if model.get("schema_version") != _SCHEMA:
        raise ValueError("DSQSS backend requires a validated canonical Hamiltonian")
    shape = tuple(int(x) for x in request["supercell_shape"])
    temperatures = [float(t) for t in request["temperatures"]]
    boundary = str(request.get("boundary", "periodic"))
    processors = int(request.get("processes", 4))
    parameters = request.get("dsqss") or {}
    seed = int(parameters.get("seed", 31415))
    nset = int(parameters.get("nset", 5))
    npre = int(parameters.get("npre", 100))
    ntherm = int(parameters.get("ntherm", 100))
    nmcs = int(parameters.get("nmcs", 100))

    operators = cluster_terms(model, shape, boundary)
    dimension = operators.local_dimension
    if dimension < 2:
        raise ValueError("DSQSS spin models need local dimension 2S+1 >= 2")
    spin = 0.5 * (dimension - 1)
    positions = _site_positions(model, shape, operators.basis_count)

    spin_operators_model, _g, source = model_spin_operators(model, dimension)
    if source == "observable":
        moment_z = spin_operators_model["z"]
        g_factor = float(np.max(np.abs(np.linalg.eigvals(moment_z)))) / spin
    else:
        g_factor = 1.0

    onsite_constant = 0.0
    pair_constant = 0.0
    bond_types = {}
    bonds = []
    for sites, matrix in operators.terms:
        matrix = np.asarray(matrix, complex)
        sites = tuple(int(site) for site in sites)
        if len(sites) == 1:
            mean = float(np.trace(matrix).real / dimension)
            if np.linalg.norm(matrix - mean * np.eye(dimension)) > 1e-9:
                raise ValueError("DSQSS backend supports scalar onsite terms only")
            onsite_constant += mean
            continue
        if len(sites) != 2:
            raise ValueError("DSQSS backend supports one- and two-body terms only")
        if source == "observable":
            # fit in the model's own moment basis; J is the spin-spin coupling
            coefficient, residual, pair_offset = isotropic_decomposition(matrix, spin_operators_model)
            pair_constant += pair_offset
            if residual > 1e-6:
                raise ValueError("DSQSS backend supports isotropic Heisenberg pair terms only "
                                 "(relative residual %.2e in the moment basis)" % residual)
            J = coefficient * g_factor * g_factor
            key = (round(-J, 10), round(-J, 10))
        else:
            jz, jxy, residual, pair_offset = xxz_decomposition(matrix, dimension)
            pair_constant += pair_offset
            if residual > _MAX_RESIDUAL:
                raise ValueError(
                    "DSQSS backend supports XXZ pair terms only (relative residual %.2e)" % residual)
            key = (round(-jz, 10), round(-jxy, 10))
        if key not in bond_types:
            bond_types[key] = len(bond_types)
        bonds.append((sites[0], sites[1], bond_types[key]))
    if not bonds:
        raise ValueError("DSQSS backend requires at least one two-body term")

    # All bonds are explicit inside the single unitcell (including the wrap
    # bonds for a periodic cluster), so no boundary crossing is declared.
    bc = [False, False, False]
    lattice_vectors = (model.get("lattice_structure") or {}).get("lattice_vectors") \
        or [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    keys = list(bond_types)
    # DSQSS' XXZ model stores H = -Jz Sz Sz - Jxy (Sx Sx + Sy Sy); the fitted
    # coefficients were already converted to these parameters above.
    hamiltonian = {
        "model": "spin", "M": int(2 * spin),
        "Jz": [jz for jz, _ in keys], "Jxy": [jxy for _, jxy in keys], "h": 0.0,
    }
    return {
        "site_count": operators.site_count, "local_dimension": dimension,
        "spin": spin, "positions": positions, "bonds": bonds,
        "bond_keys": keys, "boundary": boundary,
        "lattice_parameter": {
            "name": "spinforge-cluster", "dim": 3,
            "L": [1, 1, 1], "bc": bc,
            "basis": [[float(v) for v in row] for row in lattice_vectors],
        },
        "hamiltonian": hamiltonian,
        "energies": {
            "beta": [1.0 / temperature for temperature in temperatures],
            "temperatures": temperatures,
            "parameters": {"nset": nset, "npre": npre, "ntherm": ntherm,
                           "nmcs": nmcs, "seed": seed},
        },
        "processors": processors,
        # The pair-matrix identity part is a genuine constant of the spin
        # Hamiltonian (the Schrieffer-Wolff "c" term); the scalar onsite part is
        # the charge-energy reference that the spin model drops.
        "energy_offset_meV_per_site": pair_constant / max(operators.site_count, 1),
        "dropped_onsite_constant_meV_per_site": onsite_constant / max(operators.site_count, 1),
    }


def _fmt(value):
    """TOML number with an explicit decimal point (homogeneous float arrays)."""
    text = "%.12g" % float(value)
    if "." not in text and "e" not in text:
        text += ".0"
    return text


def _write_std_toml(path, compiled, beta, seed):
    lattice = compiled["lattice_parameter"]
    sites = compiled["positions"]
    bonds = compiled["bonds"]
    hamiltonian = compiled["hamiltonian"]
    parameters = compiled["energies"]["parameters"]
    lines = ["[parameter]", "beta = %s" % _fmt(beta),
             "nset = %d" % parameters["nset"], "npre = %d" % parameters["npre"],
             "ntherm = %d" % parameters["ntherm"], "nmcs = %d" % parameters["nmcs"],
             "seed = %d" % (seed + int(1e6 * beta)),
             'latfile = "lattice.xml"', 'algfile = "algorithm.xml"',
             'outfile = "dsqss.log"', 'sfoutfile = "sf.dat"', 'ckoutfile = "ck.dat"',
             "", "[lattice.parameter]", 'name = "%s"' % lattice["name"],
             "dim = %d" % lattice["dim"],
             "L = [%s]" % ", ".join(str(int(v)) for v in lattice["L"]),
             "bc = [%s]" % ", ".join("true" if v else "false" for v in lattice["bc"]),
             "basis = [%s]" % ", ".join(
                 "[%s]" % ", ".join(_fmt(v) for v in row) for row in lattice["basis"]),
             "", "[lattice.unitcell]"]
    for site, position in enumerate(sites):
        lines += ["[[lattice.unitcell.sites]]", "siteid = %d" % site, "type = 0",
                  "coord = [%s]" % ", ".join(_fmt(v) for v in position)]
    for index, (source, target, kind) in enumerate(bonds):
        lines += ["[[lattice.unitcell.bonds]]", "bondid = %d" % index, "type = %d" % kind,
                  "source = { siteid = %d }" % source,
                  "target = { siteid = %d, offset = [0, 0, 0] }" % target]
    lines += ["", "[hamiltonian]", 'model = "%s"' % hamiltonian["model"],
              "M = %d" % hamiltonian["M"],
              "Jz = [%s]" % ", ".join(_fmt(v) for v in hamiltonian["Jz"]),
              "Jxy = [%s]" % ", ".join(_fmt(v) for v in hamiltonian["Jxy"]),
              "h = %s" % _fmt(hamiltonian["h"])]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _run(command, cwd, timeout):
    completed = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True,
                               timeout=timeout)
    return completed


def parse_dsqss_log(path):
    """Parse the ``R name = value error`` rows of a DSQSS main log."""
    values = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "R" and parts[2] == "=":
            try:
                values[parts[1]] = (float(parts[3]), float(parts[4]))
            except ValueError:
                continue
    return values


def solve_dsqss(model, request):
    """Finite-temperature thermodynamics of the model via DSQSS/DLA."""
    root = _dsqss_root()
    if root is None:
        return {"status": "backend-not-connected", "task": "quantum_thermodynamics",
                "backend": {"name": "DSQSS", "mode": "DLA"},
                "blocker": "set SPINFORGE_DSQSS_ROOT to a built DSQSS tree "
                           "(build/src/dla/dla and build/tool/dla_pre)"}
    mpirun = _mpirun()
    if mpirun is None:
        return {"status": "backend-not-connected", "task": "quantum_thermodynamics",
                "backend": {"name": "DSQSS", "mode": "DLA"},
                "blocker": "no MPI launcher found (set SPINFORGE_MPIRUN)"}
    try:
        compiled = compile_dsqss_inputs(model, request)
    except ValueError as exc:
        return {"status": "invalid_request", "task": "quantum_thermodynamics",
                "backend": {"name": "DSQSS", "mode": "DLA"}, "blocker": str(exc)}

    python = os.environ.get("SPINFORGE_PYTHON") or sys.executable
    timeout = float(request.get("timeout_seconds", 3600))
    workdir = Path(request.get("workdir") or tempfile.mkdtemp(prefix="dsqss-"))
    temperatures = compiled["energies"]["temperatures"]
    seed = int(compiled["energies"]["parameters"]["seed"])
    rows = []
    for temperature in temperatures:
        beta = 1.0 / temperature
        run_dir = workdir / ("T%.6g" % temperature)
        run_dir.mkdir(parents=True, exist_ok=True)
        _write_std_toml(run_dir / "std.toml", compiled, beta, seed)
        prepared = _run([python, str(root / "build" / "tool" / "dla_pre"), "std.toml"],
                        run_dir, timeout)
        if prepared.returncode != 0:
            return {"status": "error", "task": "quantum_thermodynamics",
                    "error": {"code": "dsqss-preprocess-failed",
                              "message": prepared.stderr.strip()[-2000:]}}
        launched = _run([mpirun, "--oversubscribe", "-n", str(compiled["processors"]),
                         str(root / "build" / "src" / "dla" / "dla"), "param.in"],
                        run_dir, timeout)
        if launched.returncode != 0:
            return {"status": "error", "task": "quantum_thermodynamics",
                    "error": {"code": "dsqss-run-failed",
                              "message": (launched.stderr or launched.stdout).strip()[-2000:]}}
        values = parse_dsqss_log(run_dir / "dsqss.log")
        if "ene" not in values:
            return {"status": "error", "task": "quantum_thermodynamics",
                    "error": {"code": "dsqss-output-unparsed",
                              "message": "no R ene row in dsqss.log"}}
        energy, energy_error = values["ene"]
        rows.append({
            "temperature": temperature, "beta": beta,
            "energy_per_site": energy + compiled["energy_offset_meV_per_site"],
            "energy_stderr": energy_error,
            "specific_heat_per_site": values.get("spe", (None, None))[0],
            "susceptibility_uniform": values.get("xmzu", (None, None))[0],
            "susceptibility_stderr": values.get("xmzu", (None, None))[1],
            "magnetization": values.get("amzu", (None, None))[0],
            "structure_factor_uniform": values.get("smzu", (None, None))[0],
        })
    return {
        "status": "ok", "task": "quantum_thermodynamics",
        "method": "dsqss-dla",
        "backend": {"name": "DSQSS", "mode": "DLA",
                    "root": str(root), "mpirun": mpirun,
                    "processes": compiled["processors"]},
        "site_count": compiled["site_count"],
        "local_dimension": compiled["local_dimension"],
        "spin": compiled["spin"],
        "supercell_shape": list(request["supercell_shape"]),
        "boundary": compiled["boundary"],
        "energy_offset_meV_per_site": compiled["energy_offset_meV_per_site"],
        "dropped_onsite_constant_meV_per_site": compiled["dropped_onsite_constant_meV_per_site"],
        "bond_types": [{"Jz": jz, "Jxy": jxy} for jz, jxy in compiled["bond_keys"]],
        "rows": rows,
        "workdir": str(workdir),
    }
