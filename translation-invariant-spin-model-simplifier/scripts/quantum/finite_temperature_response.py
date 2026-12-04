"""Exact finite-temperature Lehmann response on retained-local clusters.

Definition (unsymmetrized spectral function):

    S(q, omega, T) = (1/Z) sum_{n,m} e^{-beta E_n}
                     |<m| O(q) |n>|^2 delta(omega - (E_m - E_n))

with ``O(q) = sum_j exp(-2 pi i q . r_j) O_j`` built by the same Fourier
machinery as the zero-temperature response (including anchored bond
corrections).  The exact detailed-balance statement is

    S(-q, -omega, T) = exp(-beta omega) S(q, omega, T)

because ``O(q)^dagger = O(-q)``.  A Hermitian ``O(q)`` (e.g. at q = 0, or a
real operator on an inversion-symmetric cluster) reduces it to the textbook
``S(q, -omega) = exp(-beta omega) S(q, omega)``.  The pole weights satisfy the
identity exactly (machine precision).  A Lorentzian-broadened spectrum does
*not* preserve it at finite gamma -- tails from both signs overlap -- so the
returned broadened ratio is diagnostic only; for a physical comparison bin the
pole weights, or take gamma well below the level spacing before broadening.

The cluster is diagonalized densely, so the cost is O(dimension^3) and the
request enforces an explicit dimension cap instead of silently truncating the
Boltzmann sum.
"""

import math

import numpy as np


def _lorentzian(grid, center, gamma):
    return (gamma / math.pi) / ((grid - center) ** 2 + gamma ** 2)


def _broaden(grid, weights, offsets, gamma, cutoff=1e-12):
    spectrum = np.zeros_like(grid)
    scale = float(np.max(np.abs(weights))) if len(weights) else 0.0
    for weight, offset in zip(weights, offsets):
        if abs(weight) <= cutoff * max(scale, 1e-300):
            continue
        spectrum += weight * _lorentzian(grid, offset, gamma)
    return spectrum


def finite_temperature_response(model, request):
    from quantum.dynamical_response import apply_fourier_observable, prepare_dynamics
    from quantum.retained_ed import LocalHamiltonian, prepare_retained_ed

    settings = request.get("response") or request
    shape = [int(x) for x in settings["supercell_shape"]]
    temperatures = [float(t) for t in settings["temperatures"]]
    momenta = np.asarray(settings["momenta"], float)
    grid = np.asarray(settings["frequency_grid"], float)
    if momenta.ndim != 2 or momenta.shape[1] != 3 or not len(momenta):
        raise ValueError("response momenta must be a nonempty Nx3 array")
    if grid.ndim != 1 or len(grid) < 2 or np.any(np.diff(grid) <= 0):
        raise ValueError("response frequency_grid must be strictly increasing")
    broadening = settings.get("broadening") or {"kind": "lorentzian", "gamma": 0.1}
    if broadening.get("kind") != "lorentzian":
        raise ValueError("only lorentzian broadening is supported")
    gamma = float(broadening["gamma"])
    memory = float(settings.get("max_memory_mb", 2048))
    cap = int(settings.get("max_dimension", 512))

    prep = {"supercell_shape": shape, "max_memory_mb": memory, "observables": []}
    if "observable_components" in settings:
        prep["observable_components"] = list(settings["observable_components"])
    cluster = prepare_retained_ed(model, prep)
    dimension = cluster.dimension
    if dimension > cap:
        raise ValueError(
            f"finite-temperature Lehmann needs dimension <= {cap} (got {dimension}); "
            "use a smaller supercell or the Lanczos/TPQ route")

    hamiltonian = LocalHamiltonian(cluster)
    dense = hamiltonian.toarray()
    hermitian_error = float(np.max(np.abs(dense - dense.conj().T)))
    if hermitian_error > 1e-10:
        raise ValueError("retained Hamiltonian is not Hermitian")
    eigenvalues, eigenvectors = np.linalg.eigh((dense + dense.conj().T) / 2)
    ground = float(eigenvalues[0])
    energies = eigenvalues - ground
    dimension = len(energies)

    dynamics = {
        "observable_id": settings.get("observable_id", "magnetic_moment"),
        "component": settings.get("component", "z"),
        "momenta": momenta.tolist(),
        "frequency_grid": grid.tolist(),
        "broadening": {"kind": "lorentzian", "gamma": gamma},
        "lanczos_steps": 1,
    }
    plan = prepare_dynamics(model, {"supercell_shape": shape, "max_memory_mb": memory,
                                    "dynamics": dynamics}, backend="ed", dimension=dimension)

    def amplitudes(q):
        actions = np.empty((dimension, dimension), complex)
        for n in range(dimension):
            actions[:, n] = apply_fourier_observable(plan, q, eigenvectors[:, n])
        return eigenvectors.conj().T @ actions

    results = []
    for q in momenta:
        amp_q = amplitudes(q)
        amp_minus = amplitudes(-q)
        omega = energies[None, :] - energies[:, None]  # omega[n, m] = E_m - E_n
        weight_q = np.abs(amp_q) ** 2
        weight_minus = np.abs(amp_minus) ** 2
        per_temperature = []
        for temperature in temperatures:
            beta = 1.0 / temperature
            boltzmann = np.exp(-beta * energies)
            probabilities = boltzmann / boltzmann.sum()
            weights_flat = (probabilities[:, None] * weight_q).ravel()
            spectrum = _broaden(grid, weights_flat, omega.ravel(), gamma)
            poles = [{"omega": float(o), "weight": float(wt)}
                     for o, wt in zip(omega.ravel(), weights_flat) if wt > 0.0]
            spectrum_minus = _broaden(grid, (probabilities[:, None] * weight_minus).ravel(),
                                      (-omega).ravel(), gamma)
            # Exact detailed balance reduces to the conjugate symmetry of the
            # Fourier operator, W_{-q}[n,m] = W_q[m,n] (O(-q) = O(q)^dagger),
            # together with p_m = p_n exp(-beta omega_mn); both are exact.
            connected = weight_q > 1e-12 * max(float(weight_q.max()), 1e-300)
            pairs = np.argwhere(connected)
            worst = 0.0
            for n, m in pairs[:4000]:
                reference = weight_q[m, n]
                if reference <= 0.0:
                    continue
                worst = max(worst, abs(weight_minus[n, m] - reference) / reference)
            # Broadened detailed balance away from the q=0 elastic line.  This
            # is diagnostic: a Lorentzian broadening is not detailed-balance
            # preserving, so a deviation here is expected, not a bug.
            mask = (np.abs(grid) > 3 * gamma) & (spectrum > 1e-9 * max(spectrum.max(), 1e-300))
            if np.any(mask):
                ratio = spectrum_minus[mask] / np.maximum(
                    spectrum[mask] * np.exp(-beta * grid[mask]), 1e-300)
                broadened_error = float(np.max(np.abs(ratio - 1.0)))
            else:
                broadened_error = None
            per_temperature.append({
                "temperature": temperature,
                "pole_detailed_balance_max_relative_error": worst,
                "broadened_detailed_balance_max_relative_error": broadened_error,
                "spectrum": spectrum.tolist(),
                "poles": poles,
                "spectrum_at_minus_q_negated": spectrum_minus.tolist(),
                "thermodynamic_weight": float(np.sum(probabilities[:, None] * weight_q,
                                                     axis=0).sum()),
            })
        results.append({"q": list(map(float, q)), "temperatures": per_temperature})

    return {
        "status": "ok",
        "definition": "unsymmetrized Lehmann S(q,omega,T); detailed balance S(-q,-w)=exp(-beta w)S(q,w)",
        "supercell_shape": shape,
        "site_count": cluster.site_count,
        "dimension": dimension,
        "ground_energy": ground,
        "frequency_grid": grid.tolist(),
        "broadening": {"kind": "lorentzian", "gamma": gamma},
        "observable_id": dynamics["observable_id"],
        "component": dynamics["component"],
        "q_points": results,
    }


def _complex_broaden(grid, weights, offsets, gamma, cutoff=1e-12):
    """Lorentzian broadening for complex weights (returns complex spectrum)."""
    weights = np.asarray(weights, dtype=complex)
    if not len(weights):
        return np.zeros_like(grid, dtype=complex)
    scale = float(np.max(np.abs(weights)))
    real = _broaden(grid, np.ascontiguousarray(weights.real), offsets, gamma, cutoff)
    imag = _broaden(grid, np.ascontiguousarray(weights.imag), offsets, gamma, cutoff)
    return real + 1j * imag if scale > 0 else np.zeros_like(grid, dtype=complex)


def finite_temperature_tensor_response(model, request):
    """Exact finite-temperature spectral tensor S^{ab}(q, omega, T).

    Unlike :func:`finite_temperature_response`, which returns one component
    spectrum at a time, this function returns the full 3x3 (or ``components``
    sized) tensor, including the off-diagonal cross terms ``a != b``.  The
    unsymmetrized Lehmann definition is

        S^{ab}(q, omega, T) = (1/Z) sum_{n,m} e^{-beta E_n}
            <n|O_a(q)|m> <m|O_b(-q)|n> delta(omega - (E_m - E_n))

    with ``O_a(q) = sum_j exp(-2 pi i q . r_j) O_a,j``.  The diagonal entries
    are real and non-negative; the off-diagonal entries are generally complex
    Hermitian conjugates of each other and only their symmetric contraction
    with a real polarization projector is measurable.  The INS transverse
    intensity is

        S_perp(q, omega) = sum_{a,b} (delta_ab - qhat_a qhat_b) S^{ab}(q,omega),

    which is real and non-negative for the exact (unbroadened) spectrum.

    The response is broadened with the same Lorentzian convention as
    :func:`finite_temperature_response`.
    """
    from quantum.dynamical_response import apply_fourier_observable, prepare_dynamics
    from quantum.retained_ed import LocalHamiltonian, prepare_retained_ed

    settings = request.get("response") or request
    shape = [int(x) for x in settings["supercell_shape"]]
    temperatures = [float(t) for t in settings["temperatures"]]
    momenta = np.asarray(settings["momenta"], float)
    grid = np.asarray(settings["frequency_grid"], float)
    components = [str(c) for c in settings.get("components", ["x", "y", "z"])]
    if len(set(components)) != len(components) or not components:
        raise ValueError("components must be a nonempty list of distinct component names")
    if momenta.ndim != 2 or momenta.shape[1] != 3 or not len(momenta):
        raise ValueError("response momenta must be a nonempty Nx3 array")
    if grid.ndim != 1 or len(grid) < 2 or np.any(np.diff(grid) <= 0):
        raise ValueError("response frequency_grid must be strictly increasing")
    broadening = settings.get("broadening") or {"kind": "lorentzian", "gamma": 0.1}
    if broadening.get("kind") != "lorentzian":
        raise ValueError("only lorentzian broadening is supported")
    gamma = float(broadening["gamma"])
    memory = float(settings.get("max_memory_mb", 2048))
    cap = int(settings.get("max_dimension", 512))

    prep = {"supercell_shape": shape, "max_memory_mb": memory, "observables": []}
    if "observable_components" in settings:
        prep["observable_components"] = list(settings["observable_components"])
    cluster = prepare_retained_ed(model, prep)
    dimension = cluster.dimension
    if dimension > cap:
        raise ValueError(
            "finite-temperature tensor Lehmann needs dimension <= %d (got %d); "
            "use a smaller supercell or the Lanczos/TPQ route" % (cap, dimension))

    hamiltonian = LocalHamiltonian(cluster)
    dense = hamiltonian.toarray()
    if float(np.max(np.abs(dense - dense.conj().T))) > 1e-10:
        raise ValueError("retained Hamiltonian is not Hermitian")
    eigenvalues, eigenvectors = np.linalg.eigh((dense + dense.conj().T) / 2)
    ground = float(eigenvalues[0])
    energies = eigenvalues - ground
    dimension = len(energies)
    omega = energies[None, :] - energies[:, None]

    observable_id = settings.get("observable_id", "magnetic_moment")
    plans = {}
    for component in components:
        dynamics = {
            "observable_id": observable_id,
            "component": component,
            "momenta": momenta.tolist(),
            "frequency_grid": grid.tolist(),
            "broadening": {"kind": "lorentzian", "gamma": gamma},
            "lanczos_steps": 1,
        }
        plans[component] = prepare_dynamics(
            model, {"supercell_shape": shape, "max_memory_mb": memory,
                    "dynamics": dynamics}, backend="ed", dimension=dimension)

    def amplitudes(plan, q):
        actions = np.empty((dimension, dimension), complex)
        for n in range(dimension):
            actions[:, n] = apply_fourier_observable(plan, q, eigenvectors[:, n])
        return eigenvectors.conj().T @ actions

    results = []
    for q in momenta:
        amps = {component: amplitudes(plans[component], q) for component in components}
        per_temperature = []
        for temperature in temperatures:
            beta = 1.0 / temperature
            boltzmann = np.exp(-beta * energies)
            probabilities = boltzmann / boltzmann.sum()
            tensor = {}
            for first in components:
                for second in components:
                    weights = probabilities[:, None] * amps[first] * np.conj(amps[second])
                    tensor[first + second] = _complex_broaden(
                        grid, weights.ravel(), omega.ravel(), gamma)
            diagonal_only = sum(tensor[c + c] for c in components).real
            per_temperature.append({
                "temperature": temperature,
                "tensor": {key: spectrum.tolist() for key, spectrum in tensor.items()},
                "diagonal_only_sum": diagonal_only.tolist(),
                "thermodynamic_weight": {
                    key: float(np.sum(np.asarray(spectrum.real) * (grid[1] - grid[0])))
                    for key, spectrum in tensor.items()},
            })
        results.append({"q": list(map(float, q)), "temperatures": per_temperature})

    return {
        "status": "ok",
        "definition": ("unsymmetrized Lehmann spectral tensor S^{ab}(q,omega,T); "
                       "off-diagonal a!=b entries included; diagonal entries are "
                       "real non-negative, S_perp = Tr((1-q q^T) S)"),
        "supercell_shape": shape,
        "site_count": cluster.site_count,
        "dimension": dimension,
        "ground_energy": ground,
        "frequency_grid": grid.tolist(),
        "broadening": {"kind": "lorentzian", "gamma": gamma},
        "observable_id": observable_id,
        "components": components,
        "q_points": results,
    }
