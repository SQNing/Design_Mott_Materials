"""DSQSS (Discrete Space Quantum Systems Solver) backend for spin models.

DSQSS is a C++/MPI directed-loop SSE engine.  This module compiles a
``canonical-hamiltonian/v1`` model into DSQSS/DLA input and runs it, so that
large 2D/3D spin models can be simulated far beyond the reach of the pure-Python
SSE.  The supported model class is intentionally narrow and checked up front:

* one common local dimension ``d`` per site, i.e. a spin ``S = (d-1)/2``;
* onsite terms of the form ``C + D (S^z)^2 + h S^z``: the single-ion
  anisotropy ``D`` and the longitudinal field ``h`` are passed to the DSQSS
  directed-loop model (site parameters ``D``/``h``), the scalar ``C`` is
  reported as an energy offset (a pure scalar is treated as the charge-energy
  reference and dropped, matching the canonical lowering);
* transverse onsite anisotropy (e.g. ``S^x S^y``-like terms) is rejected;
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


def available():
    """True when a built DSQSS tree and an MPI launcher are both present."""
    return _dsqss_root() is not None and _mpirun() is not None


def backend_info():
    root, mpirun = _dsqss_root(), _mpirun()
    return {"name": "DSQSS", "mode": "DLA",
            "root": str(root) if root is not None else None,
            "mpirun": mpirun, "available": root is not None and mpirun is not None}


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


def _model_dimension(model):
    spaces = (model.get("local_hilbert") or {}).get("classical_spaces") or {}
    dimensions = {int(s.get("dimension")) for s in spaces.values() if s.get("kind")}
    if len(dimensions) != 1:
        raise ValueError("DSQSS backend requires one common local dimension")
    return dimensions.pop()


def _member(cluster):
    site = int(cluster.get("site"))
    translation = cluster.get("translation") or [0, 0, 0]
    if not isinstance(translation, (list, tuple)) or len(translation) != 3:
        raise ValueError("operator translation must be a three-vector")
    return site, [int(x) for x in translation]


def _onsite_parameters(matrix, moment_z, g_factor, dimension, cutoff=1e-6):
    """Decompose an onsite matrix into constant + D (Sz)^2 + h Sz.

    Returns ``{"constant", "D", "h", "anisotropic"}`` in DSQSS units: ``D`` and
    ``h`` multiply the dimensionless spin ``Sz`` (DSQSS site energy is
    ``-h * m + D * m^2`` with ``m = -S..S``), while ``constant`` is a spin-
    independent shift that DSQSS does not include.
    """
    matrix = np.asarray(matrix, dtype=complex)
    identity = np.eye(dimension, dtype=complex)
    moment = np.asarray(moment_z, dtype=complex)
    basis = [identity, moment, moment @ moment]
    flat = np.asarray(matrix, dtype=complex).ravel()
    design = np.stack([np.asarray(item, dtype=complex).ravel() for item in basis], axis=1)
    coefficients, *_ = np.linalg.lstsq(design, flat, rcond=None)
    residual = flat - design @ coefficients
    scale = max(float(np.linalg.norm(flat)), 1e-30)
    relative = float(np.linalg.norm(residual)) / scale
    if relative > cutoff:
        raise ValueError(
            "DSQSS backend supports onsite terms of the form C + D (Sz)^2 + h Sz "
            "(single-ion anisotropy and a field along z); relative residual %.2e"
            % relative)
    constant, linear, quadratic = (float(np.real(value)) for value in coefficients)
    D = quadratic * g_factor * g_factor
    h = -linear * g_factor
    anisotropic = bool(abs(D) > 1e-9 or abs(h) > 1e-9)
    return {"constant": constant, "D": D, "h": h, "anisotropic": anisotropic}


def compile_dsqss_inputs(model, request):
    """Build the DSQSS std.toml dictionary for every temperature.

    The model is encoded as a real lattice: the unitcell holds the model's
    basis sites and one bond per representative term (with the target cell
    offset), and DSQSS expands it with ``L = supercell_shape`` and periodic
    boundaries.  Unlike the earlier flattened encoding this keeps the winding
    number meaningful (spin stiffness ``rhos``) and allows momentum-resolved
    structure factors ``S(k, tau)``.
    """
    if model.get("schema_version") != _SCHEMA:
        raise ValueError("DSQSS backend requires a validated canonical Hamiltonian")
    shape = [int(x) for x in request["supercell_shape"]]
    if len(shape) != 3 or any(n < 1 for n in shape):
        raise ValueError("supercell_shape must be three positive integers")
    temperatures = [float(t) for t in request["temperatures"]]
    boundary = str(request.get("boundary", "periodic"))
    processors = int(request.get("processes", 4))
    parameters = request.get("dsqss") or {}
    seed = int(parameters.get("seed", 31415))
    dimension = _model_dimension(model)
    spin = 0.5 * (dimension - 1)

    structure = model.get("lattice_structure") or {}
    basis_sites = structure.get("basis_sites") or []
    if not basis_sites:
        raise ValueError("DSQSS backend requires explicit lattice basis sites")
    positions = []
    for entry in basis_sites:
        position = entry.get("position") or [0.0, 0.0, 0.0]
        positions.append([float(x) for x in position])
    lattice_vectors = structure.get("lattice_vectors") or [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]

    spin_operators_model, _g, source = model_spin_operators(model, dimension)
    if source == "observable":
        moment_z = spin_operators_model["z"]
        g_factor = float(np.max(np.abs(np.linalg.eigvals(moment_z)))) / spin
    else:
        g_factor = 1.0

    onsite_by_site = {index: {"constant": 0.0, "D": 0.0, "h": 0.0, "anisotropic": False}
                      for index in range(len(positions))}
    pair_constant = 0.0
    bond_types = {}
    bonds = []
    for term in model.get("terms", []):
        family = term.get("operator_family")
        cluster = term.get("cluster") or []
        matrix = np.asarray(term.get("coefficient"), dtype=complex)
        if family == "local_operator_matrix":
            if len(cluster) != 1:
                raise ValueError("local operator term must reference one site")
            site, _shift = _member(cluster[0])
            if site >= len(positions):
                raise ValueError("onsite term references a site outside the unitcell")
            parameters = _onsite_parameters(matrix, spin_operators_model["z"], g_factor, dimension)
            record = onsite_by_site[site]
            record["constant"] += parameters["constant"]
            record["D"] += parameters["D"]
            record["h"] += parameters["h"]
            record["anisotropic"] = record["anisotropic"] or parameters["anisotropic"]
            continue
        if family != "pair_matrix" or len(cluster) != 2:
            raise ValueError("DSQSS backend supports one- and two-body terms only")
        site_a, shift_a = _member(cluster[0])
        site_b, shift_b = _member(cluster[1])
        offset = [int(y) - int(x) for x, y in zip(shift_a, shift_b)]
        if boundary == "periodic":
            for delta, length in zip(offset, shape):
                if delta != 0 and length == 1:
                    raise ValueError("supercell collapses a periodic bond; enlarge the supercell")
        if source == "observable":
            coefficient, residual, pair_offset = isotropic_decomposition(matrix, spin_operators_model)
            if residual > 1e-6:
                raise ValueError("DSQSS backend supports isotropic Heisenberg pair terms only "
                                 "(relative residual %.2e in the moment basis)" % residual)
            J = coefficient * g_factor * g_factor
            key = (round(-J, 10), round(-J, 10))
        else:
            jz, jxy, residual, pair_offset = xxz_decomposition(matrix, dimension)
            if residual > _MAX_RESIDUAL:
                raise ValueError("DSQSS backend supports XXZ pair terms only "
                                 "(relative residual %.2e)" % residual)
            key = (round(-jz, 10), round(-jxy, 10))
        pair_constant += pair_offset
        if key not in bond_types:
            bond_types[key] = len(bond_types)
        bonds.append({"source": site_a, "target": site_b,
                      "offset": offset, "type": bond_types[key]})
    if not bonds:
        raise ValueError("DSQSS backend requires at least one two-body term")

    spin_constant = 0.0
    charge_constant = 0.0
    site_types = []
    type_index = {}
    for index, position in enumerate(positions):
        record = onsite_by_site[index]
        if abs(record["D"]) < 1e-10:
            record["D"] = 0.0
        if abs(record["h"]) < 1e-10:
            record["h"] = 0.0
        key = (round(record["D"], 10), round(record["h"], 10))
        if key not in type_index:
            type_index[key] = len(site_types)
            site_types.append({"D": record["D"], "h": record["h"]})
        if record["anisotropic"]:
            # D (Sz)^2 / h Sz are part of the spin Hamiltonian (DSQSS includes
            # their m-dependent part); the state-independent trace is reported
            # as an energy offset.
            spin_constant += record["constant"]
        else:
            # Pure scalar onsite shift is the charge-energy reference that the
            # spin model drops, exactly as in the canonical lowering.
            charge_constant += record["constant"]
    unitcell = {
        "sites": [{"siteid": index, "type": type_index[(round(record["D"], 10),
                                                         round(record["h"], 10))],
                   "coord": position}
                  for index, (position, record) in enumerate(zip(positions, [onsite_by_site[i]
                                                                            for i in range(len(positions))]))],
        "bonds": [dict(bond, bondid=index) for index, bond in enumerate(bonds)],
    }
    repeated = [True, True, True] if boundary == "periodic" else [False, False, False]
    kpoints = request.get("kpoints")
    if kpoints is not None:
        steps = [int(x) for x in (kpoints.get("ksteps") or [])]
        if len(steps) != 3:
            raise ValueError("kpoints.ksteps must contain three integers")
        kpoints = {"ksteps": steps}
    return {
        "site_count": int(np.prod(shape)) * len(positions),
        "local_dimension": dimension,
        "spin": spin,
        "unitcell": unitcell,
        "basis_count": len(positions),
        "lattice_parameter": {
            "name": "spinforge-lattice", "dim": 3,
            "L": [int(n) for n in shape], "bc": repeated,
            "basis": [[float(v) for v in row] for row in lattice_vectors],
        },
        "hamiltonian": {"model": "spin", "M": int(2 * spin),
                        "Jz": [jz for jz, _ in bond_types],
                        "Jxy": [jxy for _, jxy in bond_types],
                        "D": [site["D"] for site in site_types],
                        "h": [site["h"] for site in site_types],
                        "site_types": site_types},
        "energies": {
            "beta": [1.0 / temperature for temperature in temperatures],
            "temperatures": temperatures,
            "ntau": int(parameters.get("ntau", 10)),
            "parameters": {"nset": int(parameters.get("nset", 5)),
                           "npre": int(parameters.get("npre", 100)),
                           "ntherm": int(parameters.get("ntherm", 100)),
                           "nmcs": int(parameters.get("nmcs", 100)),
                           "seed": seed},
        },
        "kpoints": kpoints,
        "processors": processors,
        # The pair-matrix identity part is a genuine constant of the spin
        # Hamiltonian (the Schrieffer-Wolff "c" term); the scalar onsite part is
        # the charge-energy reference that the spin model drops.
        "energy_offset_meV_per_site": (pair_constant + spin_constant)
                                      / max(len(positions), 1),
        "dropped_onsite_constant_meV_per_site": charge_constant
                                                / max(len(positions), 1),
    }


def kpoint_grid(shape, ksteps):
    """Reciprocal-lattice k points generated by DSQSS for the given steps."""
    steps = [max(1, int(step)) for step in (ksteps or [0, 0, 0])]
    ranges = []
    for length, step in zip(shape, steps):
        actual = step if step > 0 else max(1, length // 2)
        ranges.append(list(range(0, length // 2 + 1, actual)))
    return [[ranges[axis][index[axis]] / float(shape[axis]) for axis in range(3)]
            for index in np.ndindex(*(len(r) for r in ranges))]


def _fmt(value):
    """TOML number with an explicit decimal point (homogeneous float arrays)."""
    text = "%.12g" % float(value)
    if "." not in text and "e" not in text:
        text += ".0"
    return text


def _write_std_toml(path, compiled, beta, seed):
    lattice = compiled["lattice_parameter"]
    unitcell = compiled["unitcell"]
    hamiltonian = compiled["hamiltonian"]
    parameters = compiled["energies"]["parameters"]
    lines = ["[parameter]", "beta = %s" % _fmt(beta),
             "nset = %d" % parameters["nset"], "npre = %d" % parameters["npre"],
             "ntherm = %d" % parameters["ntherm"], "nmcs = %d" % parameters["nmcs"],
             "ntau = %d" % compiled["energies"]["ntau"],
             "seed = %d" % (seed + int(1e6 * beta)),
             'latfile = "lattice.xml"', 'algfile = "algorithm.xml"',
             'outfile = "dsqss.log"', 'sfoutfile = "sf.dat"', 'ckoutfile = "ck.dat"']
    if compiled.get("kpoints") is not None:
        lines.append('wvfile = "wv.xml"')
    lines += ["", "[lattice.parameter]", 'name = "%s"' % lattice["name"],
              "dim = %d" % lattice["dim"],
              "L = [%s]" % ", ".join(str(int(v)) for v in lattice["L"]),
              "bc = [%s]" % ", ".join("true" if v else "false" for v in lattice["bc"]),
              "basis = [%s]" % ", ".join(
                  "[%s]" % ", ".join(_fmt(v) for v in row) for row in lattice["basis"]),
              "", "[lattice.unitcell]"]
    for site in unitcell["sites"]:
        lines += ["[[lattice.unitcell.sites]]", "siteid = %d" % site["siteid"],
                  "type = %d" % site["type"],
                  "coord = [%s]" % ", ".join(_fmt(v) for v in site["coord"])]
    for bond in unitcell["bonds"]:
        lines += ["[[lattice.unitcell.bonds]]", "bondid = %d" % bond["bondid"],
                  "type = %d" % bond["type"],
                  "source = { siteid = %d }" % bond["source"],
                  "target = { siteid = %d, offset = [%s] }"
                  % (bond["target"], ", ".join(str(int(v)) for v in bond["offset"]))]
    lines += ["", "[hamiltonian]", 'model = "%s"' % hamiltonian["model"],
              "M = %d" % hamiltonian["M"],
              "Jz = [%s]" % ", ".join(_fmt(v) for v in hamiltonian["Jz"]),
              "Jxy = [%s]" % ", ".join(_fmt(v) for v in hamiltonian["Jxy"]),
              "D = [%s]" % ", ".join(_fmt(v) for v in hamiltonian.get("D", [0.0])),
              "h = [%s]" % ", ".join(_fmt(v) for v in hamiltonian.get("h", [0.0]))]
    if compiled.get("kpoints") is not None:
        steps = compiled["kpoints"]["ksteps"]
        lines += ["", "[kpoints]", "ksteps = [%s]" % ", ".join(str(int(v)) for v in steps)]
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


def parse_structure_factor(path):
    """Parse the ``C<k>t<t> = value error`` rows of a DSQSS sf.dat file."""
    entries = {}
    file_path = Path(path)
    if not file_path.is_file():
        return entries
    for line in file_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.replace("=", " = ").split()
        if len(parts) >= 4 and parts[0] == "R":
            parts = parts[1:]
        if len(parts) >= 4 and parts[0].startswith("C") and parts[1] == "=":
            name = parts[0]
            try:
                index = name.index("t")
                kindex, tindex = int(name[1:index]), int(name[index + 1:])
                entries[(kindex, tindex)] = (float(parts[2]), float(parts[3]))
            except (ValueError, IndexError):
                continue
    return entries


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
            "spin_stiffness": values.get("rhos", (None, None))[0],
            "spin_stiffness_stderr": values.get("rhos", (None, None))[1],
        })
        if compiled.get("kpoints") is not None:
            entries = parse_structure_factor(run_dir / "sf.dat")
            if entries:
                rows[-1]["structure_factor"] = {
                    "%d,%d" % key: {"value": value, "stderr": error}
                    for key, (value, error) in sorted(entries.items())}
    # A thermodynamics/v1-style view of the same rows, so that the research
    # layer can consume the result like the other thermal backends.
    grid = []
    for row in rows:
        grid.append({
            "temperature": row["temperature"], "beta": row["beta"],
            "energy_per_site": {"value": row["energy_per_site"],
                                "stderr": row["energy_stderr"]},
            "energy": {"value": row["energy_per_site"] * compiled["site_count"],
                       "stderr": row["energy_stderr"] * compiled["site_count"]},
            "heat_capacity_per_site": {"value": row["specific_heat_per_site"],
                                       "stderr": None},
            "heat_capacity": {"value": (None if row["specific_heat_per_site"] is None
                                        else row["specific_heat_per_site"] * compiled["site_count"]),
                              "stderr": None},
            "magnetization": {"value": row["magnetization"], "stderr": None},
            "uniform_susceptibility_per_site": {
                "value": row["susceptibility_uniform"],
                "stderr": row["susceptibility_stderr"]},
            "uniform_susceptibility": {
                "value": (None if row["susceptibility_uniform"] is None
                          else row["susceptibility_uniform"] * compiled["site_count"]),
                "stderr": (None if row["susceptibility_stderr"] is None
                           else row["susceptibility_stderr"] * compiled["site_count"])},
            "spin_stiffness": {"value": row.get("spin_stiffness"),
                               "stderr": row.get("spin_stiffness_stderr")},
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
        "boundary": "periodic" if compiled["lattice_parameter"]["bc"][0] else "open",
        "kpoints": ([{"k": list(k)} for k in kpoint_grid(
            compiled["lattice_parameter"]["L"], (compiled.get("kpoints") or {}).get("ksteps"))]
            if compiled.get("kpoints") is not None else None),
        "energy_offset_meV_per_site": compiled["energy_offset_meV_per_site"],
        "dropped_onsite_constant_meV_per_site": compiled["dropped_onsite_constant_meV_per_site"],
        "site_types": compiled["hamiltonian"]["site_types"],
        "bond_types": [{"Jz": jz, "Jxy": jxy}
                       for jz, jxy in zip(compiled["hamiltonian"]["Jz"],
                                          compiled["hamiltonian"]["Jxy"])],
        "rows": rows,
        "grid": grid,
        "workdir": str(workdir),
        "limitations": [
            "Directed-loop SSE on one finite periodic cluster; no thermodynamic-limit claim.",
            "Energy includes the pair-matrix Schrieffer-Wolff constant, not the dropped onsite charge-energy reference.",
        ],
    }
