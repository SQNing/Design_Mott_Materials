"""3D SrMnO3 finite-temperature INS proxy: DSQSS S(K,tau) + SAC.

The MPS route cannot reach 3D finite-temperature dynamics; this script uses the
DSQSS directed-loop QMC structure factor S^{zz}(K, tau) at the antiferromagnetic
zone corner K = (1/2, 1/2, 1/2) and inverts it with stochastic analytic
continuation.  DSQSS's momentum-space S(k,tau) output works for any spin
(only the transverse G(k,tau) output is restricted to S = 1/2), so this covers
the S = 3/2 SrMnO3 effective model.  For an isotropic Heisenberg model the
longitudinal and transverse channels agree up to the overall spin-rotation
factor, hence S^{zz} is representative of the magnetic INS response.

Usage:

    SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/srmno3_3d_ins_sac.py \\
        --model .../order0/effective_model.json --size 4 --temperature 4.3
"""

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.canonical_hamiltonian import compile_canonical_hamiltonian
from common.cpn_pair_model import normalize_cpn_pair_model
from quantum.dsqss_driver import solve_dsqss
from quantum.sac import maxent_solve, sac_solve


def load_model(path):
    with open(path, encoding="utf-8") as handle:
        return compile_canonical_hamiltonian(normalize_cpn_pair_model(json.load(handle)))


def moments(omega, amplitude):
    omega = np.asarray(omega, float)
    amplitude = np.asarray(amplitude, float)
    total = float(amplitude.sum())
    return total, (float((omega * amplitude).sum() / total) if total > 0 else 0.0)


def peaks(omega, amplitude, threshold=0.1):
    omega = np.asarray(omega, float)
    amplitude = np.asarray(amplitude, float)
    kernel = np.exp(-0.5 * ((omega[:, None] - omega[None, :]) / 0.15) ** 2)
    smoothed = kernel @ amplitude / kernel.sum(axis=1)
    return [float(omega[i]) for i in range(1, len(omega) - 1)
            if smoothed[i] > smoothed[i - 1] and smoothed[i] > smoothed[i + 1]
            and smoothed[i] > threshold * smoothed.max()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--size", type=int, default=4)
    parser.add_argument("--temperature", type=float, default=4.3)
    parser.add_argument("--ntau", type=int, default=40)
    parser.add_argument("--processes", type=int, default=8)
    parser.add_argument("--out", default="/tmp/srmno3_ins_sac.json")
    args = parser.parse_args()
    if not os.environ.get("SPINFORGE_DSQSS_ROOT"):
        print("SPINFORGE_DSQSS_ROOT is not set")
        return 2
    model = load_model(args.model)
    size = args.size
    half = size // 2
    result = solve_dsqss(model, {
        "supercell_shape": [size, size, size],
        "temperatures": [args.temperature],
        "processes": args.processes,
        "kpoints": {"ksteps": [size // 2, size // 2, size // 2]},
        "dsqss": {"nset": 10, "npre": 200, "ntherm": 300, "nmcs": 300,
                  "seed": 7, "ntau": args.ntau},
        "timeout_seconds": 7200,
    })
    if result.get("status") != "ok":
        print("DSQSS failed:", result.get("blocker") or result.get("error"))
        return 1
    kpoints = result["kpoints"]
    structure = result["rows"][0]["structure_factor"]
    target = [0.5, 0.5, 0.5]
    kindex = next(index for index, entry in enumerate(kpoints)
                  if all(abs(entry["k"][axis] - target[axis]) < 1e-9 for axis in range(3)))
    tau = np.arange(args.ntau) * (1.0 / args.temperature) / args.ntau
    values = np.array([structure["%d,%d" % (kindex, tindex)]["value"]
                       for tindex in range(args.ntau)])
    errors = np.array([structure["%d,%d" % (kindex, tindex)]["stderr"]
                       for tindex in range(args.ntau)])
    beta = 1.0 / args.temperature
    omega_grid = np.linspace(0.05, 3.0 * args.temperature + 2.0, 220)
    sac = sac_solve(tau, values, errors, omega_grid, beta, seed=1, n_delta=14,
                    n_anneal=50, sweeps_per_anneal=200, n_samples=4000,
                    theta_end=0.02)
    maxent = maxent_solve(tau, values, errors, omega_grid, beta)
    payload = {
        "model": args.model, "supercell_shape": [size, size, size],
        "temperature_meV": args.temperature, "q": target, "ntau": args.ntau,
        "static_weight_S_K_tau0": float(values[0]),
        "S_K_tau": values.tolist(),
        "omega_grid": omega_grid.tolist(),
        "sac": {"amplitude": sac["amplitude"], "chi_square_per_point": sac["chi_square_per_point"]},
        "maxent": {"amplitude": maxent["amplitude"],
                   "chi_square_per_point": maxent["chi_square_per_point"]},
        "sac_moments": moments(omega_grid, sac["amplitude"]),
        "maxent_moments": moments(omega_grid, maxent["amplitude"]),
        "sac_peaks": peaks(omega_grid, sac["amplitude"]),
        "maxent_peaks": peaks(omega_grid, maxent["amplitude"]),
    }
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
    print("S(K,tau=0) = %.4f +- %.4f  (K = %s)" % (values[0], errors[0], target))
    print("SAC: weight %.4f  <omega> %.3f meV  peaks %s  chi2/pt %.2f"
          % (*payload["sac_moments"], [round(p, 2) for p in payload["sac_peaks"]],
             sac["chi_square_per_point"]))
    print("MaxEnt: weight %.4f  <omega> %.3f meV  peaks %s  chi2/pt %.2f"
          % (*payload["maxent_moments"], [round(p, 2) for p in payload["maxent_peaks"]],
             maxent["chi_square_per_point"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
