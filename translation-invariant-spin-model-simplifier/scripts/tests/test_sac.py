"""Stochastic analytic continuation: kernel conventions and peak recovery."""

import sys
from pathlib import Path

import numpy as np

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))

from quantum.sac import bosonic_kernel, forward_spectrum, sac_solve


def test_kernel_is_symmetric_in_tau():
    beta = 4.0
    tau = np.array([0.0, 0.5, 1.999, 2.5, 3.8])
    omega = np.array([0.1, 1.0, 3.0])
    kernel = bosonic_kernel(tau, omega, beta)
    reflected = bosonic_kernel(beta - tau, omega, beta)
    assert np.allclose(kernel, reflected, atol=1e-10)


def test_delta_spectrum_forward_transform():
    beta = 5.0
    tau = np.linspace(0.0, beta, 11)
    omega = np.array([0.5, 2.0, 3.5])
    amplitude = np.array([0.3, 0.0, 0.2])
    values = forward_spectrum(tau, omega, amplitude, beta)
    expected = 0.3 * bosonic_kernel(tau, omega, beta)[:, 0] + \
        0.2 * bosonic_kernel(tau, omega, beta)[:, 2]
    assert np.allclose(values, expected)


def test_sac_recovers_two_well_resolved_peaks():
    beta, ntau = 10.0, 40
    tau = np.arange(ntau) * beta / ntau
    omega = np.linspace(0.02, 6.0, 301)
    spectrum = np.zeros_like(omega)
    spectrum[np.argmin(np.abs(omega - 0.5))] = 0.3
    spectrum[np.argmin(np.abs(omega - 3.0))] = 0.2
    values = forward_spectrum(tau, omega, spectrum, beta)
    rng = np.random.default_rng(3)
    errors = 1e-3 * np.abs(values) + 1e-6
    data = values + rng.normal(0.0, errors)
    result = sac_solve(tau, data, errors, omega, beta, seed=1, n_delta=10,
                       n_anneal=50, sweeps_per_anneal=200, n_samples=4000,
                       theta_end=0.02)
    amplitude = np.asarray(result["amplitude"])
    smoothed = np.convolve(amplitude, np.exp(-0.5 * (np.arange(-20, 21) / 8.0) ** 2),
                           mode="same")
    peaks = [omega[i] for i in range(1, len(omega) - 1)
             if smoothed[i] > smoothed[i - 1] and smoothed[i] > smoothed[i + 1]
             and smoothed[i] > 0.08 * smoothed.max()]
    assert len(peaks) == 2
    assert abs(peaks[0] - 0.5) < 0.2
    assert abs(peaks[1] - 3.0) < 0.3
    assert result["chi_square_per_point"] < 4.0
    assert abs(sum(amplitude) - 0.5) < 0.1


def test_sac_rejects_bad_inputs():
    omega = np.linspace(0.1, 2.0, 8)
    tau = np.array([0.0, 0.5, 1.0])
    values = np.ones(3)
    try:
        sac_solve(tau, values, np.zeros(3), omega, 2.0)
    except ValueError:
        pass
    else:
        raise AssertionError("zero errors must be rejected")
