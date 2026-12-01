"""Explicit physical local matrices and backend-independent measurement plans."""
from copy import deepcopy
import itertools
import math

import numpy as np

from research.contracts import restore_complex, json_safe

PHYSICAL_NAMES = {"physical_observables", "physical_correlations"}


def validate_physical_observables(model):
    block = model.get("physical_observables")
    if block is None:
        return None
    if not isinstance(block, dict) or block.get("schema_version") != "local-observables/v1":
        raise ValueError("physical observable schema must be local-observables/v1")
    if not isinstance(block.get("operators"), list) or not block["operators"]:
        raise ValueError("physical observable operators must be a nonempty list")
    block = deepcopy(restore_complex(block))
    hilbert = model.get("local_hilbert", {})
    basis_sites = model.get("lattice_structure", {}).get("basis_sites", [])
    site_records = {s["site_ref"]: s for s in hilbert.get("sites", [])}
    registry = hilbert.get("basis_registry", {})
    seen, conventions = set(), {}
    for op in block["operators"]:
        if not isinstance(op, dict):
            raise ValueError("physical observable must be an object")
        for key in ("observable_id", "units", "coordinate_frame"):
            if not isinstance(op.get(key), str) or not op[key].strip():
                raise ValueError("physical observable requires " + key)
        site = op.get("site")
        if isinstance(site, bool) or not isinstance(site, int) or not 0 <= site < len(basis_sites):
            raise ValueError("physical observable site outside structure")
        identity = (op["observable_id"], site)
        if identity in seen:
            raise ValueError("duplicate physical observable id/site")
        seen.add(identity)
        basis = op.get("basis_ref")
        if basis != site_records.get(basis_sites[site]["site_ref"], {}).get("basis_ref") or basis not in registry:
            raise ValueError("physical observable basis does not match its model site")
        d = int(registry[basis]["dimension"])
        components, matrices = op.get("components"), op.get("matrices")
        if (not isinstance(components, list) or not components or
                any(not isinstance(c, str) or not c for c in components) or
                len(set(components)) != len(components) or matrices is None or len(matrices) != len(components)):
            raise ValueError("physical observable components must uniquely name each matrix")
        parsed = []
        for matrix in matrices:
            matrix = np.asarray(matrix, dtype=complex)
            if (matrix.shape != (d, d) or not np.all(np.isfinite(matrix)) or
                    not np.allclose(matrix, matrix.conj().T, atol=1e-12, rtol=1e-12)):
                raise ValueError("physical observable matrix must be finite, Hermitian and match its basis")
            parsed.append(matrix.tolist())
        op["matrices"] = parsed
        convention = (tuple(components), op["units"], op["coordinate_frame"])
        if op["observable_id"] in conventions and conventions[op["observable_id"]] != convention:
            raise ValueError("physical observable components/units/frame differ between sites")
        conventions[op["observable_id"]] = convention
    return block


def _pack(matrix):
    return {"real": matrix.real.tolist(), "imag": matrix.imag.tolist()}


def query_matrix(query):
    return np.asarray(query["matrix"]["real"]) + 1j * np.asarray(query["matrix"]["imag"])


def prepare_physical_measurement(model, request):
    """Compile only requested measurements, preserving site and factor order."""
    requested = request.get("observables", True)
    block = validate_physical_observables(model)
    enabled = bool(block) if requested is True else bool(set(requested or []) & PHYSICAL_NAMES)
    if not enabled:
        if "observable_momenta" in request:
            raise ValueError("observable_momenta requires physical_correlations")
        return None
    if block is None:
        raise ValueError("physical observable operator matrices must be supplied; none are inferred")
    correlations = not isinstance(requested, bool) and "physical_correlations" in requested
    q_points = np.asarray(request.get("observable_momenta", []), dtype=float)
    if q_points.size:
        if not correlations or q_points.ndim != 2 or q_points.shape[1] != 3 or not np.all(np.isfinite(q_points)):
            raise ValueError("observable_momenta requires physical_correlations and finite Nx3 momenta")
    elif "observable_momenta" in request:
        raise ValueError("observable_momenta must be nonempty")
    from quantum.retained_operators import retained_layout, positive
    d, shape, basis_count, n = retained_layout(model, request.get("supercell_shape"))
    grouped = {}
    for op in block["operators"]:
        grouped.setdefault(op["observable_id"], []).append(op)
    # Preflight the explicit matrix queries before quadratic correlation allocation.
    estimate = 0
    for records in grouped.values():
        count = len(records) * math.prod(shape) * len(records[0]["components"])
        estimate += 512 * count + 64 * count * d * d
        if correlations:
            estimate += (count * (count + 1) // 2) * (512 + 64 * d ** 4) + 64 * count * count
    if estimate > positive(request.get("max_memory_mb", 512), "max_memory_mb") * 1024 ** 2:
        raise ValueError("physical observable workspace exceeds max_memory_mb")
    queries, groups = [], []
    def add(sites, matrix):
        index = len(queries)
        queries.append({"sites": list(sites), "matrix": _pack(matrix)})
        return index
    for identifier, records in grouped.items():
        slots, sites, positions, means = [], [], [], []
        for ci, cell in enumerate(itertools.product(*(range(x) for x in shape))):
            for record in sorted(records, key=lambda r: r["site"]):
                site = ci * basis_count + record["site"]
                position = model["lattice_structure"]["basis_sites"][record["site"]].get("position")
                if q_points.size and (position is None or len(position) != 3 or not np.all(np.isfinite(position))):
                    raise ValueError("physical structure factors require explicit fractional site positions")
                positions.append((np.asarray(cell) + np.asarray(position)).tolist() if position is not None else None)
                sites.append(site)
                matrices = [np.asarray(m, dtype=complex) for m in record["matrices"]]
                means.append([add([site], matrix) for matrix in matrices])
                slots.extend((site, matrix) for matrix in matrices)
        pairs = []
        if correlations:
            for a, (i, left) in enumerate(slots):
                for b in range(a, len(slots)):
                    j, right = slots[b]
                    sites_query, matrix = ([i], left @ right) if i == j else ([i, j], np.kron(left, right))
                    pairs.append([a, b, add(sites_query, matrix)])
        groups.append({"observable_id": identifier, "components": records[0]["components"],
                       "units": records[0]["units"], "coordinate_frame": records[0]["coordinate_frame"],
                       "sites": sites, "positions": positions, "mean_indices": means,
                       "pair_indices": pairs,
                       "projection": [record.get("projection", {"kind": "supplied_in_model_basis"}) for record in records]})
    return {"queries": queries, "groups": groups, "correlations": correlations,
            "q_points": q_points.tolist(), "estimated_workspace_bytes": estimate,
            "supercell_shape": list(shape), "local_dimension": d, "site_count": n}


def summarize_physical_measurements(plan, values, *, state, standard_errors=None):
    if plan is None:
        return None
    values = np.asarray(values, dtype=complex)
    if values.shape != (len(plan["queries"]),) or not np.all(np.isfinite(values)):
        raise ValueError("physical measurement values are missing or nonfinite")
    result = []
    for group in plan["groups"]:
        output = {key: deepcopy(group[key]) for key in ("observable_id", "components", "units",
                  "coordinate_frame", "sites", "positions", "projection")}
        indices = np.asarray(group["mean_indices"])
        mean = values[indices].real
        output["expectations"] = mean.tolist()
        if standard_errors is not None:
            output["expectation_standard_errors"] = np.asarray(standard_errors)[indices].tolist()
        if plan["correlations"]:
            size, components = len(group["sites"]), len(group["components"])
            corr = np.zeros((size * components, size * components), dtype=complex)
            for a, b, index in group["pair_indices"]:
                corr[a, b], corr[b, a] = values[index], values[index].conjugate()
            corr = corr.reshape(size, components, size, components)
            connected = corr - np.einsum("ia,jb->iajb", mean, mean)
            output["correlations"] = {"layout": "site,component,site,component",
                                      "tensor": json_safe(corr), "connected_tensor": json_safe(connected),
                                      "units": group["units"] + "^2"}
            if standard_errors is not None:
                errors = np.zeros((size * components, size * components))
                for a, b, index in group["pair_indices"]:
                    errors[a, b] = errors[b, a] = standard_errors[index]
                output["correlations"]["standard_error_tensor"] = errors.reshape(size, components, size, components).tolist()
                output["correlations"]["error_scope"] = "Root-sum-square error of real/imaginary estimators; cross-query covariance not included."
            output["structure_factors"] = []
            for q in plan["q_points"]:
                phase = np.exp(-2j * np.pi * np.asarray(group["positions"]) @ np.asarray(q))
                output["structure_factors"].append({"q": q,
                    "matrix": json_safe(np.einsum("i,j,iajb->ab", phase.conj(), phase, corr) / size),
                    "connected_matrix": json_safe(np.einsum("i,j,iajb->ab", phase.conj(), phase, connected) / size),
                    "units": group["units"] + "^2", "normalization": "1 / number of explicitly measured sites"})
        result.append(output)
    return {"schema_version": "physical-observables/v1", "state": state,
            "supercell_shape": plan["supercell_shape"], "momentum_coordinates": "primitive reciprocal lattice units",
            "operators": result, "limitations": ["Only supplied operators and explicitly covered sites are measured.",
                "Projected operators retain their recorded projection approximation."]}


def measure_state_vector(plan, psi):
    """Exact expectation of each local query, without global operator matrices."""
    if plan is None:
        return None
    tensor = np.asarray(psi).reshape((plan["local_dimension"],) * plan["site_count"])
    values = []
    for query in plan["queries"]:
        matrix = query_matrix(query)
        local = np.moveaxis(tensor, query["sites"], range(len(query["sites"]))).reshape(len(matrix), -1)
        values.append(np.vdot(local, matrix @ local))
    return summarize_physical_measurements(plan, values, state="returned pure state in the input retained basis")


def measure_product_rays(plan, classical):
    if plan is None:
        return None
    d, n, shape = plan["local_dimension"], plan["site_count"], plan["supercell_shape"]
    basis_count = n // math.prod(shape)
    vectors = {}
    for entry in classical["local_rays"]:
        x, y, z = entry["cell"]
        index = ((x * shape[1] + y) * shape[2] + z) * basis_count + int(entry.get("site", 0))
        vector = np.asarray([complex(v.get("real", v.get("re", 0)), v.get("imag", v.get("im", 0)))
                             if isinstance(v, dict) else complex(v) for v in entry["vector"]])
        norm = np.linalg.norm(vector)
        if index in vectors or not 0 <= index < n or vector.shape != (d,) or not np.isfinite(norm) or abs(norm - 1) > 1e-7:
            raise ValueError("physical measurements require normalized, complete, unique local rays")
        vectors[index] = vector / norm
    if len(vectors) != n:
        raise ValueError("physical measurements require a ray at every finite-cluster site")
    values = []
    for query in plan["queries"]:
        vector = np.ones(1, dtype=complex)
        for site in query["sites"]:
            vector = np.kron(vector, vectors[site])
        values.append(np.vdot(vector, query_matrix(query) @ vector))
    return summarize_physical_measurements(plan, values, state="finite periodic product state of saved local rays")
