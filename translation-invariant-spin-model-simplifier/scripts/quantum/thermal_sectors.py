"""Symmetry-blocked finite-temperature exact and TPQ traces.

Supports conserved integer charges (fixed canonical sector via ``charge_sectors``
or full-Gibbs multi-sector decomposition via ``conserved_charges``) and
certified finite-group ``symmetry_sector`` blocks (single irrep or full
decomposition). Combines sector partition functions, energies, heat capacities
(via law of total variance), entropies, and observables without expanding to
the full d**N Hilbert space.
"""
import math
import numpy as np
from scipy import sparse
from scipy.special import logsumexp

from quantum.finite_groups import check_memory, monomial_blocks
from quantum.discrete_sectors import parse_generators, certify_generators, product_action
from quantum.product_sectors import charge_labels, certify_charges, product_basis, product_matrix
from quantum.thermal_hamiltonian import ThermalHamiltonian, matrix_hamiltonian, _center_dense
from quantum.thermal_trace import (
    thermal_options,
    thermal_workspace,
    _dense_operator,
    _lanczos,
    _thermal_vector,
    _row,
    _measurements,
)
from research.contracts import json_safe, restore_complex


def parse_conserved_charges(records, n, d, basis_count):
    """Parse ``conserved_charges`` (no total) for full-Gibbs sector decomposition."""
    if not isinstance(records, list) or not records:
        raise ValueError("conserved_charges must be a nonempty list of explicit charge definitions")
    names = set()
    arrays = []
    for record in records:
        if not isinstance(record, dict) or set(record) - {"name", "local_values", "values_by_basis"}:
            raise ValueError("conserved_charges entries require name and local_values or values_by_basis (no total)")
        name = record.get("name")
        if not isinstance(name, str) or not name or name in names:
            raise ValueError("charge names must be nonempty and unique")
        names.add(name)
        if ("local_values" in record) == ("values_by_basis" in record):
            raise ValueError("supply exactly one of local_values and values_by_basis")
        raw = [record["local_values"]] * basis_count if "local_values" in record else record["values_by_basis"]
        if len(raw) != basis_count or any(len(row) != d for row in raw):
            raise ValueError("charge labels must specify every retained state at every basis site")
        by_basis = []
        for row in raw:
            parsed_row = []
            for value in row:
                if (isinstance(value, bool) or not isinstance(value, (int, float))
                        or (isinstance(value, float) and not math.isfinite(value))
                        or int(value) != value):
                    raise ValueError("charge labels must be integers; rescale fractional charges explicitly")
                parsed_row.append(int(value))
            by_basis.append(parsed_row)
        arrays.append([by_basis[i % basis_count] for i in range(n)])
    return arrays


def enumerate_charge_totals(n, d, charges, memory_mb):
    """Enumerate all reachable charge-total tuples and their dimensions via DP."""
    k = len(charges)
    current = {(0,) * k: 1}
    for i in range(n):
        nxt = {}
        for prev, count in current.items():
            for digit in range(d):
                q = tuple(prev[a] + charges[a][i][digit] for a in range(k))
                nxt[q] = nxt.get(q, 0) + count
        check_memory(len(nxt) * (256 + 64 * k), memory_mb, "charge-sector enumeration table")
        current = nxt
    return sorted(current.items(), key=lambda kv: kv[0])


def _certify_conserved(terms, d, charges, records, tolerance=1e-9):
    """Certify charge conservation for records with or without ``total``."""
    padded = [{**r, "total": r.get("total", 0)} for r in records]
    certs = certify_charges(terms, d, charges, padded, tolerance=tolerance)
    for cert, rec in zip(certs, records):
        if "total" not in rec:
            cert.pop("total", None)
    return certs


def _sector_blocks_for_basis(h_sparse, states, codes, d, terms, sym_spec, memory_mb, obs_sparse):
    """Optionally split one charge sector into finite-group irrep row blocks."""
    if sym_spec is None:
        return [({
            "irrep": None,
            "dimension": h_sparse.shape[0],
            "hamiltonian": h_sparse,
            "observables": obs_sparse,
            "projector": None,
            "states": states,
            "codes": codes,
        })], None
    n = states.shape[1]
    generators = parse_generators(sym_spec, n, d)
    certs = certify_generators(terms, d, generators)
    actions = [product_action(states, codes, d, g) for g in generators]
    blocks, metadata = monomial_blocks(
        actions,
        [g[0] for g in generators],
        memory_mb=memory_mb,
        max_order=sym_spec.get("max_group_order"),
        characters=restore_complex(sym_spec["characters"]) if sym_spec.get("characters") is not None else None,
        irrep=sym_spec.get("irrep"),
        resolve_rows=sym_spec.get("resolve_rows", True),
    )
    out = []
    for label, q in blocks:
        if q.shape[1] == 0:
            continue
        hq = (q.conj().T @ h_sparse @ q).tocsr()
        residual = h_sparse @ q - q @ hq
        centered = h_sparse - sparse.eye(h_sparse.shape[0]) * h_sparse.diagonal().mean()
        err = sparse.linalg.norm(residual) / max(sparse.linalg.norm(centered), np.finfo(float).tiny)
        if err > 1e-9:
            raise ArithmeticError(f"symmetry block {label} is not invariant under the Hamiltonian (err={err:.3e})")
        oq = {name: (q.conj().T @ mat @ q).tocsr() for name, mat in obs_sparse.items()}
        out.append({
            "irrep": json_safe(label),
            "dimension": int(q.shape[1]),
            "hamiltonian": hq,
            "observables": oq,
            "projector": q,
            "states": states,
            "codes": codes,
            "closure_error": float(err),
        })
    return out, {"group": json_safe(metadata), "certificates": certs}


def prepare_sector_thermal(model, request, *, spaces, d, shape, n, selection):
    """Build symmetry/charge-blocked thermal plan for exact or TPQ trace."""
    from quantum.retained_operators import compile_retained_operators
    from common.physical_observables import prepare_physical_measurement, query_matrix
    from quantum.thermal_driver import _GENERIC, _spin_system
    from quantum.discrete_sectors import spin_local_terms

    selectors = [request[k] for k in ("quantum_method", "thermal_method", "method") if k in request]
    requested_method = selectors[0] if selectors else "auto"
    if requested_method not in {"auto", "exact", "tpq"}:
        raise ValueError("symmetry-blocked thermal trace requires quantum_method exact, tpq, or auto")
    if "charge_sectors" in request and "conserved_charges" in request:
        raise ValueError("choose fixed charge_sectors or full-Gibbs conserved_charges, not both")

    options_request = {k: v for k, v in request.items() if k in _GENERIC}
    options_request["thermal_method"] = requested_method
    options = thermal_options(options_request)
    memory_mb = options["memory"] / 1024**2

    if spaces == {"complex_projective_space"}:
        compiled = compile_retained_operators(model, shape, max_memory_mb=memory_mb)
        terms = compiled.terms
        basis_count = compiled.basis_count
        mapping = compiled.term_mapping
    else:
        system = _spin_system(model, request)
        terms = spin_local_terms(system, request["spin"])
        basis_count = len(model["lattice_structure"]["basis_sites"])
        mapping = [{"term_ref": t["term_ref"], "instances": math.prod(shape)} for t in model["terms"]]

    sym_spec = request.get("symmetry_sector")
    fixed_charges = request.get("charge_sectors")
    full_charges = request.get("conserved_charges")

    charge_certs = []
    if fixed_charges is not None:
        if not isinstance(fixed_charges, list) or not fixed_charges:
            raise ValueError("charge_sectors must be a nonempty list")
        charges, totals = charge_labels(fixed_charges, n, d, basis_count)
        charge_certs = _certify_conserved(terms, d, charges, fixed_charges)
        charge_names = [r["name"] for r in fixed_charges]
        sector_totals = [(totals, None)]
        ensemble = "fixed_charge"
    elif full_charges is not None:
        charges = parse_conserved_charges(full_charges, n, d, basis_count)
        charge_certs = _certify_conserved(terms, d, charges, full_charges)
        charge_names = [r["name"] for r in full_charges]
        sector_totals = enumerate_charge_totals(n, d, charges, memory_mb)
        ensemble = "full_gibbs"
    else:
        charges = []
        charge_names = []
        sector_totals = [((), None)]
        ensemble = "symmetry_sector" if (sym_spec and (sym_spec.get("characters") is not None or sym_spec.get("irrep") is not None)) else "full_gibbs"

    if sym_spec is not None and (sym_spec.get("characters") is not None or sym_spec.get("irrep") is not None):
        ensemble = "fixed_symmetry_sector" if fixed_charges is None else "fixed_charge_and_symmetry_sector"

    # Prepare physical observables
    physical_plan = None
    obs_terms = {}
    if spaces == {"complex_projective_space"}:
        physical_plan = prepare_physical_measurement(model, {**request, "max_memory_mb": memory_mb})
        if physical_plan:
            for i, query in enumerate(physical_plan["queries"]):
                mat = query_matrix(query)
                for label, part in (("real", (mat + mat.conj().T) / 2), ("imag", (mat - mat.conj().T) / (2j))):
                    obs_terms[f"query:{i}:{label}"] = [(query["sites"], part)]

    sectors = []
    symmetry_meta = []
    total_dim = 0
    max_block_dim = 0
    estimated_bytes = 0
    for totals, _ in sector_totals:
        states, codes, basis_bytes = product_basis(n, d, charges, totals, memory_mb)
        h_sparse, h_bytes = product_matrix(terms, states, codes, d, memory_mb)
        obs_sparse = {}
        o_bytes = 0
        for oname, oterms in obs_terms.items():
            omat, ob = product_matrix(oterms, states, codes, d, memory_mb)
            obs_sparse[oname] = omat
            o_bytes += ob
        blocks, sym_info = _sector_blocks_for_basis(h_sparse, states, codes, d, terms, sym_spec, memory_mb, obs_sparse)
        if sym_info is not None:
            symmetry_meta.append({"charge_totals": list(totals), **sym_info})
        for blk in blocks:
            blk["charge_totals"] = dict(zip(charge_names, totals))
            sectors.append(blk)
            total_dim += blk["dimension"]
            max_block_dim = max(max_block_dim, blk["dimension"])
        estimated_bytes += basis_bytes + h_bytes + o_bytes

    if not sectors:
        raise ValueError("selected charge/symmetry sectors are empty")

    # Select exact vs tpq based on the largest block dimension
    nt = len(options["betas"])
    max_k = min(options["steps"], max_block_dim)
    exact_block_bytes = 192 * max_block_dim**2 + 128 * max_block_dim * (len(obs_terms) + 1)
    tpq_block_bytes = 64 * max_block_dim * (max_k + 8) + 256 * max_k**2 + 128 * nt * options["samples"] * (len(obs_terms) + 8)
    if requested_method == "auto":
        selected_method = "exact" if (max_block_dim <= options["exact_threshold"] and estimated_bytes + exact_block_bytes <= options["memory"]) else "tpq"
    else:
        selected_method = requested_method
    workspace_needed = estimated_bytes + (exact_block_bytes if selected_method == "exact" else tpq_block_bytes)
    check_memory(workspace_needed, memory_mb, f"symmetry-blocked {selected_method} thermal workspace")

    selection.update(
        selected=selected_method,
        reason="symmetry/charge-blocked finite-Hilbert-space trace; no positive-weight assumption",
        sector_count=len(sectors),
        total_sector_dimension=total_dim,
        max_sector_dimension=max_block_dim,
        ensemble=ensemble,
    )
    return {
        "method": "sector_" + selected_method,
        "trace_method": selected_method,
        "sectors": sectors,
        "options": options,
        "observable_names": list(obs_terms.keys()),
        "physical_plan": physical_plan,
        "selection": selection,
        "site_count": n,
        "local_dimension": d,
        "shape": shape,
        "term_mapping": mapping,
        "charge_certificates": charge_certs,
        "symmetry_metadata": symmetry_meta,
        "ensemble": ensemble,
        "estimated_workspace_bytes": int(workspace_needed),
        "units": model.get("units", {"energy": "input coefficient units"}),
    }


def _solve_sector_exact(blk, names):
    """Exact diagonalization of one sector block."""
    h_dense = blk["hamiltonian"].toarray()
    h_dense, shift, _ = _center_dense(h_dense)
    energies, vectors = np.linalg.eigh(h_dense)
    energies = energies + shift
    obs_diag = np.empty((len(names), len(energies)), float)
    for idx, name in enumerate(names):
        acted = blk["observables"][name] @ vectors
        obs_diag[idx] = np.real(np.sum(vectors.conj() * acted, axis=0))
    return energies, vectors, obs_diag


def _solve_sector_tpq(blk, names, betas, options, rng):
    """Solve one sector via exact (if small) or random-phase TPQ."""
    dim = blk["dimension"]
    nt = len(betas)
    n_obs = len(names)
    count = options["samples"]

    # Small blocks are solved exactly (zero statistical variance across samples)
    if dim <= options["exact_threshold"] and 192 * dim**2 <= options["memory"] // 4:
        energies, vectors, obs_diag = _solve_sector_exact(blk, names)
        anchor = float(energies[0])
        delta = energies - anchor
        lnz = np.empty((count, nt), float)
        e_mean = np.empty((count, nt), float)
        e_var = np.empty((count, nt), float)
        obs_mean = np.empty((count, nt, n_obs), float)
        for ti, beta in enumerate(betas):
            logs = -beta * delta
            lz = float(logsumexp(logs))
            w = np.exp(logs - lz)
            em = float(w @ energies)
            ev = float(w @ ((energies - em) ** 2))
            lnz[:, ti] = lz - beta * anchor
            e_mean[:, ti] = em
            e_var[:, ti] = ev
            if n_obs:
                obs_mean[:, ti, :] = (obs_diag @ w)[None, :]
        return {
            "mode": "exact",
            "lnz": lnz,
            "energy": e_mean,
            "variance": e_var,
            "observables": obs_mean,
            "krylov_converged": True,
            "vectors": vectors,
            "energies": energies,
        }

    h_mat = blk["hamiltonian"]
    diag_mean = float(np.mean(h_mat.diagonal().real)) if dim else 0.0
    h_shifted = h_mat - sparse.eye(dim, format="csr") * diag_mean
    abs_tol = options["tolerance"] / max(1.0, float(max(betas)))

    lnz = np.empty((count, nt), float)
    e_mean = np.empty((count, nt), float)
    e_var = np.empty((count, nt), float)
    obs_mean = np.empty((count, nt, n_obs), float)
    converged = True

    for r in range(count):
        start = np.exp(2j * np.pi * rng.random(dim)) / math.sqrt(dim)
        a, b, q, exhausted = _lanczos(h_shifted, start, options["steps"], abs_tol, 0.0)
        prev = max(1, len(a) - max(1, len(a) // 4))
        for ti, beta in enumerate(betas):
            psi, anchor, lnnorm = _thermal_vector(a, b, q, beta)
            if not exhausted and beta > 0:
                if len(a) == 1:
                    converged = False
                else:
                    old, old_a, old_n = _thermal_vector(a[:prev], b[:prev - 1], q[:, :prev], beta)
                    verr = float(np.linalg.norm(psi - old))
                    werr = abs(lnnorm - old_n - beta * (anchor - old_a))
                    if verr > options["tolerance"] or werr > options["tolerance"]:
                        converged = False
            hpsi = h_shifted @ psi
            rel_e = float(np.vdot(psi, hpsi).real)
            var_e = max(0.0, float(np.vdot(hpsi, hpsi).real) - rel_e**2)
            # log(dim * <start|exp(-beta H)|start>) = log(dim) + lnnorm - beta*(anchor + diag_mean)
            lnz[r, ti] = math.log(dim) + lnnorm - beta * (anchor + diag_mean)
            e_mean[r, ti] = rel_e + diag_mean
            e_var[r, ti] = var_e
            for idx, name in enumerate(names):
                obs_mean[r, ti, idx] = float(np.vdot(psi, blk["observables"][name] @ psi).real)

    return {
        "mode": "tpq",
        "lnz": lnz,
        "energy": e_mean,
        "variance": e_var,
        "observables": obs_mean,
        "krylov_converged": converged,
    }


def _combine_tpq_subset(sector_stats, ti, beta, sample_indices, n_obs):
    """Combine per-sector moments over a given subset of random samples."""
    lnz_sec = []
    e_sec = []
    v_sec = []
    o_sec = []
    for st in sector_stats:
        logs = st["lnz"][sample_indices, ti]
        l_norm = float(logsumexp(logs))
        p = np.exp(logs - l_norm)
        em = float(p @ st["energy"][sample_indices, ti])
        vm = float(p @ (st["variance"][sample_indices, ti] + (st["energy"][sample_indices, ti] - em) ** 2))
        om = p @ st["observables"][sample_indices, ti, :] if n_obs else np.zeros(0)
        lnz_sec.append(l_norm - math.log(len(sample_indices)))
        e_sec.append(em)
        v_sec.append(vm)
        o_sec.append(om)
    lnz_arr = np.asarray(lnz_sec, float)
    e_arr = np.asarray(e_sec, float)
    v_arr = np.asarray(v_sec, float)
    total_lnz = float(logsumexp(lnz_arr))
    p_sec = np.exp(lnz_arr - total_lnz)
    total_e = float(p_sec @ e_arr)
    total_v = max(0.0, float(p_sec @ (v_arr + (e_arr - total_e) ** 2)))
    total_c = beta**2 * total_v
    total_s = total_lnz + beta * total_e
    if n_obs:
        total_o = p_sec @ np.stack(o_sec, axis=0)
    else:
        total_o = np.zeros(0)
    return np.asarray([total_e, total_c, total_s, total_lnz, *total_o], float)


def solve_sector_thermodynamics(plan):
    """Execute symmetry/charge-blocked exact or TPQ thermodynamics."""
    options = plan["options"]
    betas = options["betas"]
    names = plan["observable_names"]
    n_obs = len(names)
    n = plan["site_count"]
    d = plan["local_dimension"]
    method = plan["trace_method"]
    rng = np.random.default_rng(options["seed"])
    need_prob = options["probabilities"] or options["basis_samples"] > 0

    if need_prob and method == "tpq":
        raise ValueError("basis_probabilities/basis_samples in symmetry-blocked mode currently require exact method")

    grid = []
    sector_summaries = []

    if method == "exact":
        all_energies = []
        all_obs = []
        sector_eigs = []
        for blk in plan["sectors"]:
            evals, evecs, obs_diag = _solve_sector_exact(blk, names)
            all_energies.append(evals)
            all_obs.append(obs_diag)
            sector_eigs.append((blk, evals, evecs))
            sector_summaries.append({
                "charge_totals": blk["charge_totals"],
                "irrep": blk["irrep"],
                "dimension": blk["dimension"],
                "method": "exact",
            })
        energies = np.concatenate(all_energies)
        obs_all = np.concatenate(all_obs, axis=1) if n_obs else np.zeros((0, len(energies)))
        anchor = float(np.min(energies))
        delta = energies - anchor
        zero_offsets = [0.0] * n_obs

        # Optional computational-basis probability mapping
        full_dim = d ** n if need_prob else 0
        if need_prob:
            check_memory(32 * len(betas) * full_dim, options["memory"] / 1024**2, "computational basis probabilities")

        for beta in betas:
            logs = -beta * delta
            lnz = float(logsumexp(logs))
            weights = np.exp(logs - lnz)
            mean = float(weights @ delta)
            entropy = float(-np.sum(weights[weights > 0] * (logs[weights > 0] - lnz)))
            values = np.asarray([mean, beta**2 * float(weights @ (delta - mean) ** 2), entropy, lnz, *(obs_all @ weights)])
            row = _row(beta, values, np.zeros_like(values), anchor, 0.0, names, zero_offsets)
            if need_prob:
                probs = np.zeros(full_dim, float)
                for blk, evals, evecs in sector_eigs:
                    w_sec = np.exp(-beta * (evals - anchor) - lnz)
                    if blk["projector"] is None:
                        p_basis = (abs(evecs) ** 2) @ w_sec
                    else:
                        full_vecs = blk["projector"] @ evecs
                        p_basis = (abs(full_vecs) ** 2) @ w_sec
                    probs[blk["codes"].astype(int)] += p_basis
                _measurements(row, probs, options, [d] * n, rng, "exact")
            grid.append(row)
        converged = True
        convergence = {"krylov_converged": True, "sector_count": len(plan["sectors"])}
        sampling = {"random_state_samples": 0, "trace": "symmetry-blocked complete spectrum",
                    "basis_samples_per_temperature": options["basis_samples"]}
    else:
        sector_stats = []
        all_krylov_ok = True
        for blk in plan["sectors"]:
            st = _solve_sector_tpq(blk, names, betas, options, rng)
            all_krylov_ok = all_krylov_ok and st["krylov_converged"]
            sector_stats.append(st)
            sector_summaries.append({
                "charge_totals": blk["charge_totals"],
                "irrep": blk["irrep"],
                "dimension": blk["dimension"],
                "method": st["mode"],
            })
        count = options["samples"]
        all_idx = np.arange(count)
        zero_offsets = [0.0] * n_obs
        for ti, beta in enumerate(betas):
            full_vals = _combine_tpq_subset(sector_stats, ti, beta, all_idx, n_obs)
            # Leave-one-out jackknife across the synchronized sector samples
            jk = np.stack([
                _combine_tpq_subset(sector_stats, ti, beta, np.delete(all_idx, r), n_obs)
                for r in range(count)
            ], axis=0)
            jk_mean = np.mean(jk, axis=0)
            stderrs = np.sqrt((count - 1.0) / count * np.sum((jk - jk_mean) ** 2, axis=0))
            row = _row(beta, full_vals, stderrs, 0.0, 0.0, names, zero_offsets)
            grid.append(row)
        converged = bool(all_krylov_ok)
        convergence = {"krylov_converged": converged, "sector_count": len(plan["sectors"])}
        sampling = {"random_state_samples": count, "trace": "symmetry-blocked random-phase TPQ",
                    "basis_samples_per_temperature": 0}

    # Add per-site quantities and physical observables summary
    from common.physical_observables import summarize_physical_measurements
    for row in grid:
        for key in ("energy", "heat_capacity", "entropy"):
            row[key + "_per_site"] = {k: v / n for k, v in row[key].items()}
        row["free_energy_per_site"] = (None if row["free_energy"] is None else
                                       {k: v / n for k, v in row["free_energy"].items()})
        if plan["physical_plan"]:
            values = []
            errors = []
            for i in range(len(plan["physical_plan"]["queries"])):
                re_rec = row["observables"][f"query:{i}:real"]
                im_rec = row["observables"][f"query:{i}:imag"]
                values.append(re_rec["value"] + 1j * im_rec["value"])
                errors.append(math.hypot(re_rec["stderr"], im_rec["stderr"]))
            row["physical_observables"] = summarize_physical_measurements(
                plan["physical_plan"],
                values,
                state="symmetry-blocked finite-temperature Gibbs ensemble" if method == "exact" else "symmetry-blocked stochastic thermal trace estimate",
                standard_errors=errors,
            )

    return {
        "schema_version": "thermodynamics/v1",
        "status": "ok" if converged else "inconclusive",
        "method": "exact-spectrum-sectors" if method == "exact" else "tpq-lanczos-sectors",
        "converged": converged,
        "ensemble": plan["ensemble"],
        "site_count": n,
        "supercell_shape": list(plan["shape"]),
        "units": plan["units"],
        "term_mapping": plan["term_mapping"],
        "grid": grid,
        "sectors": sector_summaries,
        "charge_certificates": plan["charge_certificates"],
        "symmetry_metadata": plan["symmetry_metadata"],
        "sampling": sampling,
        "convergence": convergence,
        "estimated_workspace_bytes": plan["estimated_workspace_bytes"],
        "limitations": [
            "Symmetry/charge-blocked finite-Hilbert-space trace; no positive-weight assumption.",
            "Exact blocks diagonalize each sector completely; TPQ blocks combine independent sector samples via jackknife.",
        ],
    }
