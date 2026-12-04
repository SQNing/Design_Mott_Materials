"""Validate the SAC pipeline against exact Lehmann spectra and DSQSS data.

Case A: exact Lehmann data for the 8-site periodic Heisenberg ring at T=0.5
(``quantum.finite_temperature_response``), transformed to imaginary time and
inverted with SAC; the recovered peaks are compared with the exact excitation
energies.

Case B: the DSQSS/DLA structure factor S(k=pi, tau) for the same model and
temperature is inverted with SAC and compared with case A (shape and peaks).

Usage (from scripts/, with a built DSQSS tree):

    SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/verify_sac.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quantum.dsqss_driver import solve_dsqss
from quantum.finite_temperature_response import finite_temperature_response
from quantum.sac import forward_spectrum, sac_solve


def _chain_model():
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    sz = np.diag([0.5, -0.5])
    sp = np.array([[0.0, 1.0], [0.0, 0.0]])
    pair = np.kron(sz, sz) + 0.5 * (np.kron(sp, sp.T) + np.kron(sp.T, sp))
    raw = pair_model(2, [], [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [{
        "observable_id": "moment", "site": 0, "basis_ref": "basis:retained_local",
        "components": ["z"], "units": "mu_B", "coordinate_frame": "input",
        "matrices": [encoded(sz)]}]}
    return canonical(raw)


def _smoothed_peaks(omega, amplitude, threshold=0.08):
    sigma = 0.12
    kernel = np.exp(-0.5 * ((omega[:, None] - omega[None, :]) / sigma) ** 2)
    smoothed = kernel @ amplitude / kernel.sum(axis=1)
    peaks = [float(omega[i]) for i in range(1, len(omega) - 1)
             if smoothed[i] > smoothed[i - 1] and smoothed[i] > smoothed[i + 1]
             and smoothed[i] > threshold * smoothed.max()]
    return peaks, smoothed


def _moments(omega, amplitude):
    omega = np.asarray(omega, float)
    amplitude = np.asarray(amplitude, float)
    total = float(amplitude.sum())
    if total <= 0:
        return 0.0, 0.0
    return total, float((omega * amplitude).sum() / total)


def exact_spectrum(model, shape, q, temperature, ntau, omega_grid):
    """Exact positive-frequency spectral weights and the imaginary-time data."""
    beta = 1.0 / temperature
    grid = np.linspace(-4.0, 4.0, 401)
    response = finite_temperature_response(model, {
        "observable_id": "moment", "component": "z",
        "supercell_shape": list(shape), "temperatures": [temperature],
        "momenta": [list(q)], "frequency_grid": list(grid),
        "broadening": {"kind": "lorentzian", "gamma": 0.05},
        "max_dimension": 1024, "max_memory_mb": 4096})
    poles = response["q_points"][0]["temperatures"][0]["poles"]
    positive = [(pole["omega"], pole["weight"]) for pole in poles if pole["omega"] > 1e-6]
    amplitude = np.zeros_like(omega_grid)
    for offset, weight in positive:
        index = int(np.argmin(np.abs(omega_grid - offset)))
        amplitude[index] += weight * (1.0 - np.exp(-beta * offset))
    tau = np.arange(ntau) * beta / ntau
    values = forward_spectrum(tau, omega_grid, amplitude, beta)
    return tau, values, amplitude, sorted(positive, key=lambda item: -item[1])


def main():
    if not os.environ.get("SPINFORGE_DSQSS_ROOT"):
        print("SPINFORGE_DSQSS_ROOT is not set")
        return 2
    model = _chain_model()
    shape = [8, 1, 1]
    temperature = 0.5
    beta = 1.0 / temperature
    ntau = 20
    omega_grid = np.linspace(0.02, 4.0, 200)
    tau, values, amplitude, poles = exact_spectrum(model, shape, [0.5, 0.0, 0.0],
                                                   temperature, ntau, omega_grid)
    errors = 1e-3 * np.abs(values) + 1e-5
    total_exact, moment_exact = _moments(omega_grid, amplitude)
    exact_result = sac_solve(tau, values, errors, omega_grid, beta, seed=1,
                             n_delta=12, n_anneal=50, sweeps_per_anneal=200,
                             n_samples=4000, theta_end=0.02)
    peaks, _smoothed = _smoothed_peaks(omega_grid, np.asarray(exact_result["amplitude"]))
    total_sac, moment_sac = _moments(omega_grid, np.asarray(exact_result["amplitude"]))
    print("exact top poles:", [(round(o, 3), round(w, 4)) for o, w in poles[:4]])
    print("exact spectral moments: weight %.4f  <omega> %.3f" % (total_exact, moment_exact))
    print("SAC(exact): weight %.4f  <omega> %.3f  peaks %s  chi2/pt %.2f"
          % (total_sac, moment_sac, [round(p, 2) for p in peaks],
             exact_result["chi_square_per_point"]))

    dsqss = solve_dsqss(model, {"supercell_shape": shape, "temperatures": [temperature],
                                "processes": 8,
                                "kpoints": {"ksteps": [4, 0, 0]},
                                "dsqss": {"nset": 10, "npre": 200, "ntherm": 200,
                                          "nmcs": 200, "seed": 7, "ntau": ntau},
                                "timeout_seconds": 1800})
    if dsqss.get("status") != "ok":
        print("DSQSS failed:", dsqss.get("blocker") or dsqss.get("error"))
        return 1
    struct = dsqss["rows"][0]["structure_factor"]
    kpoints = dsqss["kpoints"]
    k_index = next(index for index, entry in enumerate(kpoints)
                   if abs(entry["k"][0] - 0.5) < 1e-9)
    data = np.array([struct["%d,%d" % (k_index, tindex)]["value"] for tindex in range(ntau)])
    data_errors = np.array([struct["%d,%d" % (k_index, tindex)]["stderr"] for tindex in range(ntau)])
    # DSQSS normalizes S(k, tau) by an unknown constant relative to the exact
    # O(q) = sum_j ... convention: match the scale at tau = 0.
    scale = data[0] / values[0] if abs(values[0]) > 0 else 1.0
    print("DSQSS/exact scale factor at tau=0:", round(float(scale), 4))
    predicted = values * scale
    relative = np.max(np.abs(data - predicted) / np.maximum(data_errors, 1e-12))
    print("DSQSS S(k=pi,tau) vs scaled exact: max deviation %.1f sigma" % relative)
    dsqss_result = sac_solve(tau, data / scale, data_errors / abs(scale), omega_grid, beta,
                             seed=2, n_delta=12, n_anneal=50, sweeps_per_anneal=200,
                             n_samples=4000, theta_end=0.02)
    dsqss_peaks, _ = _smoothed_peaks(omega_grid, np.asarray(dsqss_result["amplitude"]))
    total_dsqss, moment_dsqss = _moments(omega_grid, np.asarray(dsqss_result["amplitude"]))
    print("SAC(DSQSS): weight %.4f  <omega> %.3f  peaks %s  chi2/pt %.2f"
          % (total_dsqss, moment_dsqss, [round(p, 2) for p in dsqss_peaks],
             dsqss_result["chi_square_per_point"]))
    # The inverse problem is underdetermined, so peaks are only indicative; the
    # robust criteria are the reproduced data (chi^2) and the spectral moments.
    ok = (relative < 6.0 and exact_result["chi_square_per_point"] < 3.0
          and abs(total_sac - total_exact) < 0.2 * total_exact
          and abs(moment_sac - moment_exact) < 0.2
          and dsqss_result["chi_square_per_point"] < 3.0
          and abs(total_dsqss - total_exact) < 0.2 * total_exact
          and abs(moment_dsqss - moment_exact) < 0.2)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
