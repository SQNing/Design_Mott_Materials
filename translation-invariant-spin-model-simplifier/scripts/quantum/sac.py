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


def _whiten(kernel, values, errors, covariance=None):
    """Return (design, target) with the noise metric applied.

    With diagonal errors this divides by ``errors``; with a full covariance
    matrix ``C`` it multiplies by the inverse Cholesky factor of ``C`` so that
    the residual chi^2 is ``r^T C^{-1} r``.
    """
    if covariance is None:
        return kernel / errors[:, None], values / errors
    covariance = np.asarray(covariance, dtype=float)
    if covariance.shape != (len(values), len(values)):
        raise ValueError("covariance must be a square matrix matching the data length")
    jitter = 1e-10 * float(np.trace(covariance)) / len(values)
    factor = np.linalg.cholesky(covariance + jitter * np.eye(len(values)))
    inverse = np.linalg.solve(factor, np.eye(len(values)))
    return inverse @ kernel, inverse @ values


def estimate_covariance(runs):
    """Sample covariance across independent (nrun, ntau) QMC data sets.

    A small shrinkage towards the diagonal keeps the matrix positive definite
    when the number of runs is only moderately larger than ``ntau``.
    """
    runs = np.asarray(runs, dtype=float)
    if runs.ndim != 2 or runs.shape[0] < 2:
        raise ValueError("estimate_covariance needs a (nrun >= 2, ntau) array")
    covariance = np.cov(runs, rowvar=False)
    diagonal = np.diag(np.diag(covariance))
    shrinkage = 1.0 / max(runs.shape[0], 1)
    covariance = (1.0 - shrinkage) * covariance + shrinkage * diagonal
    return covariance


def _best_weights(design, target):
    """Non-negative least-squares weights for fixed delta positions."""
    weights, _residual = scipy.optimize.nnls(design, target)
    return weights


def _chi_square_for(kernel, positions, weights, values, errors):
    prediction = kernel[:, positions] @ weights
    residual = (prediction - values) / errors
    return float(np.dot(residual, residual))


def sac_solve(tau, values, errors, omega_grid, beta, n_delta=None,
              n_anneal=40, sweeps_per_anneal=40, n_samples=2000, n_thermalize=200,
              seed=0, theta_start=None, theta_end=0.05, covariance=None):
    """Sample ``A(omega) >= 0`` reproducing ``G(tau)`` within the noise model.

    The amplitudes are optimized exactly (non-negative least squares) for each
    configuration of delta positions, so the Metropolis walk only explores the
    positions.  Only the final (lowest-temperature) annealing stage is used for
    the reported spectrum -- the "Sandvik isotherm": after annealing we
    equilibrate ``n_thermalize`` sweeps at ``theta_end`` and then average
    ``n_samples`` consecutive sweeps, instead of mixing intermediate anneal
    temperatures into the average.

    ``errors`` is the diagonal noise (per tau point); pass ``covariance`` (a
    full ``ntau x ntau`` matrix, e.g. from :func:`estimate_covariance`) to use
    the correlated chi^2 ``r^T C^{-1} r`` instead.
    """
    tau = np.asarray(tau, dtype=float)
    values = np.asarray(values, dtype=float)
    errors = np.asarray(errors, dtype=float)
    omega_grid = np.asarray(omega_grid, dtype=float)
    if not (len(tau) == len(values) == len(errors)):
        raise ValueError("tau, values and errors must have the same length")
    if covariance is None and (np.any(errors <= 0) or not np.all(np.isfinite(errors))):
        raise ValueError("errors must be positive and finite")
    if np.any(np.diff(omega_grid) <= 0) or len(omega_grid) < 4:
        raise ValueError("omega_grid must be strictly increasing with >= 4 points")
    n_omega = len(omega_grid)
    n_delta = int(n_delta or min(n_omega, max(8, len(tau))))
    n_delta = max(2, min(n_delta, n_omega))

    kernel = bosonic_kernel(tau, omega_grid, beta)
    design, target = _whiten(kernel, values, errors, covariance)

    rng = np.random.default_rng(seed)
    positions = np.sort(rng.choice(n_omega, size=n_delta, replace=False))
    weights = _best_weights(design[:, positions], target)
    current_energy = float(np.sum((design[:, positions] @ weights - target) ** 2))
    if theta_start is None:
        theta_start = max(2.0, current_energy / max(len(values), 1))
    schedule = np.geomspace(max(theta_start, theta_end), theta_end, n_anneal)
    anneal_acceptance = []

    def metropolize(theta, sweeps, record=False):
        nonlocal positions, weights, current_energy
        accepted = 0
        snapshots = []
        for _sweep in range(sweeps):
            index = int(rng.integers(n_delta))
            old_position = positions[index]
            new_position = int(rng.integers(n_omega))
            if new_position == old_position:
                trial_energy = current_energy
            else:
                positions[index] = new_position
                trial_weights = _best_weights(design[:, positions], target)
                trial_energy = float(np.sum((design[:, positions] @ trial_weights - target) ** 2))
                delta = trial_energy - current_energy
                if delta <= 0.0 or rng.random() < math.exp(-delta / (2.0 * theta)):
                    current_energy = trial_energy
                    weights = trial_weights
                    accepted += 1
                else:
                    positions[index] = old_position
            if record:
                histogram = np.zeros(n_omega)
                np.add.at(histogram, positions, weights)
                snapshots.append(histogram)
        return accepted, snapshots

    for theta in schedule:
        accepted, _ = metropolize(theta, sweeps_per_anneal)
        anneal_acceptance.append(accepted / max(sweeps_per_anneal, 1))
    metropolize(theta_end, n_thermalize)
    _, samples = metropolize(theta_end, n_samples, record=True)
    if samples:
        stacked = np.asarray(samples, dtype=float)
        amplitude = stacked.mean(axis=0)
        amplitude_stderr = stacked.std(axis=0, ddof=1) / math.sqrt(len(samples))
    else:
        amplitude = np.zeros(n_omega)
        amplitude_stderr = np.zeros(n_omega)
    prediction = forward_spectrum(tau, omega_grid, amplitude, beta)
    if covariance is None:
        final_chi2 = float(np.sum(((prediction - values) / errors) ** 2))
    else:
        inverse = np.linalg.inv(np.asarray(covariance, dtype=float))
        residual = prediction - values
        final_chi2 = float(residual @ inverse @ residual)
    return {
        "omega": omega_grid.tolist(),
        "amplitude": amplitude.tolist(),
        "prediction": prediction.tolist(),
        "data": values.tolist(),
        "chi_square": final_chi2,
        "chi_square_per_point": final_chi2 / len(values),
        "n_delta": n_delta,
        "theta_schedule": schedule.tolist(),
        "acceptance": anneal_acceptance,
        "n_samples": len(samples),
        "amplitude_stderr": amplitude_stderr.tolist(),
    }


def maxent_solve(tau, values, errors, omega_grid, beta, default=None,
                 alpha_schedule=None, target_chi2=None, covariance=None):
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
    scaled_kernel, scaled_data = _whiten(kernel, values, errors, covariance)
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
