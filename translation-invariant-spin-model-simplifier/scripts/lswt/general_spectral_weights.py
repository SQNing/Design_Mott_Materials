"""Operator-resolved harmonic response with a Krein-normalized boson vacuum.

Fourier convention: O(q) = sum_r exp(-2 pi i q.r) O_r / sqrt(N).
Positive-frequency response is <0|O(-q)|n><n|O(q)|0>, so its excitation
energies belong to the positive branch at -q in our Hamiltonian convention.
"""
import math

import numpy as np


def _hamiltonian(value):
    h = np.asarray(value, dtype=complex)
    if h.ndim != 2 or h.shape[0] != h.shape[1] or not h.shape[0] or h.shape[0] % 2:
        raise ValueError("bosonic Hamiltonian must be a nonempty even square matrix")
    if not np.isfinite(h).all() or not np.allclose(h, h.conj().T, rtol=1e-12, atol=1e-12):
        raise ValueError("bosonic Hamiltonian must be finite and Hermitian")
    return (h + h.conj().T) / 2


def _number_conserving(h):
    m = len(h) // 2
    return not np.any(h[:m, m:])


def _semidefinite_data(h, energy_scale):
    """Separate finite-norm zero modes from singular paired Goldstone modes.

    Null-H eigenvectors have a well-defined bosonic vacuum only when their
    restricted Krein metric is nonsingular. This avoids adding a fictitious
    gap and handles roundoff in arbitrarily rotated ferromagnetic references.
    """
    m = len(h) // 2
    eta = np.diag(np.r_[np.ones(m), -np.ones(m)])
    values, vectors = np.linalg.eigh(h)
    scale = max(float(np.max(np.abs(values))), float(energy_scale or 0.), np.finfo(float).tiny)
    tolerance = 64 * np.finfo(float).eps * len(h) * scale
    if values[0] < -tolerance:
        raise ValueError("harmonic Hamiltonian is not positive semidefinite")
    zero = vectors[:, values <= tolerance]
    g, rotation = np.linalg.eigh(zero.conj().T @ eta @ zero)
    if len(g) and np.min(np.abs(g)) < 1e-8:
        raise ValueError("paired gapless modes lack a finite positive-norm harmonic vacuum")
    root = (vectors * np.sqrt(np.where(values > tolerance, values, 0.))) @ vectors.conj().T
    return eta, values, root, zero, g, rotation, tolerance


def bosonic_modes(value, *, energy_scale=None):
    """Return positive-frequency modes with T† eta T=I, including degeneracy."""
    h = _hamiltonian(value)
    m = len(h) // 2
    eta = np.diag(np.r_[np.ones(m), -np.ones(m)])
    tolerance = 64 * np.finfo(float).eps * len(h) * max(np.linalg.norm(h, 2), float(energy_scale or 0.), np.finfo(float).tiny)
    zero_count = 0
    if _number_conserving(h):
        energies, vectors = np.linalg.eigh(h[:m, :m])
        if min(energies[0], np.linalg.eigvalsh(h[m:, m:])[0]) < -tolerance:
            raise ValueError("harmonic Hamiltonian is not positive semidefinite")
        zero_count = int(np.count_nonzero(energies <= tolerance))
        energies = np.where(energies > tolerance, energies, 0.)
        modes = np.vstack([vectors, np.zeros_like(vectors)])
        method = "number_conserving_reference_vacuum"
    else:
        eta, values, root, zero, g, rotation, tolerance = _semidefinite_data(h, energy_scale)
        if not zero.shape[1]:
            lower = np.linalg.cholesky(h)
            energies, vectors = np.linalg.eigh(lower.conj().T @ eta @ lower)
            mask = energies > 0
            energies = energies[mask]
            modes = np.linalg.solve(lower.conj().T, vectors[:, mask]) * np.sqrt(energies)[None, :]
            method = "cholesky_colpa"
        else:
            spectrum, vectors = np.linalg.eigh(root @ eta @ root)
            positive = spectrum > tolerance
            energies = spectrum[positive]
            modes = (eta @ root @ vectors[:, positive]) / np.sqrt(energies)[None, :]
            zero_modes = (zero @ rotation[:, g > 0]) / np.sqrt(g[g > 0])[None, :]
            zero_count = zero_modes.shape[1]
            modes = np.column_stack([zero_modes, modes])
            energies = np.r_[np.zeros(zero_count), energies]
            method = "semidefinite_krein_nullspace_reference_vacuum"
        if len(energies) != m:
            raise ValueError("bosonic Hamiltonian has an invalid positive-mode count")
    residual = float(np.max(np.linalg.norm(eta @ h @ modes - modes * energies, axis=0)))
    orthogonality = float(np.max(np.abs(modes.conj().T @ eta @ modes - np.eye(m))))
    if residual > 1e-8 * max(np.linalg.norm(h, 2), 1.) or orthogonality > 1e-8:
        raise ValueError("bosonic eigensystem failed residual or Krein normalization checks")
    return energies, modes, {"method": method, "maximum_residual": residual,
                            "krein_orthogonality_error": orthogonality,
                            "zero_mode_count": zero_count, "roundoff_energy_tolerance": tolerance}


def vacuum_creation_covariance(value, *, energy_scale=None):
    """Independent matrix-function evaluation of <Psi* Psi^T>^T.

    This is the negative-frequency projector with positive covariance sign.
    It uses the Hermitian square-root polar decomposition, not the computed
    band amplitudes, and therefore provides an independent equal-time check.
    """
    h = _hamiltonian(value)
    m = len(h) // 2
    if _number_conserving(h):
        bosonic_modes(h, energy_scale=energy_scale)  # also reject unstable normal blocks
        return np.diag(np.r_[np.zeros(m), np.ones(m)]).astype(complex)
    eta, values, root, zero, g, rotation, tolerance = _semidefinite_data(h, energy_scale)
    if zero.shape[1]:
        polar_values, polar_vectors = np.linalg.eigh(root @ eta @ root)
        inverse = np.zeros_like(polar_values)
        np.divide(1., np.abs(polar_values), out=inverse, where=np.abs(polar_values) > tolerance)
        absolute_inverse = (polar_vectors * inverse) @ polar_vectors.conj().T
        # Fix only the finite-norm null sector to its minimum Euclidean-norm
        # Krein basis. A null Krein metric was rejected above, not regularized.
        null_covariance = zero @ (rotation / np.abs(g)) @ rotation.conj().T @ zero.conj().T
        covariance = (eta @ root @ absolute_inverse @ root @ eta + null_covariance - eta) / 2
        return (covariance + covariance.conj().T) / 2
    values, vectors = np.linalg.eigh(h)
    root = (vectors * np.sqrt(values)) @ vectors.conj().T
    inverse_root = (vectors / np.sqrt(values)) @ vectors.conj().T
    eta = np.diag(np.r_[np.ones(m), -np.ones(m)])
    polar_values, polar_vectors = np.linalg.eigh(root @ eta @ root)
    absolute = (polar_vectors * np.abs(polar_values)) @ polar_vectors.conj().T
    covariance = (inverse_root @ absolute @ inverse_root - eta) / 2
    return (covariance + covariance.conj().T) / 2


def harmonic_workspace(shape, site_count, dimension, request, *, q_count=1, components=1,
                       pair_count=0, onsite_count=0):
    """Reject oversized dense harmonic problems before allocating local frames."""
    from quantum.retained_operators import integer, positive
    if len(shape) != 3:
        raise ValueError("harmonic supercell_shape requires three positive integers")
    cells = math.prod(integer(x, "harmonic supercell_shape", 1) for x in shape)
    sites = cells * integer(site_count, "harmonic basis sites", 1)
    d = integer(dimension, "harmonic local dimension", 2)
    m = sites * (d - 1)
    estimate = 24 * 16 * (2 * m) ** 2 + 128 * sites * d ** 4
    # Band tensors, degenerate-group sums, and the independent static tensor
    # all survive in the JSON result. Each complex entry is a Python dictionary
    # with scalar objects, not a 16-byte ndarray slot; budget all three copies.
    estimate += q_count * ((2 * m + 1) * (1024 + 768 * components ** 2) + 2048)
    pairs = integer(pair_count, "harmonic pair count", 0)
    onsites = integer(onsite_count, "harmonic onsite count", 0)
    # A distinct translated pair can allocate four diagonal, four directed
    # normal/hole, and one anomalous kernel. Include Python dictionary/key and
    # ndarray overhead as well as the complex data, before making those maps.
    estimate += cells * (9 * pairs + 2 * onsites) * (1024 + 64 * (d - 1) ** 2)
    estimate += 64 * (pairs * d ** 4 + onsites * d ** 2)
    if estimate > positive(request.get("max_memory_mb", 512), "max_memory_mb") * 1024 ** 2:
        raise ValueError("harmonic workspace exceeds max_memory_mb")
    return estimate


def spectral_selection(block, setting, dimension, site_count):
    """Select supplied operators; a retained dimension never implies spin."""
    from research.contracts import restore_complex
    if setting is True:
        setting = {}
    if not isinstance(setting, dict) or set(setting) - {"observable_id", "component"}:
        raise ValueError("spectral_weights must be true or an object with observable_id/component")
    if not block or block.get("schema_version") != "local-observables/v1":
        raise ValueError("spectral weights require explicit physical observable matrices")
    records = restore_complex(block.get("operators", []))
    ids = {record["observable_id"] for record in records}
    identifier = setting.get("observable_id")
    if identifier is None and len(ids) == 1:
        identifier = next(iter(ids))
    if identifier not in ids:
        raise ValueError("spectral weights require an unambiguous supplied observable_id")
    records = [record for record in records if record["observable_id"] == identifier]
    first = records[0]
    components = first["components"]
    component = setting.get("component", "trace")
    if component != "trace" and component not in components:
        raise ValueError("spectral component is absent from supplied observable")
    sites = {}
    for record in records:
        site = record["site"]
        if isinstance(site, bool) or not isinstance(site, int) or not 0 <= site < site_count or site in sites:
            raise ValueError("invalid or duplicate spectral observable site")
        if any(record[key] != first[key] for key in ("components", "units", "coordinate_frame")):
            raise ValueError("spectral observable components/units/frame must match across sites")
        matrices = np.asarray(record["matrices"], dtype=complex)
        if (matrices.shape != (len(components), dimension, dimension) or not np.isfinite(matrices).all()
                or not np.allclose(matrices, matrices.conj().transpose(0, 2, 1), atol=1e-12, rtol=1e-12)):
            raise ValueError("spectral operators must be finite Hermitian local matrices")
        corrections=record.get('bond_corrections',[])
        if not isinstance(corrections,list):raise ValueError('spectral pair corrections must be a list')
        parsed=[];seen=set()
        for correction in corrections:
            if not isinstance(correction,dict):raise ValueError('spectral pair correction must be an object')
            endpoints=[correction.get(k) for k in ('source','target')]
            if any(isinstance(i,bool) or not isinstance(i,int) or not 0<=i<site_count for i in endpoints):
                raise ValueError('spectral pair correction site outside structure')
            delta=correction.get('translation');anchor=correction.get('anchor')
            if not isinstance(delta,list) or len(delta)!=3 or any(isinstance(v,bool) or not isinstance(v,int) for v in delta):
                raise ValueError('spectral pair translation requires three integers')
            if anchor not in ('source','target') or correction[anchor]!=site:
                raise ValueError('spectral pair anchor must identify the measured site')
            if correction.get('order')!=2 or isinstance(correction.get('order'),bool):
                raise ValueError('spectral pair correction must have order 2')
            if endpoints[0]==endpoints[1] and not any(delta):raise ValueError('spectral pair endpoints must be distinct')
            key=(*endpoints,tuple(delta),anchor)
            if key in seen:raise ValueError('duplicate spectral pair correction')
            seen.add(key)
            values=np.asarray(correction.get('matrices'),complex)
            if values.shape!=(len(components),dimension**2,dimension**2) or not np.isfinite(values).all():
                raise ValueError('spectral pair matrices have invalid shape or entries')
            for matrix in values:
                centered=matrix-matrix[0,0].real*np.eye(len(matrix));scale=np.max(abs(centered))
                if np.max(abs(centered-centered.conj().T))>1e-12*scale:raise ValueError('spectral pair matrices must be Hermitian')
            parsed.append({**correction,'matrices':values})
        sites[site] = {'matrices':matrices,'bond_corrections':parsed}
    return first, sites, component


def _linear_observable_terms(operators,terms,shape,dimension,positions):
    """Keep unrotated finite supports until their full Fourier sum is formed."""
    from common.accurate_sums import local_operator_sum
    result=[]
    def key(cell,site):return (*map(int,cell),site)
    for cell,site in terms['mode_sites']:
        if site not in operators:continue
        record=operators[site]
        for component,bare in enumerate(record['matrices']):
            local=[((key(cell,site),),bare)]
            for correction in record['bond_corrections']:
                delta=np.asarray(correction['translation'])
                source=np.asarray(cell)-(delta if correction['anchor']=='target' else 0)
                support=(key(source,correction['source']),key(source+delta,correction['target']))
                local.append((support,correction['matrices'][component]))
            # Remove exact identity factors before folding support images.
            reduced,_=local_operator_sum(local,dimension)
            for support,matrix in reduced:
                shift=np.floor_divide(np.asarray(support[0][:3]),shape)*shape
                folded=tuple(key(np.asarray(endpoint[:3])-shift,endpoint[3]) for endpoint in support)
                result.append({'support':folded,'cell':np.asarray(cell)-shift,'basis_position':positions[site],
                               'component':component,'matrix':matrix})
    return result


def _linear_vertex(q,records,terms,shape,d,rules,phases,components,measured_sites):
    from common.accurate_sums import complex_local_operator_sum,matrix_fsum,reciprocal_phase
    from lswt.python_glswt_solver import _phase_factor_from_rule
    lookup={key:i for i,key in enumerate(terms['mode_sites'])};m=len(lookup)*(d-1)
    vertex=np.zeros((components,2*m),complex)
    for component in range(components):
        weighted=[(r['support'],reciprocal_phase(q,r['basis_position'],cell=r['cell'])*r['matrix']/np.sqrt(measured_sites))
                  for r in records if r['component']==component]
        reduced,_=complex_local_operator_sum(weighted,d)
        endpoints={}
        for support,matrix in reduced:
            wrapped=[(tuple(np.mod(key[:3],shape)),key[3]) for key in support]
            frames=[terms['frames'][key] for key in wrapped]
            for which,key in enumerate(support):
                if len(support)==1:local=matrix
                else:
                    tensor=matrix.reshape(d,d,d,d);spectator=frames[1-which][:,0]
                    # Accumulate contraction terms before rotating the local
                    # frame, preserving independently represented cancellation.
                    local=matrix_fsum(spectator[b].conjugate()*spectator[e]*(
                        tensor[:,b,:,e] if which==0 else tensor[b,:,e,:]) for b in range(d) for e in range(d))
                endpoint=wrapped[which];shift=np.asarray(key[:3])-np.asarray(endpoint[0])
                image=reciprocal_phase(q,shift,sign=1)
                theta=phases.get(endpoint,0.)
                other=phases.get(wrapped[1-which],0.) if len(support)==2 else theta
                for channel,name in enumerate(('linear_annihilation','linear_creation')):
                    phase=image*_phase_factor_from_rule(rules.get(name,'identity'),theta,other)
                    endpoints.setdefault((endpoint,channel),[]).append(phase*local)
        for (endpoint,channel),matrices in endpoints.items():
            # Onsite pieces from different anchors/pair contractions can only
            # now form a scalar. Never rotate that large scalar into a weak
            # transition matrix element and subtract it afterward.
            parts,_=complex_local_operator_sum([((0,),matrix) for matrix in matrices],d)
            if not parts:continue
            matrix=matrix_fsum(part for _,part in parts);frame=terms['frames'][endpoint]
            rotated=frame.conj().T@matrix@frame;i=lookup[endpoint]
            vertex[component,channel*m+i*(d-1):channel*m+(i+1)*(d-1)]=(rotated[0,1:] if channel==0 else rotated[1:,0])
    return vertex


def general_spectral_weights(payload, operator_block, q_points, request):
    """One-boson connected response, from complete supplied local operators.

    Elastic order and quadratic-operator/multiboson continua are excluded from
    both sides of this *harmonic linear-channel* equal-time sum rule.
    """
    from lswt.python_glswt_solver import (_quadratic_terms, _assemble_k_blocks,
        _bdg_hamiltonian_from_blocks, _stationarity_diagnostics,
        _resolve_site_phase_map, _phase_factor_from_rule)
    from common.quadratic_phase_dressing import resolve_quadratic_phase_dressing
    from research.contracts import json_safe, validate_spectral_weights_block
    if payload.get("payload_kind") != "python_glswt_local_rays":
        return {"status": "unsupported", "reason": "spectral weights require finite periodic local rays"}
    q_points = np.asarray(q_points, dtype=float)
    if q_points.ndim != 2 or q_points.shape[1] != 3 or not len(q_points) or not np.isfinite(q_points).all():
        raise ValueError("spectral momenta must be nonempty finite Nx3 primitive reciprocal coordinates")
    positions = np.asarray(payload.get("positions"), dtype=float)
    if positions.ndim != 2 or positions.shape[1] != 3 or not np.isfinite(positions).all():
        raise ValueError("spectral weights require explicit fractional basis positions")
    d = payload["local_dimension"]
    shape = np.asarray(payload["supercell_shape"])
    raw_records=operator_block.get('operators',[]) if isinstance(operator_block,dict) else []
    if any(not isinstance(r,dict) or not isinstance(r.get('components'),list) or
           not isinstance(r.get('bond_corrections',[]),list) for r in raw_records):
        raise ValueError('invalid spectral operator records')
    components=max((len(r['components']) for r in raw_records),default=1)
    estimate = harmonic_workspace(shape, len(positions), d, request, q_count=len(q_points),
        components=components, pair_count=len(payload.get("pair_couplings", [])),
        onsite_count=len(payload.get("onsite_terms", [])))
    estimate+=sum(256*len(r['components'])*(d*d+len(r.get('bond_corrections',[]))*d**4)+
        math.prod(map(int,shape))*(4+8*len(r.get('bond_corrections',[])))*(2048+512*len(r['components'])*d**4) for r in raw_records)
    from quantum.retained_operators import positive
    if estimate>positive(request.get('max_memory_mb',512),'max_memory_mb')*1024**2:
        raise ValueError('harmonic observable workspace exceeds max_memory_mb')
    first, matrices, component = spectral_selection(operator_block, request["spectral_weights"], d, len(positions))
    terms = _quadratic_terms(payload)
    if terms["site_count"] != len(positions):
        raise ValueError("spectral reference must contain every declared basis site")
    if not _stationarity_diagnostics(terms, tolerance=float(request.get("stability_tolerance", 1e-7)))["is_stationary"]:
        return {"status": "unsupported", "reason": "spectral weights require a stationary harmonic reference"}
    m = len(terms["mode_sites"]) * (d - 1)
    energy_scale = sum(float(np.linalg.norm(block, 2)) for name in ("normal_terms", "pair_terms", "hole_terms")
                       for block in terms[name].values())
    measured_sites = math.prod(shape) * len(matrices)
    rules, phases = {}, {}
    if (terms.get("quadratic_phase_dressing") or {}).get("application_kind") == "explicit-block-dressing":
        rules = resolve_quadratic_phase_dressing(payload)["channel_phase_rules"]
        phases, _ = _resolve_site_phase_map(payload, site_count=len(positions))
    linear_terms=_linear_observable_terms(matrices,terms,shape,d,positions)
    def vertex(q):
        return _linear_vertex(q,linear_terms,terms,shape,d,rules,phases,len(first['components']),measured_sites)
    def scalar(tensor):
        value = np.trace(tensor).real if component == "trace" else tensor[first["components"].index(component), first["components"].index(component)].real
        return float(max(0., value))
    points, static_values, static_tensors, checks = [], [], [], []
    for q in q_points:
        q_magnetic = q * shape
        hq = _bdg_hamiltonian_from_blocks(*_assemble_k_blocks(terms, q_magnetic))
        hm = _bdg_hamiltonian_from_blocks(*_assemble_k_blocks(terms, -q_magnetic))
        try:
            frequencies, modes, diagnostic = bosonic_modes(hm, energy_scale=energy_scale)
            covariance = vacuum_creation_covariance(hq, energy_scale=energy_scale)
        except ValueError as exc:
            return {"status": "unsupported", "reason": str(exc), "q": q.tolist()}
        negative = np.vstack([modes[m:].conj(), modes[:m].conj()])
        c = vertex(q)
        amplitudes = c @ negative
        tensors = np.einsum("an,bn->nab", amplitudes.conj(), amplitudes)
        static = (c @ covariance @ c.conj().T).T
        error = float(np.max(np.abs(tensors.sum(axis=0) - static)))
        if error > 1e-8 * max(1., float(np.linalg.norm(static))):
            raise ValueError("harmonic spectral sum rule failed independent vacuum covariance check")
        groups = []
        for n, frequency in enumerate(frequencies):
            if groups and abs(frequency - frequencies[groups[-1][0]]) <= 1e-9 * max(1., abs(frequency)):
                groups[-1].append(n)
            else:
                groups.append([n])
        points.append({"q": q.tolist(), "mode_q": (-q).tolist(),
            "folded_magnetic_q": np.mod(-q_magnetic, 1.).tolist(),
            "bands": [{"omega": float(w), "weight": scalar(t), "tensor": json_safe(t)}
                      for w, t in zip(frequencies, tensors)],
            "degenerate_groups": [{"bands": group, "weight": scalar(tensors[group].sum(axis=0)),
                                   "tensor": json_safe(tensors[group].sum(axis=0))} for group in groups]})
        static_values.append(scalar(static))
        static_tensors.append(json_safe(static))
        checks.append({**diagnostic, "sum_rule_maximum_error": error})
    result = {"status": "ok", "observable_id": first["observable_id"],
        "polarization": component, "components": first["components"],
        "units": first["units"] + "^2", "coordinate_frame": first["coordinate_frame"],
        "normalization": "per_measured_site", "measured_sites_per_magnetic_cell": int(measured_sites),
        "fourier_convention": "O(q)=sum_r exp(-2pi*i*q.r) O_r/sqrt(N_measured)",
        "frequency_convention": "creation by O(q); positive modes at mode_q=-q",
        "momentum_coordinates": "primitive-reciprocal-lattice-units",
        "scope": "connected_linear_one_boson_zero_temperature",
        'operator_scope':'onsite plus both endpoint linear vertices of supplied anchored pair corrections',
        "broadening": {"kind": "none"}, "q_points": points,
        "sum_rule": {"kind": "static_structure_factor", "values": static_values,
            "tensors": static_tensors, "method": "independent_hermitian_square_root_vacuum_covariance",
            "scope": "same_linear_harmonic_channel; excludes elastic and multiboson weight"},
        "diagnostics": checks, "estimated_workspace_bytes": estimate,
        "limitations": ["Individual weights in a degenerate eigenspace depend on basis; group sums are invariant.",
            "Pair observables also have quadratic/multiboson response; only their linear one-boson channel is included here.",
            "No cross-momentum eigenvector tracking; bands are frequency-sorted at mode_q.",
            "Paired singular modes have no finite normalized vacuum and are reported unsupported."]}
    return validate_spectral_weights_block(result)


def attach_spectral_observables(result, weights, *, energy, shape):
    from research.contracts import validate_observables_block
    if weights["status"] != "ok":
        result["status"] = "inconclusive"
    result["observables"] = validate_observables_block({
        "schema_version": "observables/v1",
        "provenance": {"backend": "python-glswt", "cluster": {"magnetic_supercell_shape": list(shape)},
            "sector": "all_local_bosonic_excitations", "convergence": result["status"],
            "state": "harmonic_vacuum_about_saved_reference"},
        "static": {"energy": energy, "energy_scope": "classical_reference_per_primitive_cell"},
        "dynamic": {"spectral_weights": weights}})
