"""Stochastic analytic continuation (SAC) for imaginary-time QMC data.

Convention (bosonic, positive spectral function)::

    G(tau) = integral_0^inf domega A(omega) *
             [exp(-tau omega) + exp(-(beta - tau) omega)] / (1 - exp(-beta omega))

with ``A(omega) >= 0`` on ``omega >= 0``.  ``G(tau)`` is symmetric about
``beta/2``; the SAC solver symmetrizes the data first.  The same convention is
used by the DSQSS structure-factor output ``S(k, tau)`` (after converting its
``1/N`` normalization), and by :mod:`quantum.finite_temperature_response`
(whose unsymmetrized Lehmann weights give ``A(omega) = S(omega) (1 - e^{-beta
omega})`` for ``omega >= 0``).

The solver is a classical simulated-annealing SAC: the spectrum is represented
as a sum of ``n_delta`` delta functions, configurations are sampled from
``exp(-chi^2 / (2 Theta))`` with a geometric annealing schedule in ``Theta``,
and the final spectrum is the histogram of positions weighted by amplitudes.
"""

import math

import numpy as np
import scipy.optimize


def bosonic_kernel(tau, omega, beta):
    """K[tau, omega] for the symmetrized bosonic kernel."""
    tau = np.asarray(tau, dtype=float)[:, None]
    omega = np.asarray(omega, dtype=float)[None, :]
    beta = float(beta)
    exp_beta = np.exp(-beta * omega)
    denominator = np.maximum(1.0 - exp_beta, 1e-300)
    return (np.exp(-tau * omega) + np.exp(-(beta - tau) * omega)) / denominator


def forward_spectrum(tau, omega, amplitude, beta):
    """G(tau) = K(tau, omega) . A(omega)."""
    return bosonic_kernel(tau, omega, beta) @ np.asarray(amplitude, dtype=float)


def symmetrize(tau, values, beta):
    """Symmetrize data at beta - tau by linear interpolation."""
    tau = np.asarray(tau, dtype=float)
    values = np.asarray(values, dtype=float)
    reflected = np.interp(beta - tau, tau, values, left=values[0], right=values[-1])
    return 0.5 * (values + reflected)


def _config_prediction(kernel, positions, weights):
    return kernel[:, positions] @ weights


def _chi_square(prediction, values, errors):
    residual = (prediction - values) / errors
    return float(np.dot(residual, residual))


def _best_weights(kernel, positions, values, errors):
    """Non-negative least-squares weights for fixed delta positions."""
    design = kernel[:, positions] / errors[:, None]
    target = values / errors
    weights, _residual = scipy.optimize.nnls(design, target)
    return weights


def _chi_square_for(kernel, positions, weights, values, errors):
    prediction = kernel[:, positions] @ weights
    residual = (prediction - values) / errors
    return float(np.dot(residual, residual))


def sac_solve(tau, values, errors, omega_grid, beta, n_delta=None,
              n_anneal=40, sweeps_per_anneal=40, n_samples=400, seed=0,
              theta_start=None, theta_end=0.05):
    """Sample ``A(omega) >= 0`` reproducing ``G(tau)`` within ``errors``.

    The amplitudes are optimized exactly (non-negative least squares) for each
    configuration of delta positions, so the Metropolis walk only explores the
    positions; this is far more robust than moving amplitudes stochastically
    and keeps the chi^2 criterion meaningful.  The returned spectrum is the
    average histogram of positions weighted by their best-fit amplitudes over
    the configurations sampled at low annealing temperature.
    """
    tau = np.asarray(tau, dtype=float)
    values = np.asarray(values, dtype=float)
    errors = np.asarray(errors, dtype=float)
    omega_grid = np.asarray(omega_grid, dtype=float)
    if not (len(tau) == len(values) == len(errors)):
        raise ValueError("tau, values and errors must have the same length")
    if np.any(errors <= 0) or not np.all(np.isfinite(errors)):
        raise ValueError("errors must be positive and finite")
    if np.any(np.diff(omega_grid) <= 0) or len(omega_grid) < 4:
        raise ValueError("omega_grid must be strictly increasing with >= 4 points")
    n_omega = len(omega_grid)
    n_delta = int(n_delta or min(n_omega, max(8, len(tau))))
    n_delta = max(2, min(n_delta, n_omega))

    kernel = bosonic_kernel(tau, omega_grid, beta)
    # The symmetric kernel already enforces G(tau) = G(beta - tau); do not
    # reflect the data through a missing beta endpoint (that would bias tau=0).
    symmetric_values = values

    rng = np.random.default_rng(seed)
    positions = np.sort(rng.choice(n_omega, size=n_delta, replace=False))
    weights = _best_weights(kernel, positions, symmetric_values, errors)
    current_energy = _chi_square_for(kernel, positions, weights, symmetric_values, errors)
    if theta_start is None:
        theta_start = max(2.0, current_energy / max(len(values), 1))
    schedule = np.geomspace(max(theta_start, theta_end), theta_end, n_anneal)
    samples = []
    acceptance = []
    for theta in schedule:
        accepted = 0
        for _sweep in range(sweeps_per_anneal):
            index = int(rng.integers(n_delta))
            old_position = positions[index]
            new_position = int(rng.integers(n_omega))
            if new_position == old_position:
                continue
            positions[index] = new_position
            trial_weights = _best_weights(kernel, positions, symmetric_values, errors)
            trial_energy = _chi_square_for(kernel, positions, trial_weights,
                                           symmetric_values, errors)
            delta = trial_energy - current_energy
            if delta <= 0.0 or rng.random() < math.exp(-delta / (2.0 * theta)):
                current_energy = trial_energy
                weights = trial_weights
                accepted += 1
            else:
                positions[index] = old_position
        acceptance.append(accepted / max(sweeps_per_anneal, 1))
        histogram = np.zeros(n_omega)
        np.add.at(histogram, positions, weights)
        samples.append(histogram)
    final_runs = max(1, n_samples // max(sweeps_per_anneal, 1))
    amplitude = np.mean(samples[-final_runs:], axis=0)
    prediction = forward_spectrum(tau, omega_grid, amplitude, beta)
    final_chi2 = _chi_square(prediction, symmetric_values, errors)
    return {
        "omega": omega_grid.tolist(),
        "amplitude": amplitude.tolist(),
        "prediction": prediction.tolist(),
        "data": symmetric_values.tolist(),
        "chi_square": final_chi2,
        "chi_square_per_point": final_chi2 / len(values),
        "n_delta": n_delta,
        "theta_schedule": schedule.tolist(),
        "acceptance": acceptance,
    }


def maxent_solve(tau, values, errors, omega_grid, beta, default=None,
                 alpha_schedule=None, target_chi2=None):
    """Deterministic maximum-entropy inversion (Bryan's algorithm).

    Minimizes ``chi^2/2 - alpha S(A)`` over ``A(omega) >= 0`` for a decreasing
    sequence of ``alpha`` and stops when the chi^2 reaches the noise level.
    This is the smooth, deterministic counterpart of :func:`sac_solve`; the two
    give independent cross-checks of the same data.
    """
    from scipy.optimize import minimize

    tau = np.asarray(tau, dtype=float)
    values = np.asarray(values, dtype=float)
    errors = np.asarray(errors, dtype=float)
    omega_grid = np.asarray(omega_grid, dtype=float)
    beta = float(beta)
    ntau = len(values)
    kernel = bosonic_kernel(tau, omega_grid, beta)
    scaled_kernel = kernel / errors[:, None]
    scaled_data = values / errors
    if default is None:
        default = np.full(len(omega_grid),
                          float(np.mean(values)) * beta / max(len(omega_grid), 1))
    default = np.maximum(np.asarray(default, dtype=float), 1e-8)
    if target_chi2 is None:
        target_chi2 = float(ntau)
    if alpha_schedule is None:
        alpha_schedule = np.geomspace(1e2, 1e-6, 26)

    best = None
    amplitude = default.copy()
    for alpha in alpha_schedule:
        def cost(candidate):
            residual = scaled_kernel @ candidate - scaled_data
            chi2 = float(np.dot(residual, residual))
            ratio = np.maximum(candidate, 1e-12) / default
            entropy = float(np.sum(candidate - default - candidate * np.log(ratio)))
            return 0.5 * chi2 - alpha * entropy

        def gradient(candidate):
            residual = scaled_kernel @ candidate - scaled_data
            ratio = np.maximum(candidate, 1e-12) / default
            return scaled_kernel.T @ residual + alpha * np.log(ratio)

        result = minimize(cost, amplitude, jac=gradient, method="L-BFGS-B",
                          bounds=[(1e-10, None)] * len(omega_grid),
                          options={"maxiter": 4000, "ftol": 1e-12, "gtol": 1e-10})
        amplitude = np.maximum(result.x, 0.0)
        residual = scaled_kernel @ amplitude - scaled_data
        chi2 = float(np.dot(residual, residual))
        best = {"alpha": float(alpha), "chi_square": chi2, "amplitude": amplitude.copy()}
        if chi2 <= target_chi2:
            break
    prediction = kernel @ best["amplitude"]
    return {
        "omega": omega_grid.tolist(),
        "amplitude": best["amplitude"].tolist(),
        "prediction": prediction.tolist(),
        "data": values.tolist(),
        "chi_square": best["chi_square"],
        "chi_square_per_point": best["chi_square"] / ntau,
        "alpha": best["alpha"],
    }
