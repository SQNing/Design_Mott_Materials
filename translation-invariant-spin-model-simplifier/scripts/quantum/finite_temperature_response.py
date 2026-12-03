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
