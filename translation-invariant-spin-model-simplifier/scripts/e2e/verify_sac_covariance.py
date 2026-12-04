"""SAC with the full imaginary-time covariance from independent DSQSS runs.

DSQSS reports only per-tau error bars, but neighbouring tau points are strongly
correlated.  This script runs the same QMC several times with different seeds,
estimates the tau-tau covariance of S(k=pi, tau), and compares SAC inversion
with the diagonal noise model against the correlated chi^2.  The exact Lehmann
spectral moments of the same model provide the reference.

Usage (from scripts/, with a built DSQSS tree):

    SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/verify_sac_covariance.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from e2e.verify_sac import _chain_model, _moments, exact_spectrum
from quantum.dsqss_driver import solve_dsqss
from quantum.sac import estimate_covariance, sac_solve


def main():
    if not os.environ.get("SPINFORGE_DSQSS_ROOT"):
        print("SPINFORGE_DSQSS_ROOT is not set")
        return 2
    model = _chain_model()
    shape = [8, 1, 1]
    temperature = 0.5
    beta = 1.0 / temperature
    ntau = 20
    n_runs = 8
    omega_grid = np.linspace(0.02, 4.0, 200)
    _tau, _values, exact_amplitude, _poles = exact_spectrum(
        model, shape, [0.5, 0.0, 0.0], temperature, ntau, omega_grid)
    total_exact, moment_exact = _moments(omega_grid, exact_amplitude)
    runs, errors = [], []
    for index in range(n_runs):
        result = solve_dsqss(model, {
            "supercell_shape": shape, "temperatures": [temperature],
            "processes": 8, "kpoints": {"ksteps": [4, 0, 0]},
            "dsqss": {"nset": 3, "npre": 100, "ntherm": 100, "nmcs": 100,
                      "seed": 1000 + 37 * index, "ntau": ntau},
            "timeout_seconds": 900})
        if result.get("status") != "ok":
            print("DSQSS run %d failed: %s" % (index, result.get("blocker") or result.get("error")))
            return 1
        struct = result["rows"][0]["structure_factor"]
        kpoints = result["kpoints"]
        kindex = next(i for i, entry in enumerate(kpoints)
                      if abs(entry["k"][0] - 0.5) < 1e-9)
        runs.append([struct["%d,%d" % (kindex, tindex)]["value"] for tindex in range(ntau)])
        errors.append([struct["%d,%d" % (kindex, tindex)]["stderr"] for tindex in range(ntau)])
    runs = np.asarray(runs)
    mean = runs.mean(axis=0)
    diagonal = np.asarray(errors).mean(axis=0) / np.sqrt(n_runs)
    covariance = estimate_covariance(runs) / n_runs
    print("runs: %d  mean S(k=pi,tau=0) = %.4f" % (n_runs, mean[0]))

    tau = np.arange(ntau) * beta / ntau
    common = dict(n_delta=12, n_anneal=40, sweeps_per_anneal=150,
                  n_samples=2000, n_thermalize=200, theta_end=0.02)
    uncorrelated = sac_solve(tau, mean, diagonal, omega_grid, beta, seed=1, **common)
    correlated = sac_solve(tau, mean, diagonal, omega_grid, beta, seed=1,
                           covariance=covariance, **common)
    for name, result in (("diagonal", uncorrelated), ("covariance", correlated)):
        total, moment = _moments(omega_grid, result["amplitude"])
        print("%-10s SAC: weight %.4f  <omega> %.3f  chi2/pt %.2f"
              % (name, total, moment, result["chi_square_per_point"]))
    print("exact:     weight %.4f  <omega> %.3f" % (total_exact, moment_exact))
    diagonal_total, diagonal_moment = _moments(omega_grid, uncorrelated["amplitude"])
    correlated_total, correlated_moment = _moments(omega_grid, correlated["amplitude"])
    ok = (abs(correlated_moment - moment_exact) < 0.2
          and abs(correlated_total - total_exact) < 0.2 * total_exact
          and correlated["chi_square_per_point"] < 3.0)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
