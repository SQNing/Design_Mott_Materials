"""Explicit physical local matrices and backend-independent measurement plans."""
from copy import deepcopy
import itertools
import math

import numpy as np

from research.contracts import restore_complex, json_safe
from common.accurate_sums import complex_fsum, local_operator_sum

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
        corrections = op.get("bond_corrections", [])
        if not isinstance(corrections, list):
            raise ValueError("physical bond corrections must be a list")
        identities = set()
        for correction in corrections:
            if not isinstance(correction, dict):
                raise ValueError("physical bond correction must be an object")
            source, target = correction.get("source"), correction.get("target")
            if any(isinstance(s, bool) or not isinstance(s, int) or not 0 <= s < len(basis_sites)
                   for s in (source, target)):
                raise ValueError("physical bond correction site outside structure")
            translation, anchor = correction.get("translation"), correction.get("anchor")
            if (not isinstance(translation, list) or len(translation) != 3 or
                    any(isinstance(x, bool) or not isinstance(x, int) for x in translation)):
                raise ValueError("physical bond correction translation must be three integers")
            if anchor not in ("source", "target") or correction[anchor] != site:
                raise ValueError("physical bond correction anchor must identify the observable site")
            if source == target and not any(translation):
                raise ValueError("physical pair correction requires distinct sites")
            if isinstance(correction.get("order"), bool) or correction.get("order") != 2:
                raise ValueError("physical bond correction order must be 2")
            identity = (source, target, tuple(translation), anchor)
            if identity in identities:
                raise ValueError("duplicate physical bond correction")
            identities.add(identity)
            pair_dim = math.prod(int(registry[site_records[basis_sites[s]["site_ref"]]["basis_ref"]]["dimension"])
                                 for s in (source, target))
            matrices = correction.get("matrices")
            if not isinstance(matrices, list) or len(matrices) != len(components):
                raise ValueError("physical pair correction components do not match local components")
            parsed = []
            for matrix in matrices:
                matrix = np.asarray(matrix, complex)
                if matrix.shape != (pair_dim, pair_dim) or not np.all(np.isfinite(matrix)):
                    raise ValueError("physical pair correction matrix has invalid dimension or values")
                centered = matrix - matrix[0, 0].real*np.eye(pair_dim)
                scale = np.max(abs(centered))
                if np.max(abs(centered-centered.conj().T)) > 1e-12*scale:
                    raise ValueError("physical pair correction must be Hermitian")
                parsed.append(matrix.tolist())
            correction["matrices"] = parsed
        convention = (tuple(components), op["units"], op["coordinate_frame"])
        if op["observable_id"] in conventions and conventions[op["observable_id"]] != convention:
            raise ValueError("physical observable components/units/frame differ between sites")
        conventions[op["observable_id"]] = convention
    return block


def _pack(matrix):
    return {"real": matrix.real.tolist(), "imag": matrix.imag.tolist()}


def query_matrix(query):
    return np.asarray(query["matrix"]["real"]) + 1j * np.asarray(query["matrix"]["imag"])


def physical_local_terms(record, cell, shape, basis_count):
    """One logical local observable is a sum of onsite and anchored bond terms."""
    def index(coordinates, site):
        x, y, z = [int(v) % length for v, length in zip(coordinates, shape)]
        return ((x*shape[1]+y)*shape[2]+z)*basis_count+site
    site = index(cell, record["site"])
    terms = [[([site], np.asarray(matrix, complex))] for matrix in record["matrices"]]
    for correction in record.get("bond_corrections", []):
        delta = np.asarray(correction["translation"], int)
        source_cell = np.asarray(cell) - delta if correction["anchor"] == "target" else np.asarray(cell)
        sites = [index(source_cell, correction["source"]), index(source_cell+delta, correction["target"])]
        if sites[0] == sites[1]:
            raise ValueError("physical pair correction wraps to a self pair; use a cluster with distinct endpoints")
        for component, matrix in zip(terms, correction["matrices"]):
            component.append((sites, np.asarray(matrix, complex)))
    # Remove only exact identity factors before contractions/products. General
    # matrices retain all entries, including weak diagonals that a partial-trace
    # decomposition could erase by introducing large cancelling intermediates.
    result = []
    d = len(record['matrices'][0])
    for component in terms:
        supports, scalar = local_operator_sum(component, d)
        if scalar:
            supports.append(((site,), scalar*np.eye(d)))
        result.append([(list(sites), matrix) for sites, matrix in supports])
    return result


def _support_matrix(matrix, sites, union, d):
    order = list(sites) + [i for i in union if i not in sites]
    full = np.kron(matrix, np.eye(d**(len(union)-len(sites))))
    axes = [order.index(i) for i in union]
    return full.reshape([d]*(2*len(union))).transpose(axes+[len(union)+i for i in axes]).reshape(full.shape)


def prepare_physical_measurement(model, request):
    """Compile only requested measurements, preserving site and factor order."""
    requested = request.get("observables", True)
    enabled = bool(model.get('physical_observables')) if requested is True else bool(set(requested or []) & PHYSICAL_NAMES)
    if not enabled:
        if "observable_momenta" in request:
            raise ValueError("observable_momenta requires physical_correlations")
        return None
    block = model.get('physical_observables')
    if block is None:
        raise ValueError("physical observable operator matrices must be supplied; none are inferred")
    if (not isinstance(block, dict) or block.get('schema_version') != 'local-observables/v1'
            or not isinstance(block.get('operators'), list) or not block['operators']):
        raise ValueError('physical observables require a local-observables/v1 operator list')
    components_requested = request.get("observable_components")
    if components_requested is not None:
        if (not isinstance(components_requested, (list, tuple)) or not components_requested
                or any(not isinstance(c, str) or not c for c in components_requested)):
            raise ValueError("observable_components must be a nonempty list of component names")
        wanted = set(components_requested)
        selected = []
        for op in block["operators"]:
            keep = [i for i, c in enumerate(op.get("components") or []) if c in wanted]
            if not keep:
                continue
            filtered = dict(op)
            filtered["components"] = [op["components"][i] for i in keep]
            filtered["matrices"] = [op["matrices"][i] for i in keep]
            if op.get("bond_corrections"):
                filtered["bond_corrections"] = [
                    {**correction,
                     "matrices": [correction["matrices"][i] for i in keep]}
                    for correction in op["bond_corrections"]]
            selected.append(filtered)
        if not selected:
            raise ValueError("observable_components selected no supplied observable components")
        block = {"schema_version": block["schema_version"], "operators": selected}
        model = {**model, "physical_observables": block}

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
        if (not isinstance(op, dict) or not isinstance(op.get('observable_id'), str)
                or not isinstance(op.get('components'), list) or not op['components']
                or not isinstance(op.get('bond_corrections', []), list)):
            raise ValueError('physical observable requires id, components and a correction list')
        grouped.setdefault(op["observable_id"], []).append(op)
    # Preflight the explicit matrix queries before quadratic correlation allocation.
    estimate = 0
    for records in grouped.values():
        estimate += sum(2048 + 256*len(r['components'])*(d*d + len(r.get('bond_corrections', []))*d**4)
                        for r in records)
        count = len(records) * math.prod(shape) * len(records[0]["components"])
        # Allow identity offsets and any stripped exact onsite tensor factors.
        terms = max(2+2*len(r.get("bond_corrections", [])) for r in records)
        arity = 2 if any(r.get('bond_corrections') for r in records) else 1
        estimate += count * terms * (1024 + 128*d**(2*arity))
        if correlations:
            estimate += (count*(count+1)//2) * terms**2 * (1024+128*d**(4*arity)) + 128*count*count
    if estimate > positive(request.get("max_memory_mb", 512), "max_memory_mb") * 1024 ** 2:
        raise ValueError("physical observable workspace exceeds max_memory_mb")
    block = validate_physical_observables(model)
    grouped = {}
    for op in block['operators']:
        grouped.setdefault(op['observable_id'], []).append(op)
    queries, groups, combinations = [], [], []
    def add(sites, matrix):
        index = len(queries)
        queries.append({"sites": list(sites), "matrix": _pack(matrix)})
        return index
    def combine(terms):
        index = len(combinations)
        combinations.append([add(sites, matrix) for sites, matrix in terms])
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
                terms = physical_local_terms(record, cell, shape, basis_count)
                means.append([combine(component) for component in terms])
                slots.extend(terms)
        pairs = []
        if correlations:
            for a, left_terms in enumerate(slots):
                for b in range(a, len(slots)):
                    terms = []
                    for i, left in left_terms:
                        for j, right in slots[b]:
                            union = list(i) + [site for site in j if site not in i]
                            matrix = _support_matrix(left, i, union, d) @ _support_matrix(right, j, union, d)
                            terms.append((union, matrix))
                    pairs.append([a, b, combine(terms)])
        groups.append({"observable_id": identifier, "components": records[0]["components"],
                       "units": records[0]["units"], "coordinate_frame": records[0]["coordinate_frame"],
                       "sites": sites, "positions": positions, "mean_indices": means,
                       "pair_indices": pairs,
                       "projection": [record.get("projection", {"kind": "supplied_in_model_basis"}) for record in records]})
    return {"queries": queries, "linear_combinations": combinations, "groups": groups, "correlations": correlations,
            "q_points": q_points.tolist(), "estimated_workspace_bytes": estimate,
            "supercell_shape": list(shape), "local_dimension": d, "site_count": n}


def summarize_physical_measurements(plan, values, *, state, standard_errors=None):
    if plan is None:
        return None
    values = np.asarray(values, dtype=complex)
    if values.shape != (len(plan["queries"]),) or not np.all(np.isfinite(values)):
        raise ValueError("physical measurement values are missing or nonfinite")
    combinations = plan.get("linear_combinations", [[i] for i in range(len(values))])
    values = np.asarray([complex_fsum(values[i] for i in indices) for indices in combinations])
    if standard_errors is not None:
        errors = np.asarray(standard_errors, float)
        if errors.shape != (len(plan["queries"]),) or not np.all(np.isfinite(errors)) or np.any(errors < 0):
            raise ValueError("physical measurement standard errors are missing or invalid")
        standard_errors = np.asarray([math.fsum(errors[i] for i in indices) for indices in combinations])
    result = []
    for group in plan["groups"]:
        output = {key: deepcopy(group[key]) for key in ("observable_id", "components", "units",
                  "coordinate_frame", "sites", "positions", "projection")}
        indices = np.asarray(group["mean_indices"])
        mean = values[indices].real
        output["expectations"] = mean.tolist()
        if standard_errors is not None:
            output["expectation_standard_errors"] = np.asarray(standard_errors)[indices].tolist()
            output["error_scope"] = "Conservative sum of primitive standard errors; cross-query covariance is unknown."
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
                output["correlations"]["error_scope"] = "Conservative sum of primitive standard errors; cross-query covariance is unknown."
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
                "Projected operators retain their recorded projection approximation.",
                "Correlations are products of the supplied effective operators; full electronic equal-time products require separate downfolding."]}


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
