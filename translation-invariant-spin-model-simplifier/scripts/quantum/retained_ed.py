"""Finite periodic ED of complete onsite and two-site local operators.

The local basis is exactly the retained-state basis in the canonical model.
No spin representation, conserved charge, or physical moment is inferred from
its dimension. Larger clusters use tensor contractions, never a dense global
Hamiltonian. The research entrypoint supplies a symmetry-validated model.
"""
from dataclasses import dataclass
import itertools
import math

import numpy as np
from scipy.sparse.linalg import ArpackError, LinearOperator

from common.canonical_hamiltonian import pair_coefficient_representation
from common.quantum_method_routing import DEFAULT_ED_MAX_DIMENSION, HARD_ED_MAX_DIMENSION
from quantum.ed_solver import _DENSE_SECTOR_LIMIT, _lowest_eigenpairs
from research.contracts import json_safe, restore_complex


_OBSERVABLES = {"gaps", "entanglement", "local_density_matrices"}
_SETTINGS = {
    "supercell_shape", "max_dimension", "quantum_method", "method", "backend",
    "spin", "spin_length", "sz_total", "momentum", "compare_sectors", "boundary",
    "eigenvalues", "tolerance", "maxiter", "seed", "max_memory_mb", "observables",
    "entanglement_cut",
}


def _integer(value, name, minimum=0):
    try:
        parsed = int(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("%s must be an integer >= %d" % (name, minimum)) from exc
    if isinstance(value, bool) or parsed != value or parsed < minimum:
        raise ValueError("%s must be an integer >= %d" % (name, minimum))
    return parsed


def _positive(value, name):
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("%s must be positive and finite" % name)
    return value


@dataclass
class RetainedCluster:
    local_dimension: int
    shape: tuple
    basis_count: int
    site_count: int
    dimension: int
    terms: list
    term_mapping: list
    onsite_term_count: int
    pair_term_count: int
    estimated_workspace_bytes: int
    observables: list
    entanglement_cut: list


def prepare_retained_ed(model, request):
    """Validate the whole model/request before allocating any Hilbert vectors.

    Canonical terms occur once per primitive cell; their directed reading fixes
    the order of the local tensor factors. Finite-periodic image multiplicities
    are preserved. A pair collapsing onto one Hilbert factor is rejected.
    """
    if model.get("schema_version") != "canonical-hamiltonian/v1":
        raise ValueError("retained-local ED requires a validated canonical Hamiltonian")
    unknown = set(request) - _SETTINGS
    if unknown:
        raise ValueError("unsupported retained-local ED settings: " + ",".join(sorted(unknown)))
    if request.get("boundary", "periodic") != "periodic":
        raise ValueError("retained-local ED boundary unsupported: only periodic is connected")
    if request.get("backend", "python") not in {"python", "auto"}:
        raise ValueError("retained-local ED requires the Python backend")
    spaces = model.get("local_hilbert", {}).get("classical_spaces", {})
    if not spaces or any(s.get("kind") != "complex_projective_space" for s in spaces.values()):
        raise ValueError("retained-local ED requires retained local Hilbert spaces")
    dimensions = {_integer(s.get("dimension"), "local dimension", 2) for s in spaces.values()}
    if len(dimensions) != 1:
        raise ValueError("retained-local ED requires one common local dimension")
    d = dimensions.pop()
    shape = request.get("supercell_shape")
    if not isinstance(shape, (list, tuple)) or len(shape) != 3:
        raise ValueError("quantum_cluster: supply supercell_shape as three positive integers")
    shape = tuple(_integer(n, "supercell_shape entry", 1) for n in shape)
    basis = model.get("lattice_structure", {}).get("basis_sites", [])
    if not basis:
        raise ValueError("retained-local ED requires explicit basis sites")
    cell_count, basis_count = math.prod(shape), len(basis)
    site_count = cell_count * basis_count
    limit = min(_integer(request.get("max_dimension", DEFAULT_ED_MAX_DIMENSION),
                         "max_dimension", 1), HARD_ED_MAX_DIMENSION)
    # Bound exponentiation itself for malformed/astronomical cluster requests.
    if site_count > limit.bit_length() or d ** site_count > limit:
        raise ValueError("quantum-ed-dimension-exceeded: reduce the retained-local cluster "
                         "(limit %d); generic retained DMRG/VMC routes are not connected" % limit)
    dimension = d ** site_count
    method = str(request.get("quantum_method", request.get("method", "ed"))).lower().strip()
    if method not in {"ed", "exact_diagonalization", "lanczos", "arnoldi"}:
        raise ValueError("retained-local ED method unsupported: " + method)
    if any(request.get(key) is not None for key in ("spin", "spin_length", "sz_total", "momentum")) or request.get("compare_sectors"):
        raise ValueError("retained-local ED sector unsupported: no spin or conserved-charge "
                         "representation is inferred from the local dimension")
    count = min(_integer(request.get("eigenvalues", 2), "eigenvalues", 1), dimension)
    if dimension > _DENSE_SECTOR_LIMIT and count >= dimension - 2:
        raise ValueError("ARPACK requires eigenvalues < Hilbert dimension - 2")
    _positive(request.get("tolerance", 1e-10), "tolerance")
    _integer(request.get("maxiter", 1000), "maxiter", 1)
    _integer(request.get("seed", 0), "seed")
    memory = _positive(request.get("max_memory_mb", 512), "max_memory_mb") * 1024 ** 2
    requested = request.get("observables") or []
    if requested is True:
        requested = ["gaps", "local_density_matrices"]
    if not isinstance(requested, (list, tuple)) or any(not isinstance(k, str) for k in requested):
        raise ValueError("observables must be a list of retained-local observable names")
    unknown = set(requested) - _OBSERVABLES
    if unknown:
        raise ValueError("retained-local observable operator required or unsupported: " + ",".join(sorted(unknown)))
    cut = []
    if "entanglement" in requested:
        raw_cut = request.get("entanglement_cut", list(range(site_count // 2)))
        if not isinstance(raw_cut, (list, tuple)):
            raise ValueError("entanglement_cut must be a list of site indices")
        cut = [_integer(n, "entanglement_cut site") for n in raw_cut]
        if not cut or len(cut) >= site_count or len(set(cut)) != len(cut) or max(cut) >= site_count:
            raise ValueError("entanglement_cut must be a nonempty proper subset of sites")
    ncv = min(dimension, max(2 * count + 1, 20))
    estimated = 16 * dimension * (3 * ncv + 2 * count + 12)
    if dimension <= _DENSE_SECTOR_LIMIT:
        estimated += 6 * 16 * dimension ** 2
    if estimated > memory:
        raise ValueError("retained-local ED workspace exceeds max_memory_mb before allocation")

    local_terms, mapping = {}, []
    onsite_count = pair_count = 0
    for term in model.get("terms", []):
        family, cluster = term.get("operator_family"), term.get("cluster", [])
        ref = term.get("term_ref", "unnamed term")
        arity = {"local_operator_matrix": 1, "pair_matrix": 2}.get(family)
        if arity is None or len(cluster) != arity or term.get("arity") != arity:
            raise ValueError("solver-capability-mismatch: unsupported complete-model term " + ref)
        if family == "pair_matrix" and pair_coefficient_representation(term, model) != "full_pair_operator":
            raise ValueError("retained-local ED requires full pair operators, not operator-coefficient tensors")
        matrix = np.asarray(restore_complex(term["coefficient"]), dtype=complex)
        if matrix.shape != (d ** arity, d ** arity) or not np.all(np.isfinite(matrix)):
            raise ValueError("invalid full operator matrix: " + ref)
        if np.max(np.abs(matrix - matrix.conj().T)) > 1e-10:
            raise ValueError("non-Hermitian full operator matrix: " + ref)
        members = []
        for member in cluster:
            site = _integer(member.get("site"), "operator site")
            translation = member.get("translation")
            if site >= basis_count or not isinstance(translation, (list, tuple)) or len(translation) != 3:
                raise ValueError("operator site/translation outside declared structure: " + ref)
            shifts = []
            for x in translation:
                if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or int(x) != x:
                    raise ValueError("operator translation must contain integers: " + ref)
                shifts.append(int(x))
            members.append((site, tuple(shifts)))
        if arity == 2 and members[0][0] == members[1][0] and all(
                (a - b) % length == 0 for a, b, length in zip(members[0][1], members[1][1], shape)):
            raise ValueError("quantum periodic images collapse onto one site; enlarge the supercell")
        support = tuple(members)
        if support in local_terms:
            # Multiple declared contributions on one support are one operator.
            # Keep every source term in mapping even when their sum vanishes.
            local_terms[support] = local_terms[support] + matrix
            estimated += matrix.nbytes
        else:
            local_terms[support] = matrix
        mapping.append({"term_ref": ref, "operator_family": family, "instances": cell_count})
        onsite_count += arity == 1
        pair_count += arity == 2
        estimated += matrix.nbytes + cell_count * 256
    if estimated > memory:
        raise ValueError("retained-local ED operator workspace exceeds max_memory_mb before allocation")
    expanded = []
    for cell in itertools.product(*(range(n) for n in shape)):
        for members, matrix in local_terms.items():
            sites = []
            for site, shift in members:
                x, y, z = ((c + t) % length for c, t, length in zip(cell, shift, shape))
                sites.append(((x * shape[1] + y) * shape[2] + z) * basis_count + site)
            expanded.append((tuple(sites), matrix))
    return RetainedCluster(d, shape, basis_count, site_count, dimension, expanded, mapping,
                           onsite_count, pair_count, estimated, list(requested), cut)


class LocalHamiltonian(LinearOperator):
    """Apply each local operator in its declared tensor-factor order."""
    def __init__(self, cluster):
        self.cluster = cluster
        super().__init__(dtype=np.dtype(complex), shape=(cluster.dimension, cluster.dimension))

    def _apply(self, vectors):
        cluster = self.cluster
        extra = () if vectors.ndim == 1 else (vectors.shape[1],)
        tensor = np.asarray(vectors).reshape((cluster.local_dimension,) * cluster.site_count + extra)
        result = np.zeros(tensor.shape, dtype=complex)
        for sites, matrix in cluster.terms:
            axes = tuple(range(len(sites)))
            local = np.moveaxis(tensor, sites, axes)
            acted = (matrix @ local.reshape(matrix.shape[1], -1)).reshape(local.shape)
            result += np.moveaxis(acted, axes, sites)
        return result.reshape(vectors.shape)

    def _matvec(self, vector):
        return self._apply(np.asarray(vector).reshape(-1))

    def _matmat(self, vectors):
        return self._apply(vectors)

    def _adjoint(self):
        return self

    def toarray(self):
        return self._matmat(np.eye(self.cluster.dimension, dtype=complex))


def _observables(cluster, values, vectors, converged, residuals):
    static = {"energy": {"total": float(values[0]) if len(values) else None,
                         "per_site": float(values[0]) / cluster.site_count if len(values) else None}}
    if "gaps" in cluster.observables:
        static["gaps"] = {"definition": "E[level] - E[0] in the full finite retained Hilbert space",
                          "excitation_gaps": [float(v - values[0]) for v in values[1:]]}
    if vectors.shape[1]:
        psi = vectors[:, 0].reshape((cluster.local_dimension,) * cluster.site_count)
        if "local_density_matrices" in cluster.observables:
            sites = []
            for site in range(cluster.site_count):
                state = np.moveaxis(psi, site, 0).reshape(cluster.local_dimension, -1)
                sites.append({"site": site, "matrix": json_safe(state @ state.conj().T)})
            static["local_density_matrices"] = {
                "definition": "one-site partial trace of the returned lowest eigenvector",
                "basis": "input retained-state basis", "sites": sites}
        if "entanglement" in cluster.observables:
            cut = cluster.entanglement_cut
            rest = [site for site in range(cluster.site_count) if site not in cut]
            state = psi.transpose(cut + rest).reshape(cluster.local_dimension ** len(cut), -1)
            singular = np.linalg.svd(state, compute_uv=False)
            probabilities = singular ** 2
            probabilities = probabilities[probabilities > 1e-15]
            static["entanglement"] = {
                "cut_sites": cut, "complement_sites": rest, "entropy_base": 2,
                "definition": "bipartite von Neumann entropy of the returned lowest eigenvector",
                "von_neumann_entropy": float(-np.sum(probabilities * np.log2(probabilities))),
                "schmidt_values_above_1e-8": int(np.count_nonzero(singular > 1e-8))}
    return {
        "schema_version": "observables/v1",
        "provenance": {
            "backend": "ed-retained-local",
            "cluster": {"supercell_shape": list(cluster.shape), "site_count": cluster.site_count,
                        "boundary": "periodic"},
            "sector": {"basis_kind": "full", "sz_total": None, "momentum": None},
            "convergence": {"converged": converged, "max_residual_norm": max(residuals) if residuals else None},
            "state": ("returned lowest eigenvector; arbitrary pure state if the ground space is degenerate"
                      if vectors.shape[1] else "no converged eigenvector")},
        "static": static,
        "dynamic": {"status": "deferred", "reason": "Retained-local dynamical spectra are not connected."}}


def solve_retained_low_energy(model, request):
    cluster = prepare_retained_ed(model, request)
    operator = LocalHamiltonian(cluster)
    count = min(int(request.get("eigenvalues", 2)), cluster.dimension)
    tolerance = float(request.get("tolerance", 1e-10))
    numerical_issue = None
    # A scalar identity has no Krylov expansion and makes ARPACK break down.
    # Recognize it from the complete local matrices, without probing/guessing
    # the operator from a single random vector.
    scalar_identity = all(np.array_equal(matrix, matrix[0, 0] * np.eye(len(matrix)))
                          for _, matrix in cluster.terms)
    if scalar_identity:
        offset = sum(matrix[0, 0].real for _, matrix in cluster.terms)
        values = np.full(count, offset)
        vectors = np.eye(cluster.dimension, count, dtype=complex)
        method, products = "scalar-identity", 0
    else:
        try:
            values, vectors, method, products = _lowest_eigenpairs(
                operator, count, tolerance, int(request.get("maxiter", 1000)), int(request.get("seed", 0)))
            if method == "arpack-lanczos":
                # This route uses complex operators: scipy.eigsh delegates to Arnoldi.
                method = "arpack-arnoldi"
        except ArpackError as exc:
            values, vectors = np.zeros(0), np.zeros((cluster.dimension, 0), dtype=complex)
            method, products, numerical_issue = "arpack-breakdown", None, str(exc)
        if method != "dense-lapack" and len(values):
            # Complex eigsh uses Arnoldi; degenerate eigenvectors need not be
            # orthogonal. Orthonormalize their span, then solve its Hermitian
            # Rayleigh-Ritz problem. A deficient span remains inconclusive.
            basis, singular, _ = np.linalg.svd(vectors, full_matrices=False)
            rank = np.count_nonzero(singular > singular[0] * 1e-12)
            basis = basis[:, :rank]
            projected = basis.conj().T @ (operator @ basis)
            values, rotation = np.linalg.eigh((projected + projected.conj().T) / 2)
            vectors = basis @ rotation
            products += rank
    residuals = [float(np.linalg.norm(operator @ vectors[:, k] - value * vectors[:, k]))
                 for k, value in enumerate(values)]
    if products is not None:
        products += len(values)
    scale = max(1., float(np.max(np.abs(values)))) if len(values) else 1.
    residual_limit = max(1e-8, 10 * tolerance * scale)
    orthogonality = float(np.linalg.norm(vectors.conj().T @ vectors - np.eye(len(values))))
    converged = bool(len(values) == count and all(r <= residual_limit for r in residuals)
                     and orthogonality <= 1e-7)
    dense = method == "dense-lapack"
    return {
        "status": "ok" if converged else "inconclusive",
        "method": "retained-local-" + method,
        "local_dimension": cluster.local_dimension, "supercell_shape": list(cluster.shape),
        "site_count": cluster.site_count, "hilbert_dimension": cluster.dimension,
        "sector": {"basis_kind": "full", "sz_total": None, "momentum": None,
                   "sector_dimension": cluster.dimension, "hilbert_dimension": cluster.dimension},
        "eigenvalues": [float(v) for v in values], "residual_norms": residuals,
        "energy_per_site": float(values[0]) / cluster.site_count if len(values) else None,
        "converged": converged, "eigenvector_orthogonality_error": orthogonality,
        "numerical_issue": numerical_issue,
        "matrix_vector_products": products, "dense_hamiltonian_allocated": dense,
        "sector_dense_diagonalized": dense, "estimated_workspace_bytes": cluster.estimated_workspace_bytes,
        "onsite_term_count": cluster.onsite_term_count, "pair_term_count": cluster.pair_term_count,
        "term_mapping": cluster.term_mapping, "boundary": "periodic",
        "site_order": "cell-major (x,y,z), then basis-site; first site is the most significant tensor factor",
        "observables": _observables(cluster, values, vectors, converged, residuals) if cluster.observables else None,
        "limitations": [
            "Full finite periodic retained Hilbert space; no thermodynamic-limit claim.",
            "No spin, conserved charge, or physical moment inferred from the local dimension.",
            "Degenerate ground-state observables refer to one returned pure state, not an ensemble.",
            "Only equal local dimensions and complete one-site/two-site operators are connected."]}
