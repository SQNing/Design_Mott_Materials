"""Operator actions in the actual ED basis, without full-space expansion."""
import itertools
import numpy as np
from common.accurate_sums import local_operator_sum

from quantum.eigenstate_analysis import (StateOperator, translated_sites,
    permutation_conservation, relative_norm, canonical_local_supports, normalized_support_norm)


def retained_charge_workspace(model, options, site_count, d, basis_count):
    """Bound validation copies, anchored terms and support decompositions first."""
    if not options or not options['charges']:
        return 0
    records = (model.get('physical_observables') or {}).get('operators', [])
    estimate = 0
    for record in records:
        components = len(record.get('components', []))
        corrections = len(record.get('bond_corrections', []))
        # restore_complex/deepcopy/list/ndarray representations coexist.
        estimate += 2048 + 256*components*(d*d + corrections*d**4)
        uses = sum(charge['observable_id'] == record.get('observable_id') for charge in options['charges'])
        # physical_local_terms currently parses all components per anchor;
        # canonical support decomposition and norm temporaries are included.
        estimate += uses*(site_count//basis_count)*(8192 + 512*components*(d*d+corrections*d**4))
    return estimate


def _local_action(d, n, terms, vector):
    extra = () if vector.ndim == 1 else (vector.shape[1],)
    tensor = np.asarray(vector).reshape((d,) * n + extra)
    result = np.zeros_like(tensor, dtype=complex)
    for sites, matrix in terms:
        axes = tuple(range(len(sites)))
        moved = np.moveaxis(tensor, sites, axes)
        acted = (matrix @ moved.reshape(matrix.shape[1], -1)).reshape(moved.shape)
        result += np.moveaxis(acted, axes, sites)
    return result.reshape(vector.shape)


def retained_state_operators(model, cluster, options, *, local_action_factory=None,
                             permutation_action_factory=None):
    from common.physical_observables import validate_physical_observables, physical_local_terms
    d, n, shape, basis_count = (cluster.local_dimension, cluster.site_count,
                               cluster.shape, cluster.basis_count)
    result = []
    diagnostic_terms = canonical_local_supports(cluster.terms, d)
    h_norm = normalized_support_norm(diagnostic_terms, d)
    block = validate_physical_observables(model) if options['charges'] else None
    for charge in options["charges"]:
        records = [r for r in (block or {}).get("operators", [])
                   if r["observable_id"] == charge["observable_id"]]
        if {r["site"] for r in records} != set(range(basis_count)):
            raise ValueError("eigenstate charge requires explicit physical operator matrices for every basis site: "
                             + charge["observable_id"])
        local, offsets = {}, {}
        for record in records:
            if charge["component"] not in record["components"]:
                raise ValueError("unknown physical operator component for eigenstate charge: " + charge["component"])
            matrix = np.asarray(record["matrices"][record["components"].index(charge["component"])], complex)
            offsets[record["site"]] = float(np.trace(matrix).real / d)
            local[record["site"]] = matrix - offsets[record["site"]] * np.eye(d)
        terms = [((site,), local[site % basis_count]) for site in range(n)]
        bound = sum(np.linalg.norm(matrix, 2) for _, matrix in terms)
        commutator = []
        for sites, h in diagnostic_terms:
            if len(sites) == 1:
                q = local[sites[0] % basis_count]
            else:
                q = (np.kron(local[sites[0] % basis_count], np.eye(d)) +
                     np.kron(np.eye(d), local[sites[1] % basis_count]))
            commutator.append((sites, h @ q - q @ h))
        error = normalized_support_norm(commutator, d) / max(h_norm * bound, np.finfo(float).tiny)
        conservation = {"status": "conserved" if error <= options["tolerance"] else "not_conserved",
                        "scope": "full_cluster", "method": "canonical-support-full-charge-commutator",
                        "relative_hilbert_schmidt_commutator": error, "tolerance": options["tolerance"]}
        terms = []
        for cell in itertools.product(*(range(length) for length in shape)):
            for record in records:
                component = record["components"].index(charge["component"])
                terms.extend(physical_local_terms(record, cell, shape, basis_count)[component])
        terms, scalar_offset = local_operator_sum(terms, d)
        scalar_offset = scalar_offset.real
        bound = sum(np.linalg.norm(matrix, 2) for _, matrix in terms)
        if any(record.get("bond_corrections") for record in records):
            # The onsite-charge commutator above cannot certify a bond charge.
            # Small complete blocks receive the existing exact commutator check;
            # other cases retain measured values/variances without a false label.
            conservation = {"status": "not_verified", "scope": "full_cluster",
                            "method": "bond-corrected charge requires a complete commutator check"}
        apply,outside=(local_action_factory(terms) if local_action_factory else
            (lambda vector,terms=terms:_local_action(d,n,terms,vector),None))
        result.append(StateOperator(charge["name"], "hermitian", apply, bound, conservation,
            {"definition": "sum over all cluster sites of the supplied local component",
             "observable_id": charge["observable_id"], "component": charge["component"],
             "units": records[0]["units"], "coordinate_frame": records[0]["coordinate_frame"]},
            scalar_offset,outside_norm=outside))
    permutations = []
    for axis, length in enumerate(shape):
        if length > 1:
            permutations.append({"name": "translation_" + "xyz"[axis],
                                 "sites": translated_sites(shape, basis_count, axis),
                                 "period": length, "axis": axis})
    permutations.extend(options["permutations"])
    for entry in permutations:
        sites = entry["sites"]
        if (not isinstance(sites, list) or len(sites) != n or
                any(isinstance(i, bool) or not isinstance(i, int) for i in sites) or
                sorted(sites) != list(range(n))):
            raise ValueError("eigenstate permutation sites must bijectively map all cluster sites")
        inverse = tuple(np.argsort(sites))
        def apply(vector, inverse=inverse):
            extra = () if vector.ndim == 1 else (vector.shape[1],)
            tensor = vector.reshape((d,) * n + extra)
            return tensor.transpose(inverse + tuple(range(n, tensor.ndim))).reshape(vector.shape)
        outside=None
        if permutation_action_factory:
            apply,outside=permutation_action_factory(sites)
        result.append(StateOperator(entry["name"], "unitary", apply, 1.,
            permutation_conservation(diagnostic_terms, sites, d, options["tolerance"], canonical=True),
            {"definition": "tensor factor i moves to sites[i]; no internal rotation or phase",
             "sites": sites, **{key: entry[key] for key in ("period", "axis") if key in entry}},outside_norm=outside))
    return result


def spin_state_operators(primary, system, spin, options):
    from quantum.ed_solver import _grouped_bonds, _LADDER_TRANSFORM
    from quantum.ed_sectors import spin_digit_data, state_powers
    states, codes, sector = primary["states"], primary["codes"], primary["sector"]
    d, m, up, down = spin_digit_data(spin)
    n, size = system.site_count, len(states)
    powers = state_powers(n, d)
    rep, coeff = sector["rep_of"], sector["coeff"]
    valid = rep >= 0
    def lift(vector):
        if vector.ndim == 1:
            return np.where(valid, vector[np.maximum(rep, 0)] * coeff, 0)
        return np.where(valid[:, None], vector[np.maximum(rep, 0)] * coeff[:, None], 0)
    def restrict(vector):
        shape = (sector["dimension"],) + vector.shape[1:]
        result = np.zeros(shape, complex)
        weight = coeff[valid].conj()
        if vector.ndim > 1:
            weight = weight[:, None]
        np.add.at(result, rep[valid], vector[valid] * weight)
        return result
    projections = m[states].sum(axis=1)
    def projected(action):
        def apply(vector):
            return restrict(action(lift(vector)))
        def outside(vector):
            acted=action(lift(vector))
            return float(np.linalg.norm(acted-lift(restrict(acted))))
        return apply,outside
    sz,sz_outside=projected(lambda vector:vector*(projections if vector.ndim==1 else projections[:,None]))
    s2_diagonal = projections ** 2 + n * spin * (spin + 1) - (m[states] ** 2).sum(axis=1)
    def s2_base(lifted):
        diagonal = s2_diagonal if lifted.ndim == 1 else s2_diagonal[:, None]
        acted = diagonal * lifted
        for i in range(n):
            for j in range(i + 1, n):
                for delta, left, right in ((1, up, down), (-1, down, up)):
                    digit_i, digit_j = states[:, i].astype(int), states[:, j].astype(int)
                    indices = np.flatnonzero((digit_i + delta >= 0) & (digit_i + delta < d) &
                                             (digit_j - delta >= 0) & (digit_j - delta < d))
                    destinations = codes[indices] + delta * powers[i] - delta * powers[j]
                    rows = np.searchsorted(codes, destinations)
                    rows = np.minimum(rows, size - 1)
                    found = codes[rows] == destinations
                    indices, rows = indices[found], rows[found]
                    amplitude = left[states[indices, i]] * right[states[indices, j]]
                    if lifted.ndim > 1:
                        amplitude = amplitude[:, None]
                    acted[rows] += amplitude * lifted[indices]
        return acted
    s2,s2_outside=projected(s2_base)
    bonds = _grouped_bonds(system)
    isotropic_error = max((relative_norm(matrix - np.eye(3) * np.trace(matrix) / 3,
                                        np.linalg.norm(matrix)) for matrix in bonds.values()), default=0.)
    su2 = {"status": "conserved" if isotropic_error <= options["tolerance"] else "not_verified",
           "method": "isotropic-exchange-sufficient-condition", "scope": "full_cluster",
           "max_relative_anisotropy": isotropic_error, "tolerance": options["tolerance"]}
    u1_error = 0.
    for matrix in bonds.values():
        ladder = _LADDER_TRANSFORM.T @ matrix @ _LADDER_TRANSFORM
        forbidden = ladder.copy()
        forbidden[0, 1] = forbidden[1, 0] = forbidden[2, 2] = 0
        u1_error = max(u1_error, relative_norm(forbidden, np.linalg.norm(ladder)))
    u1 = {"status": "conserved" if u1_error <= options["tolerance"] else "not_verified",
          "method": "relative-grouped-exchange-U1-check", "scope": "full_cluster",
          "max_relative_forbidden_ladder_coefficient": u1_error, "tolerance": options["tolerance"]}
    result = [StateOperator("total_spin_squared", "hermitian", s2, n * spin * (n * spin + 1), su2,
                            {"definition": "total spin squared", "units": "hbar^2", "spin_casimir": True},outside_norm=s2_outside),
              StateOperator("total_sz", "hermitian", sz, n * spin, u1,
                            {"definition": "sum of local Sz", "units": "hbar"},outside_norm=sz_outside)]
    # Translation is checked on complete grouped exchange tensors, not on
    # just the low-energy eigenvectors or a random matrix probe.
    for axis, length in enumerate(system.shape):
        if length == 1:
            continue
        sites = translated_sites(system.shape, system.basis_count, axis)
        moved = {}
        for (i, j), matrix in bonds.items():
            a, b = sites[i], sites[j]
            if a > b:
                a, b, matrix = b, a, matrix.T
            moved[(a, b)] = moved.get((a, b), 0) + matrix
        error = sum(np.linalg.norm(bonds.get(key, 0) - moved.get(key, 0)) for key in bonds.keys() | moved.keys())
        relative = error / max(sum(np.linalg.norm(v) for v in bonds.values()), np.finfo(float).tiny)
        destinations = states.astype(np.int64) @ powers[sites]
        rows = np.searchsorted(codes, destinations)
        if np.any(rows >= size) or np.any(codes[rows] != destinations):
            raise ValueError("translation does not close the ED product-state basis")
        def translate_base(lifted, rows=rows):
            acted = np.empty_like(lifted)
            acted[rows] = lifted
            return acted
        translate,translate_outside=projected(translate_base)
        result.append(StateOperator("translation_" + "xyz"[axis], "unitary", translate, 1.,
            {"status": "conserved" if relative <= options["tolerance"] else "not_verified",
             "method": "complete-grouped-exchange-permutation", "scope": "full_cluster",
             "relative_operator_difference_bound": float(relative), "tolerance": options["tolerance"]},
            {"period": int(length), "axis": axis,
             "definition": "active positive primitive-cell translation; eigenvalue exp(+2*pi*i*n/L)"},outside_norm=translate_outside))
    return result
