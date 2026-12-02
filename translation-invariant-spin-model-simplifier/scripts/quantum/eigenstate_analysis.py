"""Evidence-bearing labels for finite-cluster ED states.

No expectation is promoted to a quantum number without conservation and a
small state residual. Degenerate-space rotations are optional and never
complete a missing multiplet by assumption.
"""
from dataclasses import dataclass
import json

import numpy as np
import scipy.linalg
from common.accurate_sums import complex_fsum, matrix_fsum


EXACT_CHECK_LIMIT = 256


def analysis_options(request, *, retained):
    raw = request.get("eigenstate_analysis")
    if raw is None or raw is False:
        return None
    if raw is True:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("eigenstate_analysis must be true, false or an object")
    allowed = {"resolve_degeneracies", "tolerance", "degeneracy_tolerance", "charges", "permutations"}
    if set(raw) - allowed:
        raise ValueError("unknown eigenstate_analysis settings: " + ",".join(sorted(set(raw) - allowed)))
    result = {"resolve_degeneracies": True, "tolerance": 1e-8,
              "degeneracy_tolerance": 1e-9, "charges": [], "permutations": [], **raw}
    if not isinstance(result["resolve_degeneracies"], bool):
        raise ValueError("resolve_degeneracies must be boolean")
    for key in ("tolerance", "degeneracy_tolerance"):
        value = result[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) or value <= 0:
            raise ValueError("eigenstate_analysis " + key + " must be finite and positive")
        if value > 1e-4:
            raise ValueError("eigenstate_analysis tolerances must be <= 1e-4")
    names = set()
    for key, fields in (("charges", {"name", "observable_id", "component"}),
                        ("permutations", {"name", "sites"})):
        records = result[key]
        if not isinstance(records, list):
            raise ValueError(key + " must be a list")
        if records and not retained:
            raise ValueError(key + " are currently supported only for retained-local ED")
        for record in records:
            if not isinstance(record, dict) or set(record) != fields:
                raise ValueError(key + " records require exactly " + ",".join(sorted(fields)))
            name = record["name"]
            if not isinstance(name, str) or not name or name in names or name.startswith("translation_"):
                raise ValueError("eigenstate operator names must be unique and not translation_* ")
            names.add(name)
            if key == "charges" and any(not isinstance(record[k], str) or not record[k]
                                        for k in ("observable_id", "component")):
                raise ValueError("charge observable_id and component must be nonempty strings")
    if len(names) > 32:
        raise ValueError("at most 32 explicit eigenstate operators are supported")
    return result


def analysis_workspace(dimension, count):
    """Additional temporary vectors, projected matrices and exact witnesses."""
    return (16 * dimension * (5 * count + 16) + 128 * count * count
            + (8 * 16 * dimension ** 2 if dimension <= EXACT_CHECK_LIMIT else 0))


def analysis_output_workspace(count, operator_count, site_count, d, kinds, q_count=0):
    # Python/JSON object graphs cost much more than their numeric arrays.
    per_state = 4096 * (operator_count + 1)
    if "local_density_matrices" in kinds:
        per_state += 1024 * site_count * d * d
    if set(kinds) & {"correlations", "structure_factor"}:
        per_state += 128 * site_count * site_count + 512 * site_count
    if "structure_factor" in kinds:
        per_state += 1024 * q_count
    if "entanglement" in kinds:
        per_state += 4096 + 512 * site_count
    return int(count * per_state)


def physical_output_workspace(plan):
    """Conservative retained Python/JSON size of one physical result."""
    if plan is None:
        return 0
    from research.contracts import json_safe
    total = 0
    for group in plan["groups"]:
        sites, components = len(group["sites"]), len(group["components"])
        slots = sites * components
        metadata = {k: v for k, v in group.items() if k not in {"mean_indices", "pair_indices"}}
        total += 8192 + 64 * len(json.dumps(json_safe(metadata)).encode("utf-8")) + 512 * slots
        if plan["correlations"]:
            # Raw and connected complex tensors, plus raw/connected S(q).
            total += 1024 * slots * slots
            total += 1024 * len(plan["q_points"]) * components * components
    return total


@dataclass
class StateOperator:
    name: str
    kind: str
    apply: object
    norm_bound: float
    conservation: dict
    metadata: dict
    identity_offset: float = 0.
    outside_norm: object = None


def unverified(method):
    return {"status": "not_verified", "method": method, "scope": "full_cluster"}


def relative_norm(numerator, scale):
    return float(np.linalg.norm(numerator) / max(float(scale), np.finfo(float).tiny))


def exact_conservation(hamiltonian, operator, tolerance, scope):
    # Remove the energy origin: a huge constant shift must not hide a broken symmetry.
    dimension = hamiltonian.shape[0]
    identity = np.eye(dimension, dtype=complex)
    if operator.outside_norm is not None and operator.outside_norm(identity)>tolerance*max(operator.norm_bound,np.finfo(float).tiny):
        return {"status":"not_verified","method":"operator-leaves-selected-sector","scope":scope}
    h = np.asarray(hamiltonian @ identity)
    q = np.asarray(operator.apply(identity))
    h -= np.trace(h) / dimension * identity
    error = relative_norm(h @ q - q @ h, np.linalg.norm(h) * operator.norm_bound)
    return {"status": "conserved" if error <= tolerance else "not_conserved",
            "method": "complete-matrix-commutator", "scope": scope,
            "relative_commutator_norm": error, "tolerance": tolerance}


def _groups(values, tolerance):
    groups = []
    for index, value in enumerate(values):
        if not groups or abs(value - values[groups[-1][0]]) > tolerance:
            groups.append([])
        groups[-1].append(index)
    return groups


def _complex(value):
    return {"real": float(np.real(value)), "imag": float(np.imag(value))}


def analyze_eigenstates(hamiltonian, values, vectors, operators, options, *,
                       scope, complete_ordered_spectrum=False):
    """Return rotated vectors and JSON-safe diagnostics; energies stay paired.

    `scope` describes the invariant space on which H and each operator act.
    Exact checks here certify only this space, never unexamined sectors.
    """
    tolerance = options["tolerance"]
    dimension, count = vectors.shape
    vectors = np.asarray(vectors, dtype=complex).copy()
    for operator in operators:
        if operator.conservation["status"] == "not_verified" and dimension <= EXACT_CHECK_LIMIT:
            operator.conservation = exact_conservation(hamiltonian, operator, tolerance, scope)
    energies = _groups(values, options["degeneracy_tolerance"])
    subgroups = [list(group) for group in energies]
    attempts = []
    if options["resolve_degeneracies"]:
        for operator in operators:
            if operator.conservation["status"] != "conserved":
                continue
            refined = []
            for indices in subgroups:
                if len(indices) < 2:
                    refined.append(indices)
                    continue
                block = vectors[:, indices]
                acted = operator.apply(block)
                small = block.conj().T @ acted
                leakage = relative_norm(acted - block @ small,
                                        operator.norm_bound * np.sqrt(len(indices)))
                if operator.outside_norm is not None:
                    leakage=float(np.hypot(leakage,operator.outside_norm(block)/max(
                        operator.norm_bound*np.sqrt(len(indices)),np.finfo(float).tiny)))
                event = {"operator": operator.name, "state_indices": indices,
                         "relative_subspace_leakage": leakage}
                attempts.append(event)
                if leakage > tolerance:
                    event["status"] = "unresolved_subspace_not_closed"
                    refined.append(indices)
                    continue
                if operator.kind == "hermitian":
                    labels, rotation = np.linalg.eigh((small + small.conj().T) / 2)
                else:
                    triangular, rotation = scipy.linalg.schur(small, output="complex")
                    labels = np.diag(triangular)
                    angles = np.mod(np.angle(labels), 2 * np.pi)
                    angles[np.isclose(angles, 2 * np.pi, atol=tolerance, rtol=0)] = 0
                    order = np.argsort(angles)
                    labels, rotation = labels[order], rotation[:, order]
                candidate = block @ rotation
                old_residual = np.linalg.norm(hamiltonian @ block - block * values[indices])
                new_residual = np.linalg.norm(hamiltonian @ candidate - candidate * values[indices])
                # Rotating nearly equal energies is allowed only within the specified
                # absolute energy tolerance, and its resulting residual is reported.
                limit = old_residual + options["degeneracy_tolerance"] * np.sqrt(len(indices))
                if new_residual > max(limit * 1.01, 1e-12):
                    event["status"] = "unresolved_energy_residual"
                    refined.append(indices)
                    continue
                vectors[:, indices] = candidate
                event["status"] = "resolved"
                for group in _groups(labels, tolerance * max(operator.norm_bound, np.finfo(float).tiny)):
                    refined.append([indices[i] for i in group])
            subgroups = refined
    diagnostics = {}
    states = []
    energy_residuals = [float(np.linalg.norm(hamiltonian @ vectors[:, i] - values[i] * vectors[:, i]))
                        for i in range(count)]
    orthogonality = float(np.linalg.norm(vectors.conj().T @ vectors - np.eye(count)))
    for i in range(count):
        states.append({"index": i, "energy": float(values[i]),
                       "energy_residual_norm": energy_residuals[i], "quantum_numbers": {}})
    for operator in operators:
        diagnostics[operator.name] = {"kind": operator.kind,
                                     "conservation": operator.conservation,
                                     "identity_offset": operator.identity_offset, **operator.metadata}
        for i, record in enumerate(states):
            psi = vectors[:, i]
            acted = operator.apply(psi)
            mean = np.vdot(psi, acted)
            reported_mean = mean + operator.identity_offset
            residual = float(np.linalg.norm(acted - mean * psi))
            if operator.outside_norm is not None:
                residual=float(np.hypot(residual,operator.outside_norm(psi)))
            sharp = residual <= tolerance * max(operator.norm_bound, np.finfo(float).tiny)
            good = bool(sharp and operator.conservation["status"] == "conserved"
                        and orthogonality <= 1e-7
                        and energy_residuals[i] <= max(1e-8, options["degeneracy_tolerance"] * 10))
            item = {"expectation": float(reported_mean.real) if operator.kind == "hermitian" else _complex(mean),
                    "eigenstate_residual_norm": residual, "sharp": bool(sharp),
                    "good_quantum_number": good,
                    "value": (float(reported_mean.real) if operator.kind == "hermitian" else _complex(mean)) if good else None}
            if operator.kind == "hermitian":
                item["variance"] = residual ** 2
            else:
                item["phase_radians"] = float(np.angle(mean)) if good else None
                period = operator.metadata.get("period")
                if period and good:
                    label = int(round(np.angle(mean) * period / (2 * np.pi))) % period
                    if abs(mean - np.exp(2j * np.pi * label / period)) <= tolerance * 2:
                        item["momentum_index"] = label
                        item["momentum_rlu"] = label / period
            if operator.metadata.get("spin_casimir"):
                item["spin"] = None
                if good and mean.real >= -tolerance:
                    spin = (np.sqrt(max(0., 1 + 4 * mean.real)) - 1) / 2
                    nearest = round(2 * spin) / 2
                    if abs(spin - nearest) <= tolerance:
                        item["spin"] = float(nearest)
            record["quantum_numbers"][operator.name] = item
    groups = []
    for group_id, indices in enumerate(energies):
        at_boundary = indices[-1] == count - 1 and count < dimension
        complete = bool(complete_ordered_spectrum and not at_boundary)
        groups.append({"id": group_id, "state_indices": indices,
                       "returned_multiplicity": len(indices), "complete": complete,
                       "touches_upper_spectrum_boundary": at_boundary,
                       "completeness_scope": scope,
                       "reason": ("ordered dense spectrum or complete solved space" if complete else
                                  "returned low-energy vectors do not certify the entire degenerate eigenspace")})
        for i in indices:
            states[i]["degeneracy_group"] = group_id
    return vectors, {"schema_version": "eigenstate-analysis/v1", "scope": scope,
                     "state_count": count, "operators": diagnostics, "states": states,
                     "degeneracy_groups": groups, "resolution_attempts": attempts,
                     "orthogonality_error": orthogonality,
                     "tolerance": tolerance, "degeneracy_tolerance": options["degeneracy_tolerance"],
                     "limitations": [
                         "Conservation is numerical and applies only to its explicitly reported space.",
                         "A sharp expectation without verified conservation is not labeled a good quantum number.",
                         "Incomplete degenerate spaces and noncommuting labels can remain unresolved.",
                         "Properties refer to individual returned pure states; no degenerate ensemble is implied.",
                         "No non-Abelian irrep or antiunitary time-reversal eigenvalue is inferred."]}


def translated_sites(shape, basis_count, axis):
    cells = list(np.ndindex(*shape))
    lookup = {cell: i for i, cell in enumerate(cells)}
    permutation = []
    for cell in cells:
        moved = list(cell)
        moved[axis] = (moved[axis] + 1) % shape[axis]
        permutation.extend(lookup[tuple(moved)] * basis_count + b for b in range(basis_count))
    return permutation


def canonical_local_supports(terms, d):
    """Merge scalar/one-body pieces hidden inside pair matrices.

    Returned supports have zero partial trace on each factor, hence distinct
    supports are orthogonal in the normalized global Hilbert-Schmidt metric.
    Global scalar energy shifts are omitted only in this diagnostic view.
    """
    identity = np.eye(d)
    result = {}
    def add(sites, matrix):
        result.setdefault(sites, []).append(matrix)
    for sites, matrix in terms:
        sites = tuple(sites)
        if len(sites) == 1:
            add(sites, matrix - complex_fsum(matrix.diagonal()) / d * identity)
        else:
            if sites[0] > sites[1]:
                sites = sites[::-1]
                matrix = matrix.reshape(d, d, d, d).transpose(1, 0, 3, 2).reshape(d * d, d * d)
            tensor = matrix.reshape(d, d, d, d)
            scalar = complex_fsum(matrix.diagonal()) / (d * d)
            left = matrix_fsum(tensor[:, i, :, i] for i in range(d)) / d - scalar * identity
            right = matrix_fsum(tensor[i, :, i, :] for i in range(d)) / d - scalar * identity
            connected = matrix_fsum([matrix, -np.kron(left, identity), -np.kron(identity, right), -scalar*np.eye(d*d)])
            add((sites[0],), left)
            add((sites[1],), right)
            add(sites, connected)
    return [(sites, matrix_fsum(matrices)) for sites, matrices in result.items()]


def normalized_support_norm(terms, d):
    return float(np.sqrt(sum(np.linalg.norm(matrix) ** 2 / d ** len(sites) for sites, matrix in terms)))


def permutation_conservation(terms, permutation, d, tolerance, *, canonical=False):
    if not canonical:
        terms = canonical_local_supports(terms, d)
    def collect(moved):
        result = {}
        for sites, matrix in terms:
            sites = tuple(permutation[i] for i in sites) if moved else tuple(sites)
            order = np.argsort(sites)
            key = tuple(sorted(sites))
            k = len(sites)
            arranged = matrix.reshape((d,) * (2 * k)).transpose(
                list(order) + [int(i) + k for i in order]).reshape(matrix.shape)
            result[key] = result.get(key, 0) + arranged
        return result
    original, moved = collect(False), collect(True)
    difference = [(key, original.get(key, 0) - moved.get(key, 0)) for key in original.keys() | moved.keys()]
    error = normalized_support_norm(difference, d)
    scale = normalized_support_norm(original.items(), d)
    relative = error / max(scale, np.finfo(float).tiny)
    return {"status": "conserved" if relative <= tolerance else "not_conserved",
            "method": "canonical-support-full-operator-permutation", "scope": "full_cluster",
            "relative_hilbert_schmidt_difference": float(relative), "tolerance": tolerance}
