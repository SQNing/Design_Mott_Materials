"""Routing-time Hilbert-space estimates and quantum-method selection gates.

The gates here decide, before any worker launches, whether a quantum task can
run on a connected backend. They never guess: an oversized exact-
diagonalization request stops with an explicit blocker naming the viable
alternatives, and declared-but-not-connected backends (DMRG, VMC) fail closed
with ``backend-not-connected``.
"""

from __future__ import annotations

from collections.abc import Mapping
import math

# Compatibility names: dimensions are resource estimates, not fixed code caps.
DEFAULT_ED_MAX_DIMENSION = None
HARD_ED_MAX_DIMENSION = None

METHOD_ALIASES = {
    "ed": "ed",
    "exact_diagonalization": "ed",
    "lanczos": "ed",
    "arnoldi": "ed",
    "dmrg": "dmrg",
    "itensor": "dmrg",
    "mps": "dmrg",
    "vmc": "vmc",
    "netket": "vmc",
    "qvmc": "vmc",
}

NOT_CONNECTED_BACKENDS = {
    "dmrg": "quantum-dmrg-itensor",
    "vmc": "quantum-vmc-netket",
}


def _spin_local_dimension(model, settings=None):
    candidates = []
    quantum = model.get("quantum", {}) if isinstance(model, Mapping) else {}
    candidates.append(quantum.get("spin"))
    if isinstance(model, Mapping):
        candidates.append(model.get("spin"))
    if isinstance(settings, Mapping):
        candidates.append(settings.get("spin"))
        candidates.append(settings.get("spin_length"))
    for spin in candidates:
        if spin is None:
            continue
        try:
            dimension = int(round(2 * float(spin) + 1))
        except (TypeError, ValueError):
            continue
        if dimension >= 2:
            return dimension
    return None


def local_quantum_dimension(model, settings=None):
    """Uniform local Hilbert dimension, or None when it cannot be inferred.

    The classical-space ``dimension`` of a unit-vector sphere is a manifold
    dimension, not a quantum local dimension; spin routes must supply ``spin``
    (or ``spin_length``) through the model, quantum block, or settings.
    """
    explicit = model.get("local_dim") if isinstance(model, Mapping) else None
    if explicit is not None:
        try:
            dimension = int(explicit)
        except (TypeError, ValueError):
            return None
        return dimension if dimension >= 2 else None
    spaces = (model.get("local_hilbert", {}) or {}).get("classical_spaces", {})
    kinds = {str(record.get("kind")) for record in spaces.values()
             if isinstance(record, Mapping)}
    if kinds and kinds.issubset({"complex_projective_space"}):
        dimensions = set()
        for record in spaces.values():
            if isinstance(record, Mapping) and record.get("dimension") is not None:
                try:
                    dimensions.add(int(record["dimension"]))
                except (TypeError, ValueError):
                    return None
        if len(dimensions) == 1:
            dimension = dimensions.pop()
            return dimension if dimension >= 2 else None
        return None
    return _spin_local_dimension(model, settings)


def cluster_site_count(model, supercell_shape=None):
    """Total finite-cluster sites: basis sites times the supercell product."""
    shape = supercell_shape
    if shape is None and isinstance(model, Mapping) and isinstance(model.get("cluster_size"), int):
        # Legacy payloads: cluster_size already counts total sites.
        return int(model["cluster_size"])
    if shape is None:
        shape = (model.get("supercell", {}) or {}).get("shape")
    if isinstance(shape, int):
        cells = shape
    elif isinstance(shape, (list, tuple)) and shape:
        cells = 1
        for entry in shape:
            cells *= int(entry)
    else:
        return None
    basis = len((model.get("lattice_structure", {}) or {}).get("basis_sites", []))
    return cells * max(basis, 1)


def estimate_hilbert_dimension(model, supercell_shape=None, settings=None):
    local = local_quantum_dimension(model, settings)
    sites = cluster_site_count(model, supercell_shape)
    if local is None or sites is None or sites <= 0:
        return None
    memory_mb = float((settings or {}).get("max_memory_mb",512))
    if sites > memory_mb*1024**2*8/math.log2(local):
        raise ValueError("integer Hilbert-dimension representation exceeds max_memory_mb; use base/exponent")
    return int(local) ** sites


def quantum_method_stage_decision(model, settings=None, method=None,
                                  ed_max_dimension=DEFAULT_ED_MAX_DIMENSION):
    """Decide the quantum solver route for a complete model.

    Returns one of:
    - {"status": "ok", "method": "ed", "hilbert_dimension": int, ...}
    - {"status": "needs_input", "question": {...}} when the method or the
      cluster definition is missing and no default applies;
    - {"status": "unsupported", "blocker": "backend-not-connected: ..."} for
      declared backends and oversized ED requests.
    """
    settings = settings if isinstance(settings, Mapping) else {}
    requested = method or settings.get("quantum_method") or settings.get("method") or "ed"
    canonical = METHOD_ALIASES.get(str(requested).strip().lower())
    if canonical is None:
        return {"status": "needs_input",
                "question": {"id": "quantum_method",
                             "prompt": ("Unknown quantum method %r. Choose one of "
                                        "ed (connected), dmrg or vmc (declared, not connected)."
                                        % requested)},
                "recommended": "ed", "options": ["ed", "dmrg", "vmc"]}
    if canonical in NOT_CONNECTED_BACKENDS:
        return {"status": "unsupported",
                "blocker": "backend-not-connected: " + NOT_CONNECTED_BACKENDS[canonical],
                "declared_backend": NOT_CONNECTED_BACKENDS[canonical],
                "alternatives": ["ed with a smaller cluster", "classical/LSWT routes already connected"]}
    shape = settings.get("supercell_shape")
    sites = cluster_site_count(model,shape)
    local = local_quantum_dimension(model,settings)
    if sites is None or local is None or sites <= 0:
        return {"status": "needs_input",
                "question": {"id": "quantum_cluster",
                             "prompt": ("Cannot infer the finite cluster (supercell shape and basis) or the "
                                        "uniform local Hilbert dimension. Supply supercell_shape and spin/local_dim.")}}
    limit = settings.get("max_dimension", ed_max_dimension)
    if limit is not None:
        if isinstance(limit,bool) or int(limit) != limit or limit < 1:
            raise ValueError("max_dimension must be a positive integer or None")
        limit = int(limit)
    from quantum.ed_sectors import basis_workspace_bytes
    memory_mb = float(settings.get("max_memory_mb",512))
    if not math.isfinite(memory_mb) or memory_mb <= 0:
        raise ValueError("max_memory_mb must be positive and finite")
    try:
        if settings.get("charge_sectors") is not None:
            from quantum.product_sectors import charge_labels,product_basis
            records=list(settings["charge_sectors"])
            if settings.get("sz_total") is not None:
                records.append({"name":"two_total_sz","local_values":[2*i-(local-1) for i in range(local)],
                    "total":2*float(settings["sz_total"])})
            basis_count=len((model.get("lattice_structure",{}) or {}).get("basis_sites",[])) or 1
            charges,totals=charge_labels(records,sites,local,basis_count)
            selected_basis,basis_bytes=product_basis(sites,local,charges,totals,memory_mb,count_only=True)
        else:
            selected_basis,basis_bytes = basis_workspace_bytes(sites,(local-1)/2,settings.get("sz_total"),
                momentum=settings.get("momentum") is not None,shape=shape,
                chunk_size=int(settings.get("assembly_chunk_size",100000)),max_memory_bytes=memory_mb*1024**2)
    except ValueError as exc:
        if "max_memory_mb" not in str(exc):
            raise
        return {"status":"unsupported","blocker":str(exc),"hilbert_dimension":None,
                "hilbert_dimension_expression":f"{local}**{sites}","ed_max_dimension":limit}
    dimension = estimate_hilbert_dimension(model,shape,settings)
    if basis_bytes > memory_mb*1024**2:
        return {"status":"unsupported","blocker":"ED selected-sector basis workspace exceeds max_memory_mb before enumeration",
                "hilbert_dimension":dimension,"basis_dimension":selected_basis,
                "estimated_basis_workspace_bytes":basis_bytes,"ed_max_dimension":limit,
                "alternatives":["select a conserved charge sector","raise max_memory_mb","use DMRG or VMC"]}
    # The reduced dimension is known only after the requested charge/irrep
    # basis is constructed. The solver preflights its enumeration and workspace
    # first, then applies any explicit user dimension constraint to that space.
    return {"status": "ok", "method": "ed", "hilbert_dimension": dimension,
            "ed_max_dimension": limit,
            "basis_dimension":selected_basis,"estimated_basis_workspace_bytes":basis_bytes,
            "resource_check": "selected-sector basis and eigensolver preflight",
            "limitations": ["Exact finite-cluster diagonalization only; no thermodynamic-limit claim."]}
