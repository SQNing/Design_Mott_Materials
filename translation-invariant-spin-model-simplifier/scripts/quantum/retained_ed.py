"""Finite periodic ED of complete onsite and two-site local operators.

The local basis is exactly the retained-state basis in the canonical model.
No spin representation, conserved charge, or physical moment is inferred from
its dimension. Larger clusters use tensor contractions, never a dense global
Hamiltonian. The research entrypoint supplies a symmetry-validated model.
"""
from dataclasses import dataclass, replace
import math

import numpy as np
from scipy.sparse.linalg import ArpackError, LinearOperator

from quantum.ed_solver import _DENSE_SECTOR_LIMIT, _lowest_eigenpairs,requested_levels,dense_requested
from research.contracts import json_safe
from quantum.retained_operators import (compile_retained_operators, retained_layout,
                                        integer as _integer, positive as _positive)
from common.physical_observables import PHYSICAL_NAMES, prepare_physical_measurement, measure_state_vector
from quantum.eigenstate_analysis import (analysis_options, analysis_workspace, analyze_eigenstates,
                                         analysis_output_workspace, physical_output_workspace)
from quantum.eigenstate_operators import retained_state_operators, retained_charge_workspace


_OBSERVABLES = {"gaps", "entanglement", "local_density_matrices"} | PHYSICAL_NAMES
_SETTINGS = {
    "supercell_shape", "max_dimension", "quantum_method", "method", "backend",
    "spin", "spin_length", "sz_total", "momentum", "compare_sectors", "boundary",
    "eigenvalues", "eigenvalues_only", "tolerance", "maxiter", "seed", "max_memory_mb", "observables",
    "entanglement_cut", "observable_momenta", "observable_components",
    "dynamics", "eigenstate_analysis",
    "charge_sectors", "symmetry_sector", "eigenstate_transitions",
}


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
    physical_plan: dict | None
    dynamics_plan: dict | None
    analysis_options: dict | None = None
    analysis_operators: list | None = None


def prepare_retained_ed(model, request):
    """Validate the whole model/request before allocating any Hilbert vectors.

    Canonical terms occur once per primitive cell; their directed reading fixes
    the order of the local tensor factors. Finite-periodic image multiplicities
    are preserved. A pair collapsing onto one Hilbert factor is rejected.
    """
    if request.get("charge_sectors") is not None or request.get("symmetry_sector") is not None or request.get("eigenstate_transitions") is not None:
        from quantum.product_sectors import prepare_product_ed
        return prepare_product_ed(model,request)
    if model.get("schema_version") != "canonical-hamiltonian/v1":
        raise ValueError("retained-local ED requires a validated canonical Hamiltonian")
    unknown = set(request) - _SETTINGS
    if unknown:
        raise ValueError("unsupported retained-local ED settings: " + ",".join(sorted(unknown)))
    if request.get("boundary", "periodic") != "periodic":
        raise ValueError("retained-local ED boundary unsupported: only periodic is connected")
    if request.get("backend", "python") not in {"python", "auto"}:
        raise ValueError("retained-local ED requires the Python backend")
    d, shape, basis_count, site_count = retained_layout(model, request.get("supercell_shape"))
    memory = _positive(request.get("max_memory_mb",512),"max_memory_mb")*1024**2
    if site_count > math.log(memory/8)/math.log(d):
        raise ValueError("retained-local ED minimum vector workspace exceeds max_memory_mb before dimension allocation")
    dimension = d ** site_count
    limit = request.get("max_dimension")
    if limit is not None and dimension > _integer(limit,"max_dimension",1):
        raise ValueError("retained-local Hilbert space exceeds the user's max_dimension")
    method = str(request.get("quantum_method", request.get("method", "ed"))).lower().strip()
    if method not in {"ed", "exact_diagonalization", "lanczos", "arnoldi"}:
        raise ValueError("retained-local ED method unsupported: " + method)
    if any(request.get(key) is not None for key in ("spin", "spin_length", "sz_total", "momentum")) or request.get("compare_sectors"):
        raise ValueError("retained-local ED sector unsupported: no spin or conserved-charge "
                         "representation is inferred from the local dimension")
    count = requested_levels(request.get("eigenvalues",2),dimension)
    values_only = request.get("eigenvalues_only",False)
    if not isinstance(values_only,bool):
        raise ValueError("eigenvalues_only must be boolean")
    analysis = analysis_options(request, retained=True)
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
    if values_only and (analysis is not None or set(requested)-{"gaps"} or request.get("dynamics")):
        raise ValueError("eigenvalues_only cannot request eigenstate analysis, state observables or dynamics")
    cut = []
    if "entanglement" in requested:
        raw_cut = request.get("entanglement_cut", list(range(site_count // 2)))
        if not isinstance(raw_cut, (list, tuple)):
            raise ValueError("entanglement_cut must be a list of site indices")
        cut = [_integer(n, "entanglement_cut site") for n in raw_cut]
        if not cut or len(cut) >= site_count or len(set(cut)) != len(cut) or max(cut) >= site_count:
            raise ValueError("entanglement_cut must be a nonempty proper subset of sites")
    ncv = min(dimension, max(2 * count + 1, 20))
    dense = dense_requested(dimension,count)
    estimated = (8*16*dimension**2+16*dimension*(12+(0 if values_only else 2*count))
                 if dense else 16*dimension*(3*ncv+(0 if values_only else 2*count)+12))
    if analysis is not None:
        estimated += analysis_workspace(dimension, count)
        operator_count = len(analysis["charges"]) + len(analysis["permutations"]) + sum(v > 1 for v in shape)
        estimated += analysis_output_workspace(count, operator_count, site_count, d, requested)
        estimated += retained_charge_workspace(model, analysis, site_count, d, basis_count)
        estimated += operator_count * (512 * site_count + 8192)
    if estimated > memory:
        raise ValueError("retained-local ED workspace exceeds max_memory_mb before allocation")

    operators = compile_retained_operators(model, shape, max_memory_mb=memory / 1024 ** 2)
    estimated += operators.estimated_operator_bytes
    if analysis is not None:
        # Diagnostic support decomposition/permutation/commutator temporaries.
        expanded_matrix_bytes = sum(matrix.nbytes for _, matrix in operators.terms)
        estimated += 8 * (operators.estimated_operator_bytes + expanded_matrix_bytes) + 256 * site_count * d * d
    if estimated > memory:
        raise ValueError("retained-local ED operator workspace exceeds max_memory_mb before allocation")
    physical = prepare_physical_measurement(model, {**request, "max_memory_mb": (memory - estimated) / 1024 ** 2})
    if physical:
        estimated += physical["estimated_workspace_bytes"]
        if analysis is not None:
            estimated += (count + 1) * physical_output_workspace(physical)
        if estimated > memory:
            raise ValueError("retained-local ED per-eigenstate physical output workspace exceeds max_memory_mb")
    from quantum.dynamical_response import prepare_dynamics
    dynamics = prepare_dynamics(model, request, backend="ed", dimension=dimension,
                               remaining_memory_mb=(memory - estimated) / 1024**2)
    if dynamics:
        estimated += dynamics["estimated_workspace_bytes"]
    cluster = RetainedCluster(d, shape, basis_count, site_count, dimension, operators.terms,
                           operators.term_mapping, operators.onsite_term_count,
                           operators.pair_term_count, estimated, list(requested), cut, physical, dynamics,
                           analysis)
    if analysis is not None:
        cluster.analysis_operators = retained_state_operators(model, cluster, analysis)
    return cluster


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
    if request.get("charge_sectors") is not None or request.get("symmetry_sector") is not None or request.get("eigenstate_transitions") is not None:
        from quantum.product_sectors import solve_product_ed
        return solve_product_ed(model,request)
    cluster = prepare_retained_ed(model, request)
    operator = LocalHamiltonian(cluster)
    count = requested_levels(request.get("eigenvalues",2),cluster.dimension)
    values_only = request.get("eigenvalues_only",False)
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
        vectors = np.zeros((cluster.dimension,0),complex) if values_only else np.eye(cluster.dimension,count,dtype=complex)
        method, products = "scalar-identity", 0
    else:
        try:
            values, vectors, method, products = _lowest_eigenpairs(
                operator, count, tolerance, int(request.get("maxiter", 1000)), int(request.get("seed", 0)),
                eigenvalues_only=values_only)
            if method == "arpack-lanczos":
                # This route uses complex operators: scipy.eigsh delegates to Arnoldi.
                method = "arpack-arnoldi"
        except ArpackError as exc:
            values, vectors = np.zeros(0), np.zeros((cluster.dimension, 0), dtype=complex)
            method, products, numerical_issue = "arpack-breakdown", None, str(exc)
        if not values_only and method != "dense-lapack" and len(values):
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
    analysis = None
    if cluster.analysis_options is not None:
        vectors, analysis = analyze_eigenstates(operator, values, vectors, cluster.analysis_operators,
            cluster.analysis_options, scope="full_cluster",
            complete_ordered_spectrum=(method == "dense-lapack" or len(values) == cluster.dimension))
    residuals = [] if values_only else [float(np.linalg.norm(operator @ vectors[:, k] - value * vectors[:, k]))
                                       for k, value in enumerate(values)]
    if products is not None and not values_only:
        products += len(values)
    scale = max(1., float(np.max(np.abs(values)))) if len(values) else 1.
    residual_limit = max(1e-8, 10 * tolerance * scale)
    orthogonality = 0. if values_only else float(np.linalg.norm(vectors.conj().T @ vectors - np.eye(len(values))))
    converged = bool(len(values) == count and all(r <= residual_limit for r in residuals)
                     and orthogonality <= 1e-7)
    if analysis is not None:
        state_cluster = replace(cluster, observables=[name for name in cluster.observables if name != "gaps"])
        for index, record in enumerate(analysis["states"]):
            state_properties = _observables(state_cluster, values[index:index + 1], vectors[:, index:index + 1],
                                            converged, residuals[index:index + 1])["static"]
            for key in ("local_density_matrices", "entanglement"):
                if key in state_properties:
                    state_properties[key]["definition"] = state_properties[key]["definition"].replace(
                        "returned lowest eigenvector", "eigenvector at state index " + str(index))
            record["properties"] = state_properties
            if cluster.physical_plan:
                physical = measure_state_vector(cluster.physical_plan, vectors[:, index])
                physical["state"] = "eigenvector at state index " + str(index)
                record["physical_observables"] = physical
    dense = method == "dense-lapack"
    observables = _observables(cluster, values, vectors, converged, residuals) if cluster.observables or cluster.dynamics_plan else None
    dynamics = None
    if cluster.dynamics_plan and vectors.shape[1]:
        from quantum.dynamical_response import ed_dynamical_response
        dynamics = ed_dynamical_response(cluster.dynamics_plan, operator, vectors[:, 0], float(values[0]), converged)
        observables["dynamic"] = {"response": dynamics}
    elif cluster.dynamics_plan:
        dynamics = {"status": "inconclusive", "reason": "no converged ground eigenvector available"}
        observables["dynamic"] = {"response": dynamics}
    return {
        "status": "ok" if converged and (dynamics is None or dynamics["status"] == "ok") else "inconclusive",
        "method": "retained-local-" + method,
        "local_dimension": cluster.local_dimension, "supercell_shape": list(cluster.shape),
        "site_count": cluster.site_count, "hilbert_dimension": cluster.dimension,
        "sector": {"basis_kind": "full", "sz_total": None, "momentum": None,
                   "sector_dimension": cluster.dimension, "hilbert_dimension": cluster.dimension},
        "eigenvalues": [float(v) for v in values], "residual_norms": None if values_only else residuals,
        "spectrum_complete": bool(converged and len(values)==cluster.dimension),
        "spectrum_scope": "full_hilbert_space", "eigenvectors_computed": not values_only,
        "energy_per_site": float(values[0]) / cluster.site_count if len(values) else None,
        "converged": converged, "eigenvector_orthogonality_error": None if values_only else orthogonality,
        "numerical_issue": numerical_issue,
        "matrix_vector_products": products, "dense_hamiltonian_allocated": dense,
        "sector_dense_diagonalized": dense, "estimated_workspace_bytes": cluster.estimated_workspace_bytes,
        "onsite_term_count": cluster.onsite_term_count, "pair_term_count": cluster.pair_term_count,
        "term_mapping": cluster.term_mapping, "boundary": "periodic",
        "site_order": "cell-major (x,y,z), then basis-site; first site is the most significant tensor factor",
        "observables": observables,
        "eigenstate_analysis": analysis,
        "physical_observables": measure_state_vector(cluster.physical_plan, vectors[:, 0]) if vectors.shape[1] else None,
        "limitations": [
            "Full finite periodic retained Hilbert space; no thermodynamic-limit claim.",
            "No spin, conserved charge, or physical moment inferred from the local dimension.",
            "Degenerate ground-state observables refer to one returned pure state, not an ensemble.",
            "Only equal local dimensions and complete one-site/two-site operators are connected."]}
