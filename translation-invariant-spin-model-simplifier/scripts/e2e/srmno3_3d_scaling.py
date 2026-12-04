"""Finite-size scaling of 3D SrMnO3 thermodynamics with DSQSS.

Loads the dft2model effective model (cubic, S=3/2, J=0.844034 meV), runs the
DSQSS/DLA directed-loop SSE for L x L x L clusters (L=2,4,6,8) and records
energy, specific heat and the uniform susceptibility chi_zz(T).  The chi and C_v
peak temperatures are the finite-size proxies for T_N; ``--fit`` performs a
simple T*(L) = T_N + a/L^3 or T_N + a/L^2 extrapolation.

Usage:

    SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/srmno3_3d_scaling.py \\
        --model .../order0/effective_model.json --sizes 2 4 --outdir /tmp/scaling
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


def load_model(path):
    with open(path, encoding="utf-8") as handle:
        return compile_canonical_hamiltonian(normalize_cpn_pair_model(json.load(handle)))


def run_size(model, size, temperatures, processes, sweeps, seed):
    return solve_dsqss(model, {
        "supercell_shape": [size, size, size],
        "temperatures": temperatures,
        "processes": processes,
        "dsqss": {"nset": sweeps["nset"], "npre": sweeps["npre"],
                  "ntherm": sweeps["ntherm"], "nmcs": sweeps["nmcs"], "seed": seed},
        "timeout_seconds": 7200,
    })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=[2, 4])
    parser.add_argument("--temperatures", type=float, nargs="+",
                        default=[10.0, 8.0, 7.0, 6.5, 6.0, 5.5, 5.0, 4.5, 4.0,
                                 3.5, 3.0, 2.5, 2.0, 1.5, 1.0, 0.6, 0.3, 0.1])
    parser.add_argument("--processes", type=int, default=8)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--nset", type=int, default=5)
    parser.add_argument("--npre", type=int, default=100)
    parser.add_argument("--ntherm", type=int, default=100)
    parser.add_argument("--nmcs", type=int, default=100)
    parser.add_argument("--outdir", default="/tmp/srmno3_scaling")
    parser.add_argument("--fit", action="store_true")
    args = parser.parse_args()
    if not os.environ.get("SPINFORGE_DSQSS_ROOT"):
        print("SPINFORGE_DSQSS_ROOT is not set")
        return 2
    os.makedirs(args.outdir, exist_ok=True)
    model = load_model(args.model)
    data = {}
    path = os.path.join(args.outdir, "scaling.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    for size in args.sizes:
        result = run_size(model, size, args.temperatures, args.processes,
                          {"nset": args.nset, "npre": args.npre,
                           "ntherm": args.ntherm, "nmcs": args.nmcs}, args.seed)
        if result.get("status") != "ok":
            print("size L=%d failed: %s" % (size, result.get("blocker") or result.get("error")))
            return 1
        rows = result["rows"]
        data[str(size)] = rows
        chi = np.asarray([row["susceptibility_uniform"] for row in rows], float)
        cv = np.asarray([row["specific_heat_per_site"] for row in rows], float)
        temperatures = np.asarray([row["temperature"] for row in rows], float)
        print("L=%d  chi peak T=%.3f  Cv peak T=%.3f  E/N(T=0.1)=%.5f"
              % (size, temperatures[int(np.argmax(chi))], temperatures[int(np.argmax(cv))],
                 rows[-1]["energy_per_site"]))
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
    if args.fit and len(data) >= 2:
        sizes = sorted(int(key) for key in data)
        peaks = []
        for size in sizes:
            rows = data[str(size)]
            temperatures = np.asarray([row["temperature"] for row in rows], float)
            chi = np.asarray([row["susceptibility_uniform"] for row in rows], float)
            peaks.append((size, temperatures[int(np.argmax(chi))]))
        print("chi peak temperatures:", peaks)
        x = np.asarray([1.0 / (size ** 3) for size, _ in peaks])
        y = np.asarray([peak for _, peak in peaks])
        slope, intercept = np.polyfit(x, y, 1)
        print("T_N extrapolation (1/L^3): T_N=%.4f meV, slope=%.4f" % (intercept, slope))
        data["fit"] = {"peaks": peaks, "T_N_meV": float(intercept)}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
