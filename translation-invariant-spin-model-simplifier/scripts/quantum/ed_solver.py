"""Sector-aware sparse exact diagonalization for finite spin clusters.

Replaces the legacy full-basis matrix-free ARPACK path. The Hamiltonian is
assembled as a sparse matrix in the requested symmetry sector (total Sz,
translation momentum, both, or neither) and the lowest eigenpairs are computed
with ARPACK (or a dense eigensolver for small sector dimensions).

Result schema keeps the legacy fields (``eigenvalues``, ``residual_norms``,
``hilbert_dimension``, ``energy_per_site``, ``converged``,
``dense_hamiltonian_allocated``) and adds a ``sector`` block plus an optional
``observables`` block (schema ``observables/v1``) and ``compare_sectors``.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse
import scipy.sparse.linalg

from quantum.ed_sectors import (enumerate_states, momentum_phases, momentum_sector,
                                spin_digit_data, state_powers, translation_group,
                                trivial_sector,basis_dimension,spin_dimension,basis_workspace_bytes)

# Ladder basis change: S^x = (S+ + S-)/2, S^y = (S+ - S-)/(2i), S^z diagonal.
# Rows (x, y, z), columns (+, -, z).
_LADDER_TRANSFORM = np.array([[0.5, 0.5, 0.0],
                              [-0.5j, 0.5j, 0.0],
                              [0.0, 0.0, 1.0]], dtype=complex)
# (digit_delta_a, digit_delta_b, delta_sz) for ladder term types (+,-,z).
_TERM_DELTA = {"+": (1, 1), "-": (-1, -1), "z": (0, 0)}
_DENSE_SECTOR_LIMIT = 1024
_TRIPLET_FLUSH = 8_000_000


def _grouped_bonds(system):
    """Sum pair matrices per unordered site pair, as the legacy solver did."""
    grouped = {}
    for source, target, matrix in zip(system.source, system.target, system.matrices):
        source, target = int(source), int(target)
        if source == target:
            raise ValueError("quantum periodic images collapse onto one site; enlarge the supercell")
        if source > target:
            source, target, matrix = target, source, matrix.T
        grouped[(source, target)] = grouped.get((source, target), np.zeros((3, 3))) + matrix
    return grouped


def _ladder_decomposition(matrix):
    """Pair matrix M_ab S^a_i S^b_j -> ladder coefficients K_ab O^a_i O^b_j."""
    K = _LADDER_TRANSFORM.T @ np.asarray(matrix, dtype=complex) @ _LADDER_TRANSFORM
    labels = ("+", "-", "z")
    terms = {}
    for a, la in enumerate(labels):
        for b, lb in enumerate(labels):
            coefficient = K[a, b]
            if coefficient != 0:
                terms[la + lb] = coefficient
    return terms


def _check_u1_conservation(grouped):
    """Total Sz is conserved iff every grouped bond is of XXZ+DM_z form."""
    for (i, j), matrix in grouped.items():
        K = _LADDER_TRANSFORM.T @ np.asarray(matrix, dtype=complex) @ _LADDER_TRANSFORM
        off = [K[a, b] for a in range(3) for b in range(3)
               if (a, b) not in {(0, 1), (1, 0), (2, 2)}]
        scale = max(float(np.linalg.norm(K)), np.finfo(float).tiny)
        if float(np.linalg.norm(off)) / scale > 1e-10:
            raise ValueError(
                "sz_total sector requested but bond %s does not conserve total Sz "
                "(requires Jxx==Jyy, Jxy==-Jyx and zero xz/yz components); "
                "rerun without sz_total (momentum-only or full basis)" % ((i, j),))


class _SectorHamiltonianBuilder:
    """Chunked sparse assembly of H_k = C H C† in the sector basis."""

    def __init__(self, states, codes, sector, bond_terms, tables, powers):
        self.states, self.codes, self.sector = states, codes, sector
        self.bond_terms, self.tables, self.powers = bond_terms, tables, powers
        self.dimension = sector["dimension"]
        self._rows, self._cols, self._data = [], [], []
        self._buffered = 0
        self._flushed = []

    def _emit(self, rows, cols, data):
        self._rows.append(rows)
        self._cols.append(cols)
        self._data.append(data)
        self._buffered += len(data)
        if self._buffered >= _TRIPLET_FLUSH:
            self._flush()

    def _flush(self):
        if not self._buffered:
            return
        rows = np.concatenate(self._rows)
        cols = np.concatenate(self._cols)
        data = np.concatenate(self._data)
        order = np.lexsort((cols, rows))
        rows, cols, data = rows[order], cols[order], data[order]
        bounds = np.flatnonzero(np.diff(rows.astype(np.int64) * self.dimension + cols)) + 1
        starts = np.concatenate(([0], bounds))
        reduced = np.add.reduceat(data, starts)
        self._flushed.append(scipy.sparse.csr_array(
            (reduced, (rows[starts], cols[starts])),
            shape=(self.dimension, self.dimension)))
        self._rows, self._cols, self._data = [], [], []
        self._buffered = 0

    def build(self, chunk_size=100000):
        states, codes = self.states, self.codes
        sector, tables, powers = self.sector, self.tables, self.powers
        rep_of, coeff = sector["rep_of"], sector["coeff"]
        diagonal = np.zeros(len(states), dtype=complex)
        flips = []  # (i, j, delta_code, coefficient, amp_a_table, amp_b_table, da, db)
        for (i, j), terms in self.bond_terms:
            for label, coefficient in terms.items():
                da, db = _TERM_DELTA[label[0]][0], _TERM_DELTA[label[1]][0]
                if label == "zz":
                    diagonal += coefficient * tables["z"][states[:, i]] * tables["z"][states[:, j]]
                else:
                    flips.append((i, j, coefficient, label[0], label[1], da, db))
        for start in range(0, len(states), chunk_size):
            stop = min(start + chunk_size, len(states))
            X = states[start:stop].astype(np.int64)
            chunk_codes = codes[start:stop]
            chunk_index = np.arange(start, stop)
            cols = rep_of[chunk_index]
            active = cols >= 0  # states of momentum-incompatible orbits carry no weight
            self._emit(cols[active].astype(np.int64), cols[active].astype(np.int64),
                       (diagonal[start:stop][active] * np.abs(coeff[chunk_index][active]) ** 2))
            for i, j, coefficient, la, lb, da, db in flips:
                da_d, db_d = _TERM_DELTA[la][0], _TERM_DELTA[lb][0]
                valid = ((X[:, i] + da_d >= 0) & (X[:, i] + da_d < len(tables[la])) &
                         (X[:, j] + db_d >= 0) & (X[:, j] + db_d < len(tables[lb])))
                index = chunk_index[np.flatnonzero(valid)]
                if not len(index):
                    continue
                amp = (coefficient * tables[la][states[index, i]] *
                       tables[lb][states[index, j]])
                vcodes = codes[index] + da_d * powers[i] + db_d * powers[j]
                pos = np.searchsorted(codes, vcodes)
                pos = np.minimum(pos, len(codes) - 1)
                found = codes[pos] == vcodes
                index, pos, amp = index[found], pos[found], amp[found]
                rows = rep_of[pos]
                good = (rows >= 0) & (rep_of[index] >= 0)
                if not np.any(good):
                    continue
                rows, index, pos, amp = rows[good], index[good], pos[good], amp[good]
                data = amp * np.conj(coeff[pos]) * coeff[index]
                self._emit(rows.astype(np.int64), rep_of[index].astype(np.int64), data)
        self._flush()
        result = self._flushed[0]
        for block in self._flushed[1:]:
            result = result + block
        result.sum_duplicates()
        return result.tocsr()


def _assemble_sector(system, spin, sz_total, momentum, max_memory_mb, chunk_size=100000):
    """Build (H, states, sector) for one (sz_total, momentum) sector."""
    grouped = _grouped_bonds(system)
    if sz_total is not None:
        _check_u1_conservation(grouped)
    memory = float(max_memory_mb)*1024**2
    if not np.isfinite(memory) or memory <= 0:
        raise ValueError("max_memory_mb must be finite and positive")
    base_dimension,basis_workspace = basis_workspace_bytes(system.site_count,spin,sz_total,
        momentum=momentum is not None,shape=system.shape,chunk_size=chunk_size,max_memory_bytes=memory)
    if basis_workspace > memory:
        raise ValueError("ED selected-sector basis workspace exceeds max_memory_mb before enumeration")
    d, m, up, down = spin_digit_data(spin)
    states, codes = enumerate_states(system.site_count, spin, sz_total)
    powers = state_powers(system.site_count, d)
    if momentum is None:
        sector = trivial_sector(states)
        group_order = 1
    else:
        coords, perms = translation_group(system.shape, system.basis_count)
        phases = momentum_phases(coords, system.shape, momentum)
        sector = momentum_sector(states, codes, perms, phases,chunk_size=chunk_size,local_dim=d)
        group_order = len(perms)
    bond_terms = [((i, j), _ladder_decomposition(matrix))
                  for (i, j), matrix in sorted(grouped.items())]
    off_diagonal = sum(len([t for t in terms if t != "zz"]) for _b, terms in bond_terms)
    nnz_bound = len(states) * (1 + off_diagonal)
    estimated_bytes = int(basis_workspace+nnz_bound * 24 + sector["dimension"] * 16 * 40)
    if estimated_bytes > float(max_memory_mb) * 1024 ** 2:
        raise ValueError(
            "estimated sparse assembly workspace (%d bytes) exceeds max_memory_mb; "
            "reduce the cluster or raise the memory budget" % estimated_bytes)
    tables = {"+": up, "-": down, "z": m}
    builder = _SectorHamiltonianBuilder(states, codes, sector, bond_terms, tables, powers)
    hamiltonian = builder.build(chunk_size=chunk_size)
    return hamiltonian, states, codes, sector, group_order, estimated_bytes


def requested_levels(value,dimension=None):
    """None/'all' explicitly requests the full represented spectrum."""
    if value is None or value == "all":
        return dimension
    if isinstance(value,bool) or int(value) != value or int(value) < 1:
        raise ValueError("eigenvalues must be a positive integer or 'all'")
    return int(value) if dimension is None else min(int(value),dimension)


def dense_requested(dimension,count):
    # ARPACK's k < D-2 rule is an algorithm restriction, not a full-spectrum
    # feature restriction. The caller budgets dense LAPACK before this switch.
    return dimension <= _DENSE_SECTOR_LIMIT or count >= dimension-2


def _lowest_eigenpairs(hamiltonian, count, tolerance, maxiter, seed,*,eigenvalues_only=False):
    dimension = hamiltonian.shape[0]
    if count < 1:
        raise ValueError("eigenvalues must request at least one level")
    if dense_requested(dimension,count):
        dense = hamiltonian.toarray()
        result = scipy.linalg.eigh(dense,subset_by_index=[0,min(count,dimension)-1],
                                   eigvals_only=eigenvalues_only)
        values,vectors = (result,np.zeros((dimension,0),complex)) if eigenvalues_only else result
        return values, vectors, "dense-lapack", 0
    products = 0

    def matvec(vector):
        nonlocal products
        products += 1
        return hamiltonian @ vector

    operator = scipy.sparse.linalg.LinearOperator(
        hamiltonian.shape, matvec=matvec, dtype=hamiltonian.dtype)
    rng = np.random.default_rng(int(seed))
    ncv = min(dimension, max(2 * count + 1, 20))
    try:
        result = scipy.sparse.linalg.eigsh(
            operator, k=count, which="SA", v0=rng.normal(size=dimension),
            ncv=ncv, tol=tolerance, maxiter=maxiter,return_eigenvectors=not eigenvalues_only)
        values,vectors = (result,np.zeros((dimension,0),complex)) if eigenvalues_only else result
    except scipy.sparse.linalg.ArpackNoConvergence as error:
        if error.eigenvalues is None or not len(error.eigenvalues):
            return np.zeros(0), np.zeros((dimension, 0)), "arpack-lanczos", products
        order = np.argsort(error.eigenvalues)
        vectors = np.zeros((dimension,0),complex) if eigenvalues_only else np.asarray(error.eigenvectors)[:,order]
        return (np.asarray(error.eigenvalues)[order],vectors,"arpack-lanczos",products)
    order = np.argsort(values)
    return values[order], vectors if eigenvalues_only else vectors[:,order], "arpack-lanczos", products


def _sector_result(system, spin, sz_total, momentum, count, request):
    from quantum.eigenstate_analysis import (analysis_options, analysis_workspace, analyze_eigenstates,
                                            analysis_output_workspace, EXACT_CHECK_LIMIT)
    from quantum.eigenstate_operators import spin_state_operators
    options = analysis_options(request, retained=False)
    values_only = request.get("eigenvalues_only",False)
    if not isinstance(values_only,bool):
        raise ValueError("eigenvalues_only must be boolean")
    if values_only and (options is not None or request.get("dynamics") or
                        set(request.get("observables") or [])-{"gaps","level_statistics"}):
        raise ValueError("eigenvalues_only cannot request eigenstate analysis or state observables")
    tolerance = float(request.get("tolerance", 1e-10))
    maxiter = int(request.get("maxiter", 1000))
    seed = int(request.get("seed", 0))
    max_memory_mb = float(request.get("max_memory_mb", 512))
    limit = request.get("max_dimension")
    if limit is not None and (isinstance(limit,bool) or int(limit) != limit or int(limit) < 1):
        raise ValueError("max_dimension must be a positive integer or None")
    hamiltonian, states, codes, sector, group_order, estimated = _assemble_sector(
        system, spin, sz_total, momentum, max_memory_mb,
        chunk_size=int(request.get("assembly_chunk_size", 100000)))
    if request.get("symmetry_sector") is not None:
        from quantum.discrete_sectors import refine_spin_sector
        remaining=max_memory_mb-estimated/1024**2
        hamiltonian,sector,extra=refine_spin_sector(hamiltonian,states,codes,sector,
            system,spin,request["symmetry_sector"],remaining)
        estimated+=extra
    dimension = sector["dimension"]
    if dimension == 0:
        raise ValueError("selected symmetry sector is empty")
    count = requested_levels(count,dimension)
    if limit is not None and dimension > int(limit):
        raise ValueError("selected sector exceeds the user's max_dimension")
    if dense_requested(dimension,count):
        estimated += 6 * 16 * dimension ** 2
    else:
        estimated += 16 * dimension * 4 * min(count, dimension)
    kinds = request.get("observables") or []
    q_count = len(request.get("q_points") or system.cells)
    estimated += 128*count  # energy/residual lists and serialized scalar output
    if kinds:
        estimated += analysis_output_workspace(1,0,system.site_count,int(round(2*spin+1)),kinds,q_count)
        if set(kinds) & {"correlations","structure_factor"}:
            estimated += 40*len(states)*system.site_count+64*len(states)
        if "structure_factor" in kinds:
            estimated += 48*q_count*system.site_count
        if "entanglement" in kinds:
            d = spin_dimension(spin)
            if system.site_count*np.log(d) > np.log(max_memory_mb*1024**2/96):
                raise ValueError("ED eigenstate entanglement workspace exceeds max_memory_mb")
            estimated += 96*d**system.site_count
    if options is not None:
        # Operators work in the enumerated Sz basis; never expand to d**N.
        estimated += analysis_workspace(dimension, min(count, dimension))
        columns = dimension if dimension <= EXACT_CHECK_LIMIT else min(count, dimension)
        estimated += 16 * len(states) * (4 * columns + 2 * system.site_count + 20)
        kinds = request.get("observables") or []
        q_count = len(request.get("q_points") or system.cells)
        estimated += analysis_output_workspace(min(count, dimension), 5, system.site_count,
                                               int(round(2 * spin + 1)), kinds, q_count)
    if estimated > max_memory_mb * 1024 ** 2:
        raise ValueError("ED eigenstate analysis/eigenvector workspace exceeds max_memory_mb")
    values, vectors, method, products = _lowest_eigenpairs(
        hamiltonian, min(count, dimension), tolerance, maxiter, seed,eigenvalues_only=values_only)
    analysis = None
    # Complex Arnoldi can return nonorthogonal vectors at degeneracy.
    if not values_only and method != "dense-lapack" and len(values):
        basis, singular, _ = np.linalg.svd(vectors, full_matrices=False)
        basis = basis[:, :np.count_nonzero(singular > singular[0] * 1e-12)]
        projected = basis.conj().T @ (hamiltonian @ basis)
        values, rotation = np.linalg.eigh((projected + projected.conj().T) / 2)
        vectors = basis @ rotation
        products += basis.shape[1]
    if options is not None:
        operators = spin_state_operators({"states": states, "codes": codes, "sector": sector},
                                         system, spin, options)
        vectors, analysis = analyze_eigenstates(hamiltonian, values, vectors, operators, options,
            scope="full_cluster" if sz_total is None and momentum is None and request.get("symmetry_sector") is None else "selected_invariant_sector",
            complete_ordered_spectrum=(method == "dense-lapack" or len(values) == dimension))
    residuals = [float(np.linalg.norm(hamiltonian @ vectors[:, k] - values[k] * vectors[:, k]))
                 for k in range(vectors.shape[1])]
    residual_limit = max(1e-8, 10 * tolerance * max(1.0, float(np.max(np.abs(values)))
                                                    if len(values) else 1.0))
    orthogonality = float(np.linalg.norm(
        vectors.conj().T @ vectors - np.eye(vectors.shape[1]))) if vectors.shape[1] else 0.0
    converged = (len(values) == min(count, dimension) and
                 all(value <= residual_limit for value in residuals) and orthogonality <= 1e-7)
    return {"hamiltonian": hamiltonian, "states": states, "codes": codes, "sector": sector,
            "eigenvalues": values, "eigenvectors": vectors, "residuals": None if values_only else residuals,
            "converged": converged, "method": method,
            "matrix_vector_products": products, "orthogonality": None if values_only else orthogonality,
            "group_order": group_order, "estimated_bytes": estimated,
            "eigenstate_analysis": analysis,
            "sz_basis_dimension": len(states)}


def _public_sector_block(result, sz_total, momentum, site_count, local_dim):
    sector = result["sector"]
    parts = []
    if sz_total is not None:
        parts.append("sz")
    if momentum is not None:
        parts.append("momentum")
    if sector.get("symmetry_sector"):
        parts.append("irrep")
    return {"sz_total": sz_total, "momentum": momentum,
            "basis_kind": "+".join(parts) or "full",
            "sector_dimension": sector["dimension"],
            "sz_basis_dimension": result["sz_basis_dimension"],
            "hilbert_dimension": int(local_dim) ** int(site_count),
            "translation_group_order": result["group_order"],
            "translation_orbits": sector["orbits_total"],
            "incompatible_orbits_dropped": sector["orbits_total"] - sector["dimension"],
            **({"symmetry_sector":sector["symmetry_sector"]} if sector.get("symmetry_sector") else {})}


def _attach_eigenstate_properties(outcome, system, spin, request):
    from quantum.ed_observables import compute_observables
    analysis = outcome["eigenstate_analysis"]
    if analysis is None:
        return
    kinds = [kind for kind in (request.get("observables") or []) if kind not in {"gaps", "level_statistics"}]
    for index, record in enumerate(analysis["states"]):
        state_result = {**outcome, "eigenvalues": outcome["eigenvalues"][index:index + 1],
                        "eigenvectors": outcome["eigenvectors"][:, index:index + 1],
                        "residuals": outcome["residuals"][index:index + 1]}
        props = compute_observables(state_result, system, spin, {**request, "observables": kinds})["static"]
        if "entanglement" in props:
            props["entanglement"]["definition"] = "bipartite von Neumann entropy of eigenvector at state index " + str(index)
        record["properties"] = props


def solve_quantum_low_energy(system, request):
    """Finite-cluster ED with optional Sz/momentum sectors and observables."""
    extra=request.get("symmetry_sector")
    from quantum.mixed_symmetry import requires_general_action
    if request.get("charge_sectors") is not None or request.get('eigenstate_transitions') is not None or requires_general_action(extra) or (isinstance(extra,dict) and extra.get("characters") is None):
        from quantum.product_sectors import solve_spin_irrep_ed
        return solve_spin_irrep_ed(system,request)
    from quantum.ed_observables import compute_observables
    spin = float(request["spin"])
    d = spin_dimension(spin)
    count = requested_levels(request.get("eigenvalues",2))
    from quantum.eigenstate_analysis import analysis_options, analysis_output_workspace
    options = analysis_options(request, retained=False)
    comparison_specs = request.get("compare_sectors", []) or []
    comparison_reserve = 0
    total_memory = float(request.get("max_memory_mb", 512)) * 1024 ** 2
    primary_request = request
    if comparison_specs:
        counts = [requested_levels(count,basis_dimension(system.site_count,spin,s.get("sz_total")))
                  for s in comparison_specs]
        comparison_reserve = sum(128*k for k in counts)
        if options is not None:
            comparison_reserve += sum(analysis_output_workspace(k,5,system.site_count,d,
                request.get("observables") or [],len(request.get("q_points") or system.cells)) for k in counts)
        if comparison_reserve >= total_memory:
            raise ValueError("ED comparison eigenstate output workspace exceeds max_memory_mb")
        primary_request = {**request, "max_memory_mb": (total_memory - comparison_reserve) / 1024 ** 2}
    sz_total = request.get("sz_total")
    momentum = request.get("momentum")
    if momentum is not None:
        momentum = [int(round(float(v))) for v in momentum]
        if len(momentum) != 3:
            raise ValueError("momentum must be three integers n_i with k = 2*pi*n_i/L_i")
    primary = _sector_result(system, spin, sz_total, momentum, count, primary_request)
    _attach_eigenstate_properties(primary, system, spin, request)
    values = primary["eigenvalues"]
    converged = primary["converged"]
    sector_block = _public_sector_block(primary, sz_total, momentum,
                                        system.site_count, d)
    compare = []
    comparison_request = request
    persistent = 0
    estimated_peak = primary["estimated_bytes"] + comparison_reserve
    if comparison_specs:
        h = primary["hamiltonian"]
        arrays = [primary[key] for key in ("states", "codes", "eigenvalues", "eigenvectors")]
        arrays += [value for value in primary["sector"].values() if isinstance(value, np.ndarray)]
        arrays += [h.data, h.indices, h.indptr]
        # Count aliases conservatively. The primary basis and vectors stay alive
        # throughout comparisons, as do all previously produced report objects.
        persistent = 8192 + sum(array.nbytes for array in arrays)
        if options is not None:
            persistent += analysis_output_workspace(len(primary["eigenvalues"]), 5, system.site_count,
                d, request.get("observables") or [], len(request.get("q_points") or system.cells))
        remaining = total_memory - comparison_reserve - persistent
        if remaining <= 0:
            raise ValueError("ED comparison eigenstate workspace exceeds max_memory_mb")
        comparison_request = {**request, "max_memory_mb": remaining / 1024 ** 2}
    for extra in comparison_specs:
        extra_sz = extra.get("sz_total")
        extra_k = extra.get("momentum")
        if extra_k is not None:
            extra_k = [int(round(float(v))) for v in extra_k]
        outcome = _sector_result(system, spin, extra_sz, extra_k, count,
            {**comparison_request,"symmetry_sector":extra.get("symmetry_sector",request.get("symmetry_sector"))})
        estimated_peak = max(estimated_peak, outcome["estimated_bytes"] + persistent + comparison_reserve)
        _attach_eigenstate_properties(outcome, system, spin,
                                     {**request, "sz_total": extra_sz, "momentum": extra_k})
        converged = converged and outcome["converged"]
        compare.append({"sector": _public_sector_block(outcome, extra_sz, extra_k,
                                                       system.site_count, d),
                        "eigenvalues": [float(v) for v in outcome["eigenvalues"]],
                        "residual_norms": outcome["residuals"],
                        "eigenstate_analysis": outcome["eigenstate_analysis"],
                        "spectrum_complete": bool(outcome["converged"] and len(outcome["eigenvalues"])==outcome["sector"]["dimension"]),
                        "spectrum_scope": "full_hilbert_space" if extra_sz is None and extra_k is None and extra.get("symmetry_sector",request.get("symmetry_sector")) is None else "selected_sector",
                        "eigenvectors_computed": not request.get("eigenvalues_only",False),
                        "method": outcome["method"],
                        "dense_hamiltonian_allocated": outcome["method"] == "dense-lapack",
                        "converged": bool(outcome["converged"])})
        del outcome  # Do not keep a previous comparison's Hilbert arrays alive.
    observables = None
    requested = request.get("observables") or []
    compare_results = None
    if requested:
        observables = compute_observables(
            primary, system, spin, request,
            compare_sectors=request.get("compare_sectors") or [],
            compare_results=compare)
    analysis = primary["eigenstate_analysis"]
    return {
        "status": "ok" if converged else "inconclusive",
        "method": "sparse-sector-" + primary["method"],
        "spin": spin, "supercell_shape": list(system.shape),
        "site_count": system.site_count,
        "sector": sector_block,
        "hilbert_dimension": sector_block["hilbert_dimension"],
        "eigenvalues": [float(v) for v in values],
        "spectrum_complete": bool(primary["converged"] and len(values)==primary["sector"]["dimension"]),
        "spectrum_scope": "full_hilbert_space" if sz_total is None and momentum is None and request.get("symmetry_sector") is None else "selected_sector",
        "eigenvectors_computed": not request.get("eigenvalues_only",False),
        "residual_norms": primary["residuals"],
        "energy_per_site": float(values[0]) / system.site_count if len(values) else None,
        "converged": bool(converged),
        "matrix_vector_products": primary["matrix_vector_products"],
        "eigenvector_orthogonality_error": primary["orthogonality"],
        "compare_sectors": compare,
        "observables": observables,
        "eigenstate_analysis": analysis,
        # Legacy flag: no dense matrix over the full Hilbert space is ever
        # allocated; small sector matrices are flagged by the method string.
        "dense_hamiltonian_allocated": bool(primary["method"] == "dense-lapack" or
                                             any(c["dense_hamiltonian_allocated"] for c in compare)),
        "sector_dense_diagonalized": bool(primary["method"] == "dense-lapack"),
        "estimated_workspace_bytes": int(estimated_peak),
        "boundary": "periodic", "seed": int(request.get("seed", 0)),
        "limitations": [
            "Exact eigenpairs of the finite periodic cluster in the reported symmetry "
            "sector; no thermodynamic-limit claim.",
            "Momentum labels refer to the supercell translation group "
            "k = 2*pi*n_i/L_i.",
            "Observables are evaluated on the ground state of the primary sector "
            "unless stated otherwise."],
    }
