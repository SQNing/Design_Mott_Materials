"""MPO compiler: canonical periodic spin model -> ITensor OpSum JSON spec.

Shared stage D/E asset. Input is the same ``PeriodicSpinSystem`` the ED
backend consumes (bilinear 3x3 exchange bonds on a periodic supercell), so
every backend sees an identical Hamiltonian. Output is a versioned JSON
document (``spinforge-opsum/v1``) consumed by the Julia DMRG driver; the
spec carries an explicit 1D MPS site ordering so 2D strip geometries get a
deterministic snake path.

The spin route keeps its existing OpSum contract. The retained-local route
uses spinforge-local-operators/v1 with complete local matrices and explicit
tensor-factor/site ordering; it never assigns a spin to retained levels.
"""

import math
import itertools
from types import SimpleNamespace

import numpy as np

from quantum.ed_solver import _check_u1_conservation, _grouped_bonds
from quantum.retained_operators import compile_retained_operators, integer, positive, pack_matrix
from common.physical_observables import PHYSICAL_NAMES, prepare_physical_measurement

_OPSUM_FORMAT = "spinforge-opsum/v1"
_SPINS = ("Sx", "Sy", "Sz")


def mps_site_order(system):
    """Deterministic 1D MPS ordering of the periodic supercell.

    1D shapes use the natural cell order. 2D strips (shape[2] == 1) use a
    snake path along the shorter in-plane direction: bonds stay as short as
    possible in MPS distance, which is what DMRG needs for 2D. 3D shapes are
    rejected (stage D promises chains and strips only).

    Returns (order, geometry) where order[mps_index] = system site index.
    """
    lx, ly, lz = (int(v) for v in system.shape)
    basis = system.basis_count
    cells = np.asarray(system.cells)
    if lz != 1:
        raise ValueError(
            "DMRG backend supports 1D chains and 2D strips (shape[2] == 1); "
            "shape %s is out of scope" % (list(system.shape),))
    if system.site_count < 2:
        raise ValueError("supercell shape %s has one site; DMRG is pointless"
                         % (list(system.shape),))
    if ly == 1:
        order = np.arange(system.site_count, dtype=int)
        return order, "chain"
    # Snake: walk x columns; within a column walk y back and forth.
    order = []
    cell_of = {tuple(int(v) for v in cell): idx for idx, cell in enumerate(cells)}
    for x in range(lx):
        ys = range(ly) if x % 2 == 0 else range(ly - 1, -1, -1)
        for y in ys:
            cell = cell_of[(x, y, 0)]
            order.extend(range(cell * basis, (cell + 1) * basis))
    return np.asarray(order, dtype=int), "strip"


def compile_opsum(system, spin, request=None):
    """Compile to the spinforge-opsum/v1 JSON document.

    ``request`` keys: none required; reserved for future onsite fields.
    Raises ValueError on out-of-scope input (fail-closed, caller maps to
    invalid_request).
    """
    d = int(round(2 * float(spin) + 1))
    if d < 2 or abs(d - (2 * float(spin) + 1)) > 1e-12:
        raise ValueError("spin must be a positive integer or half-integer")
    grouped = _grouped_bonds(system)
    try:
        _check_u1_conservation(grouped)
        conserve_sz = True
    except ValueError:
        conserve_sz = False

    order, geometry = mps_site_order(system)
    mps_of = np.empty(system.site_count, dtype=int)
    mps_of[order] = np.arange(system.site_count)

    bonds = []
    for (i, j), matrix in sorted(grouped.items(), key=lambda kv: kv[0]):
        matrix = np.asarray(matrix, dtype=float)
        terms = []
        for a in range(3):
            for b in range(3):
                coefficient = float(matrix[a, b])
                if abs(coefficient) > 1e-14:
                    terms.append([_SPINS[a], _SPINS[b], coefficient])
        if terms:
            bonds.append({"source": int(mps_of[i]), "target": int(mps_of[j]),
                          "terms": terms})
    bonds.sort(key=lambda bond: (min(bond["source"], bond["target"]),
                                 max(bond["source"], bond["target"])))
    max_range = max((abs(b["target"] - b["source"]) for b in bonds), default=0)
    return {
        "format": _OPSUM_FORMAT,
        "site_count": system.site_count,
        "spin": float(spin),
        "local_dim": d,
        "geometry": geometry,
        "supercell_shape": [int(v) for v in system.shape],
        "conserve_sz": conserve_sz,
        "mps_order": [int(v) for v in order],
        "max_bond_range": max_range,
        "bonds": bonds,
    }


_RETAINED_DMRG_SETTINGS = {
    "supercell_shape", "boundary", "backend", "seed", "max_memory_mb", "observables",
    "dmrg_sweeps", "dmrg_maxdim", "dmrg_cutoff", "dmrg_noise", "dmrg_energy_tol",
    "dmrg_variance_tol", "dmrg_truncation_tol", "dmrg_timeout_seconds",
    "spin", "spin_length", "sz_total", "momentum", "compare_sectors",
    "observable_momenta",
    "dynamics",
}


def retained_operator_spec(operators, order, geometry):
    """Serialize shared operator matrices once and map every finite instance."""
    order = np.asarray(order, dtype=int)
    mps_of = np.empty(operators.site_count, dtype=int)
    mps_of[order] = np.arange(operators.site_count)
    names, matrices, terms = {}, {}, []
    for sites, matrix in operators.terms:
        key = id(matrix)
        if key not in names:
            name = "local:%d" % len(matrices)
            names[key] = name
            matrices[name] = pack_matrix(matrix)
        terms.append({"sites": [int(mps_of[i]) for i in sites], "operator_ref": names[key]})
    return {"format": "spinforge-local-operators/v1", "site_count": operators.site_count,
            "local_dim": operators.local_dimension, "supercell_shape": list(operators.shape),
            "geometry": geometry, "conserve_sz": False, "boundary": "periodic",
            "mps_order": order.tolist(), "operator_matrices": matrices, "terms": terms,
            "term_mapping": operators.term_mapping, "onsite_term_count": operators.onsite_term_count,
            "pair_term_count": operators.pair_term_count,
            "basis_convention": "input retained basis; first tensor factor is the first listed site"}


def compile_retained_opsum(model, request):
    """Validate and compile complete retained operators for an MPS solver."""
    unknown = set(request) - _RETAINED_DMRG_SETTINGS
    if unknown:
        raise ValueError("unsupported retained-local DMRG settings: " + ",".join(sorted(unknown)))
    if any(request.get(k) is not None for k in ("spin", "spin_length", "sz_total", "momentum")) or request.get("compare_sectors"):
        raise ValueError("retained-local DMRG needs an explicit charge/spin representation; none is inferred")
    requested = request.get("observables", True)
    if not isinstance(requested, bool) and (not isinstance(requested, (list, tuple)) or
            any(k not in {"entanglement", "local_density_matrices"} | PHYSICAL_NAMES for k in requested)):
        raise ValueError("retained-local observable operator required or unsupported")
    for key, default in (("dmrg_sweeps", 12), ("dmrg_maxdim", 200)):
        integer(request.get(key, default), key, 1)
    integer(request.get("seed", 0), "seed")
    for key, default in (("dmrg_energy_tol", 1e-10), ("dmrg_variance_tol", 1e-6),
                         ("dmrg_truncation_tol", 1e-10), ("dmrg_timeout_seconds", 3600)):
        positive(request.get(key, default), key)
    for key, default in (("dmrg_cutoff", 1e-12), ("dmrg_noise", 0.)):
        value = request.get(key, default)
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) < 0:
            raise ValueError(key + " must be finite and nonnegative")
    memory = positive(request.get("max_memory_mb", 512), "max_memory_mb") * 1024 ** 2
    operators = compile_retained_operators(model, request.get("supercell_shape"),
        boundary=request.get("boundary", "periodic"), max_memory_mb=memory / 1024 ** 2)
    system = SimpleNamespace(shape=operators.shape, basis_count=operators.basis_count,
        site_count=operators.site_count, cells=list(itertools.product(*(range(n) for n in operators.shape))))
    order, geometry = mps_site_order(system)
    spec = retained_operator_spec(operators, order, geometry)
    # An exact block decomposition uses at most d^2 product strings per pair.
    # Bound MPO channels by the number crossing each MPS cut, before constructing
    # either the MPO or the MPS. Actual SVD-compressed MPOs can be smaller.
    n, d = operators.site_count, operators.local_dimension
    crossing = np.zeros(n + 1, dtype=int)
    for term in spec["terms"]:
        if len(term["sites"]) == 2:
            lo, hi = sorted(term["sites"])
            crossing[lo] += d * d
            crossing[hi] -= d * d
    width = int(np.cumsum(crossing).max()) + 2
    maxdim = int(request.get("dmrg_maxdim", 200))
    if n // 2 <= maxdim.bit_length():
        maxdim = min(maxdim, d ** (n // 2))
    estimated = (operators.estimated_operator_bytes +
                 64 * n * (d * d * width * width + d * maxdim * maxdim) +
                 64 * maxdim * maxdim * d * d * width)
    if estimated > memory:
        raise ValueError("retained-local DMRG workspace exceeds max_memory_mb before allocation")
    physical = prepare_physical_measurement(model, {**request, "max_memory_mb": (memory - estimated) / 1024 ** 2})
    if physical:
        estimated += physical["estimated_workspace_bytes"]
        measurement_width = d * d + 2 if any(len(q["sites"]) == 2 for q in physical["queries"]) else 2
        estimated += (64 * n * d * d * measurement_width ** 2 +
                      64 * maxdim * maxdim * d * d * measurement_width)
        if estimated > memory:
            raise ValueError("retained-local DMRG physical measurement workspace exceeds max_memory_mb")
        mps_of = np.argsort(order)
        for query in physical["queries"]:
            query["sites"] = [int(mps_of[i]) for i in query["sites"]]
    spec["physical_measurement"] = physical
    from quantum.dynamical_response import prepare_dynamics
    dynamics = prepare_dynamics(model, request, backend="mps", remaining_memory_mb=(memory-estimated)/1024**2)
    if dynamics:
        chi = max(maxdim, dynamics["parameters"]["maxdim"])
        if n//2 <= chi.bit_length():
            chi = min(chi, d**(n//2))
        # Keep initial and evolving response MPSs, exact local-sum application
        # (up to 3*chi before compression), and local-gate application workspaces.
        estimated += dynamics["estimated_workspace_bytes"] + 512*n*d*(3*chi)**2
        estimated += 256*chi**2*d**2*width + 256*n*d*d*4
        estimated += 64*len(spec["terms"])*d**4
        if estimated > memory:
            raise ValueError("MPS dynamics workspace exceeds max_memory_mb")
        mps_of = np.argsort(order)
        for local in dynamics["local_operators"]:
            local["site"] = int(mps_of[local["site"]])
    spec["dynamics"] = dynamics
    spec["estimated_workspace_bytes"] = estimated
    spec["units"] = model.get("units", {})
    return spec
