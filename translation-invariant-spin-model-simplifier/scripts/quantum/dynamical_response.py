"""Connected zero-temperature response of explicit finite-support observables."""
import itertools
import math

import numpy as np
from scipy.linalg import eigh_tridiagonal

from common.physical_observables import validate_physical_observables
from quantum.retained_operators import retained_layout, integer, positive, pack_matrix, unpack_matrix
from research.contracts import json_safe, restore_complex


def _integral(values, points):
    return np.sum(np.diff(points) * (np.asarray(values)[1:] + np.asarray(values)[:-1]) / 2)


def _broaden(poles, weights, grid, gamma):
    # One pole at a time avoids a Krylov-dimension x frequency-grid workspace.
    spectrum = np.zeros(len(grid))
    for pole, weight in zip(poles, weights):
        spectrum += weight * (gamma / np.pi) / ((grid - pole)**2 + gamma**2)
    return spectrum


def _quadrature(alpha, beta, weight, grid, gamma):
    if len(alpha) == 1:
        poles, weights = np.array(alpha), np.array([weight])
    else:
        poles, modes = eigh_tridiagonal(np.array(alpha), np.array(beta[:len(alpha)-1]))
        weights = weight * abs(modes[0])**2
    return poles, weights, _broaden(poles, weights, grid, gamma)


def lanczos_response(matvec, seed, grid, gamma, *, max_steps, tolerance, convergence_tolerance):
    """Full-reorthogonalized Hermitian Lanczos; no dense Hamiltonian required."""
    seed, grid = np.asarray(seed, complex), np.asarray(grid, float)
    weight = float(np.vdot(seed, seed).real)
    if weight == 0:
        return {"converged": True, "poles": [], "pole_weights": [], "pole_weight_sum": 0.,
            "spectral_density": np.zeros(len(grid)).tolist(),
            "diagnostics": {"steps": 0, "breakdown": True, "krylov_orthogonality_error": 0.,
                            "grid_refinement_error": 0., "last_residual_norm": 0.}}
    steps = min(integer(max_steps, "lanczos_steps", 1), len(seed))
    basis = np.zeros((len(seed), steps), complex)
    current = seed / np.sqrt(weight)
    alpha, beta = [], []
    breakdown = False
    for k in range(steps):
        basis[:, k] = current
        acted = np.asarray(matvec(current), complex)
        diagonal = np.vdot(current, acted)
        if not np.isfinite(acted).all() or abs(diagonal.imag) > 1e-10 * max(1., np.linalg.norm(acted)):
            raise ValueError("Lanczos requires a finite Hermitian Hamiltonian action")
        alpha.append(float(diagonal.real))
        residual = acted - diagonal.real * current
        if k:
            residual -= beta[-1] * basis[:, k-1]
        for _ in range(2):
            residual -= basis[:, :k+1] @ (basis[:, :k+1].conj().T @ residual)
        last_residual = float(np.linalg.norm(residual))
        if last_residual <= tolerance * max(1., np.linalg.norm(acted)):
            breakdown = True
            break
        if k + 1 < steps:
            beta.append(last_residual)
            current = residual / last_residual
    poles, weights, spectrum = _quadrature(alpha, beta, weight, grid, gamma)
    error = None
    if len(alpha) >= 4:
        error = max(float(np.max(abs(spectrum - _quadrature(alpha[:-n], beta, weight, grid, gamma)[2])))
                    for n in (1, 2))
    orthogonality = float(np.linalg.norm(basis[:, :len(alpha)].conj().T @ basis[:, :len(alpha)] - np.eye(len(alpha))))
    converged = bool(orthogonality <= 1e-8 and (breakdown or
        (error is not None and error <= convergence_tolerance * max(float(np.max(spectrum)), weight/(np.pi*gamma), 1e-300))))
    return {"converged": converged, "poles": poles.tolist(), "pole_weights": weights.tolist(),
        "pole_weight_sum": float(weights.sum()), "spectral_density": spectrum.tolist(),
        "diagnostics": {"steps": len(alpha), "breakdown": breakdown,
            "krylov_orthogonality_error": orthogonality, "grid_refinement_error": error,
            "last_residual_norm": last_residual,
            "convergence_scope": "two successive Krylov truncations on the requested broadened grid"}}


def prepare_dynamics(model, request, *, backend, dimension=None, remaining_memory_mb=None):
    setting = request.get("dynamics")
    if setting is None or setting is False:
        return None
    if not isinstance(setting, dict):
        raise ValueError("dynamics must specify an observable, component, momenta, frequency_grid and broadening")
    common = {"observable_id", "component", "momenta", "frequency_grid", "broadening", "convergence_tolerance"}
    allowed = common | ({"lanczos_steps", "lanczos_tolerance"} if backend == "ed" else
                        {"time_step", "time_steps", "maxdim", "cutoff", "truncation_tolerance"})
    if set(setting) - allowed:
        raise ValueError("unsupported dynamics settings: " + ",".join(sorted(set(setting) - allowed)))
    d, shape, basis_count, n = retained_layout(model, request.get("supercell_shape"))
    budget = positive(request.get("max_memory_mb", 512) if remaining_memory_mb is None else remaining_memory_mb,
                      "dynamics remaining memory")
    raw_block=model.get('physical_observables')
    raw_records=raw_block.get('operators',[]) if isinstance(raw_block,dict) else []
    operator_bytes=0
    for record in raw_records:
        if (not isinstance(record,dict) or not isinstance(record.get('components'),list) or
                not isinstance(record.get('bond_corrections',[]),list)):
            raise ValueError('dynamics requires explicit physical observable records')
        corrections=len(record.get('bond_corrections',[]))
        # Decode validation copies, then expand only the selected component.
        # Allow scalar offsets and stripped identity factors for every anchor.
        operator_bytes+=256*len(record['components'])*(d*d+corrections*d**4)+2048
        operator_bytes+=math.prod(shape)*(2+2*corrections)*(2048+256*(d**4 if corrections else d*d))
    if operator_bytes>budget*1024**2:raise ValueError('dynamics workspace exceeds max_memory_mb')
    block = validate_physical_observables(model)
    if block is None:
        raise ValueError("dynamics requires explicit physical observable matrices")
    identifiers = {record["observable_id"] for record in block["operators"]}
    identifier = setting.get("observable_id", next(iter(identifiers)) if len(identifiers) == 1 else None)
    if identifier not in identifiers:
        raise ValueError("dynamics requires an unambiguous supplied observable_id")
    records = [record for record in block["operators"] if record["observable_id"] == identifier]
    first = records[0]
    component = setting.get("component", first["components"][0] if len(first["components"]) == 1 else None)
    if component not in first["components"]:
        raise ValueError("dynamics requires one explicitly selected supplied component")
    axis = first["components"].index(component)
    momenta = np.asarray(setting.get("momenta"), float)
    grid = np.asarray(setting.get("frequency_grid"), float)
    if momenta.ndim != 2 or momenta.shape[1] != 3 or not len(momenta) or not np.isfinite(momenta).all():
        raise ValueError("dynamics momenta must be nonempty finite Nx3 primitive reciprocal coordinates")
    if grid.ndim != 1 or len(grid) < 2 or not np.isfinite(grid).all() or np.any(np.diff(grid) <= 0):
        raise ValueError("dynamics frequency_grid must be finite and strictly increasing")
    broadening = setting.get("broadening", {})
    if not isinstance(broadening, dict) or set(broadening) != {"kind", "gamma"} or broadening["kind"] != "lorentzian":
        raise ValueError("dynamics broadening requires kind=lorentzian and gamma")
    gamma = positive(broadening["gamma"], "dynamics gamma")
    tolerance = positive(setting.get("convergence_tolerance", 1e-6), "dynamics convergence_tolerance")
    params = {"convergence_tolerance": tolerance}
    if backend == "ed":
        params["lanczos_steps"] = min(integer(setting.get("lanczos_steps", 128), "lanczos_steps", 1), dimension)
        params["lanczos_tolerance"] = positive(setting.get("lanczos_tolerance", 1e-12), "lanczos_tolerance")
        estimated = 64 * dimension * (params["lanczos_steps"] + 8) + 64 * params["lanczos_steps"]**2
    else:
        if shape[1:] != (1, 1):
            raise ValueError("MPS dynamics currently supports finite chains with shape[1:]=[1,1]")
        params.update(time_step=positive(setting.get("time_step", .05), "dynamics time_step"),
            time_steps=integer(setting.get("time_steps", 100), "dynamics time_steps", 1),
            maxdim=integer(setting.get("maxdim", request.get("dmrg_maxdim", 200)), "dynamics maxdim", 1),
            cutoff=positive(setting.get("cutoff", 1e-12), "dynamics cutoff"),
            truncation_tolerance=positive(setting.get("truncation_tolerance", 1e-9), "dynamics truncation_tolerance"))
        # Sum of local spectral ranges bounds the full finite Hamiltonian's
        # bandwidth, including every periodic image. Scalar offsets cancel.
        width = 0.
        for term in model["terms"]:
            matrix = np.asarray(restore_complex(term["coefficient"]), complex)
            shifted = matrix - matrix[0, 0].real*np.eye(len(matrix))
            values = np.linalg.eigvalsh(shifted)
            width += float(values[-1]-values[0])
        params["hamiltonian_bandwidth_bound"] = math.prod(shape)*width
        params["maximum_fourier_frequency"] = params["hamiltonian_bandwidth_bound"] + float(np.max(abs(grid)))
        if params["time_step"]*params["maximum_fourier_frequency"] >= np.pi:
            raise ValueError("dynamics time_step violates the full-Hamiltonian Fourier bandwidth bound; reduce time_step")
        # Raw coarse+fine JSON records coexist with summarized fine records,
        # times and numerical arrays. Complex JSON dictionaries dominate size.
        estimated = 2048 * len(momenta) * (params["time_steps"] + 1)
    # JSON spectra/poles plus each q's local operator coefficients and matrices.
    estimated += (1+len(momenta))*operator_bytes + 512 * len(momenta) * (len(grid) + n * d*d + (params.get("lanczos_steps", 0)))
    if estimated > budget * 1024**2:
        raise ValueError("dynamics workspace exceeds max_memory_mb")
    from common.physical_observables import physical_local_terms
    from common.accurate_sums import local_operator_sum
    local = [];identities=[]
    for ci, cell in enumerate(itertools.product(*(range(x) for x in shape))):
        for record in records:
            site = record["site"]
            position = np.asarray(model["lattice_structure"]["basis_sites"][site].get("position"), float)
            if position.shape != (3,) or not np.isfinite(position).all():
                raise ValueError("dynamics requires explicit finite fractional basis positions")
            terms,scalar=local_operator_sum(physical_local_terms(record,cell,shape,basis_count)[axis],d)
            anchor={'site':ci*basis_count+site,'position':(position+cell).tolist(),
                    'cell':list(cell),'basis_position':position.tolist()}
            if scalar:identities.append({**anchor,'value':json_safe(scalar)})
            for support,matrix in terms:
                local.append({**anchor,'sites':list(support),'matrix':pack_matrix(matrix)})
    return {"observable_id": identifier, "component": component, "operator_units": first["units"],
        "coordinate_frame": first["coordinate_frame"], "momenta": momenta.tolist(), "frequency_grid": grid.tolist(),
        "broadening": {"kind": "lorentzian", "gamma": gamma}, "local_operators": local,'identity_terms':identities,
        "measured_sites": math.prod(shape)*len(records), "site_count": n, "local_dimension": d,
        'operator_scope':'complete supplied onsite and anchored pair corrections; scalar identity separated before connected subtraction',
        "supercell_shape": list(shape), "parameters": params, "estimated_workspace_bytes": estimated}


def fourier_decomposition(plan,q):
    from common.accurate_sums import complex_fsum,complex_local_operator_sum,reciprocal_phase
    def phase(record):
        return reciprocal_phase(q,record.get('basis_position',record['position']),cell=record.get('cell'))/np.sqrt(plan['measured_sites'])
    weighted=[]
    for record in plan['local_operators']:
        weighted.append((tuple(record['sites']),phase(record)*unpack_matrix(record['matrix'])))
    # Different logical anchors can combine into a scalar only after Fourier
    # assembly. Remove it before any state contraction or connected subtraction.
    terms,scalar=complex_local_operator_sum(weighted,plan['local_dimension'])
    offsets=[phase(r)*complex(restore_complex(r['value'])) for r in plan.get('identity_terms',[])]
    return terms,complex_fsum([scalar,*offsets])


def fourier_identity(plan,q):
    return fourier_decomposition(plan,q)[1]


def fourier_terms(plan,q):
    return fourier_decomposition(plan,q)[0]


def apply_fourier_observable(plan, q, psi, *, centered=False):
    d, n = plan["local_dimension"], plan["site_count"]
    tensor = np.asarray(psi).reshape((d,)*n)
    output = np.zeros_like(tensor, dtype=complex)
    for sites,matrix in fourier_terms(plan,q):
        axes=tuple(range(len(sites)))
        local = np.moveaxis(tensor,sites,axes)
        acted = (matrix @ local.reshape(d**len(sites), -1)).reshape(local.shape)
        output += np.moveaxis(acted,axes,sites)
    if not centered:output+=fourier_identity(plan,q)*tensor
    return output.ravel()


def response_metadata(plan, backend, energy, ground_converged):
    return {"schema_version": "dynamical-response/v1", "method": backend,
        "observable_id": plan["observable_id"], "component": plan["component"],
        "spectral_density_units": plan["operator_units"] + "^2 / input_energy_unit",
        "normalization": "per_measured_site", "measured_sites": plan["measured_sites"],
        "fourier_convention": "O(q)=sum_r exp(-2pi*i*q.r) O_r/sqrt(N_measured)",
        "definition": "connected <ground|O(q)^dagger delta(omega-H+E0) O(q)|ground>",
        "frequency_grid": plan["frequency_grid"], "broadening": plan["broadening"],
        "provenance": {"supercell_shape": plan["supercell_shape"], "site_count": plan["site_count"],
            "boundary": "periodic", "ground_energy": energy, "ground_converged": ground_converged,
            "state": "one returned pure variational/eigenstate; no ground-space ensemble"},
        "parameters": plan["parameters"],'operator_scope':plan.get('operator_scope'), "limitations": ["Finite cluster at zero temperature; no thermodynamic limit.",
            "Elastic expectation is subtracted; ground-space transitions can remain at zero energy.",
            "Lorentzian weight outside the requested frequency window is not discarded or renormalized."]}


def ed_dynamical_response(plan, hamiltonian, psi, energy, ground_converged):
    result = response_metadata(plan, "full_reorthogonalized_lanczos", energy, ground_converged)
    points = []
    grid, gamma, params = np.asarray(plan["frequency_grid"]), plan["broadening"]["gamma"], plan["parameters"]
    for q in plan["momenta"]:
        applied = apply_fourier_observable(plan, q, psi,centered=True)
        mean = np.vdot(psi, applied)
        seed = applied - mean * psi
        # A numerically constant observable should not spuriously report a
        # Krylov breakdown; only exact zero seeds take the analytic shortcut.
        point = lanczos_response(lambda v: hamiltonian @ v - energy*v, seed, grid, gamma,
            max_steps=params["lanczos_steps"], tolerance=params["lanczos_tolerance"],
            convergence_tolerance=params["convergence_tolerance"])
        equal_time = max(0., float(np.vdot(applied, applied).real - abs(mean)**2))
        sum_error = abs(point["pole_weight_sum"] - equal_time)
        point["sum_rule"] = {"equal_time_connected": equal_time, "pole_weight_sum": point["pole_weight_sum"],
            "absolute_error": sum_error, "finite_grid_integral": float(_integral(point["spectral_density"], grid))}
        negative = min(point["poles"], default=0.)
        point["converged"] &= ground_converged and sum_error <= 1e-9 * max(1., equal_time) and negative >= -1e-8*max(1., abs(energy))
        points.append({"q": q, "expectation": json_safe(mean+fourier_identity(plan,q)),
                       'centered_expectation':json_safe(mean),'identity_offset':json_safe(fourier_identity(plan,q)), **point})
    result.update(q_points=points, status="ok" if all(p["converged"] for p in points) else "inconclusive")
    return result


def _time_spectrum(correlation, times, grid, gamma):
    damped = np.asarray(correlation) * np.exp(-gamma * times)
    return np.array([_integral(damped*np.exp(1j*w*times), times).real/np.pi for w in grid])


def summarize_mps_dynamics(plan, raw, energy, ground_converged):
    result = response_metadata(plan, "second_order_local_gate_mps", energy, ground_converged)
    grid, gamma = np.asarray(plan["frequency_grid"]), plan["broadening"]["gamma"]
    params = plan["parameters"]
    points = []
    if len(raw) != len(plan["momenta"]):
        raise ValueError("MPS response returned the wrong number of momenta")
    for q, data in zip(plan["momenta"], raw):
        times = np.arange(2*params["time_steps"]+1) * params["time_step"] / 2
        fine = np.array([complex(z["real"], z["imag"]) for z in data["fine_correlation"]])
        coarse = np.array([complex(z["real"], z["imag"]) for z in data["coarse_correlation"]])
        if fine.shape != times.shape or coarse.shape != times[::2].shape or not np.isfinite(fine).all() or not np.isfinite(coarse).all():
            raise ValueError("MPS response returned invalid correlation samples")
        weight = data["equal_time_connected"]
        scale = max(weight, 1e-300)
        time_error = float(np.max(abs(fine[::2] - coarse)))
        spectrum = _time_spectrum(fine, times, grid, gamma)
        coarse_spectrum = _time_spectrum(coarse, times[::2], grid, gamma)
        grid_error = float(np.max(abs(spectrum-coarse_spectrum)))
        tail_bound = weight * math.exp(-gamma*times[-1])/(np.pi*gamma)
        density_scale = max(float(np.max(abs(spectrum))), weight/(np.pi*gamma), 1e-300)
        diagnostics = data["diagnostics"]
        time_converged = bool(ground_converged and time_error <= params["convergence_tolerance"]*scale and
            diagnostics["maximum_norm_drift"] <= params["convergence_tolerance"] and
            diagnostics["maximum_energy_drift"] <= params["convergence_tolerance"]*max(1., abs(energy)) and
            diagnostics["maximum_truncation_error"] <= params["truncation_tolerance"] and
            diagnostics["seed_sum_rule_error"] <= 1e-9*max(1., weight) and
            abs(fine[0].real-weight) <= 1e-9*max(1., weight))
        spectrum_converged = bool(time_converged and grid_error+tail_bound <= params["convergence_tolerance"]*density_scale)
        centered_mean=complex(data['expectation']['real'],data['expectation']['imag'])
        # Restore the exactly separated identity for the mean, never the seed.
        scalar=fourier_identity(plan,q)
        points.append({"q": q, "times": times.tolist(), "correlation": json_safe(fine),
            "spectral_density": spectrum.tolist(), "time_evolution_converged": time_converged,
            "converged": spectrum_converged, "expectation": json_safe(centered_mean+scalar),
            'centered_expectation':json_safe(centered_mean),'identity_offset':json_safe(scalar),
            "sum_rule": {"equal_time_connected": weight, "correlation_at_zero": float(fine[0].real),
                         "finite_grid_integral": float(_integral(spectrum, grid)),
                         "scope": "C(0) is the full connected weight; finite time/frequency integral is not renormalized"},
            "diagnostics": {**diagnostics, "time_step_halving_error": time_error,
                "spectral_quadrature_refinement_error": grid_error, "omitted_time_tail_bound": tail_bound,
                "tail_bound_scope": "unitary exact evolution from the supplied variational seed"}})
    result.update(q_points=points, status="ok" if all(p["converged"] for p in points) else "inconclusive")
    result["limitations"].extend(["Second-order product-formula splitting, MPS truncation and finite time window are numerical approximations.",
        "Step halving, norm/energy drift and discarded norm gate convergence; nonadjacent gates restore MPS site ordering.",
        "The broadened spectrum additionally requires time quadrature refinement and an exponential tail bound."])
    return result
