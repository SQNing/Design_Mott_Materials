"""SrMnO3 real-material finite-temperature thermodynamics and INS response.

Takes the effective cpn pair model exported by dft2model
(``examples/srmno3_mott/run_e2e.py``, observable_order 0 or 2), runs the
finite-temperature thermodynamics (TPQ) for the magnetic susceptibility and the
purification-MPS real-time response for the x/y/z components, then projects the
INS transverse structure factor

    S_perp(q, w, T) = sum_a (1 - qhat_a^2) S^{aa}(q, w, T).

The 2x2x2 supercell is the smallest one the retained-ED compiler accepts
(8 sites, local dimension 4); the dense finite-temperature Lehmann module is
infeasible at dimension 65536, which is why the purification MPS route is used.

Usage (from scripts/):

    PYTHONPATH=. python e2e/srmno3_finite_t_ins.py \\
        --model .../order0/effective_model.json --label order0 \\
        --temperatures 4.0 --momenta 0.5 0 0
"""

import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.canonical_hamiltonian import compile_canonical_hamiltonian
from common.cpn_pair_model import normalize_cpn_pair_model
from quantum.finite_temperature_mps_response import mps_finite_temperature_response
from quantum.scattering import transverse_spectrum, write_ins_json, write_spectrum_table


def load_model(path):
    with open(path, encoding="utf-8") as handle:
        return compile_canonical_hamiltonian(normalize_cpn_pair_model(json.load(handle)))


def _number(value):
    if isinstance(value, dict):
        if value.get("kind") == "complex":
            return complex(value["re"], value["im"])
        return complex(value["real"], value.get("imag", 0.0))
    return complex(value)


def _matrix_from_payload(value):
    """Decode either matrix-payload shape used by the two repositories."""
    if isinstance(value, dict) and "real" in value and isinstance(value["real"], list):
        return np.asarray(value["real"], dtype=float) + 1j * np.asarray(value["imag"], dtype=float)
    return np.asarray([[_number(v) for v in row] for row in value], dtype=complex)


def _susceptibility(row, component="z"):
    """chi = beta * S_connected(q=0) for the requested moment component."""
    beta = float(row["beta"])
    for operator in (row.get("physical_observables") or {}).get("operators", []):
        components = list(operator.get("components") or [])
        if component not in components:
            continue
        index = components.index(component)
        for factor in operator.get("structure_factors", []):
            if list(factor["q"]) != [0, 0, 0]:
                continue
            matrix = _matrix_from_payload(factor["connected_matrix"])
            value = float(np.real(matrix[index, index]))
            return {"beta": beta, "temperature": 1.0 / beta,
                    "chi_uniform": beta * value, "S_connected_q0": value}
    return None


def thermodynamics(model, temperatures, supercell, components):
    from quantum.thermal_driver import solve_generic_thermodynamics
    request = {
        "supercell_shape": [int(x) for x in supercell],
        "temperatures": [float(t) for t in temperatures],
        "quantum_method": "tpq",
        "observables": ["physical_observables", "physical_correlations"],
        "observable_momenta": [[0.0, 0.0, 0.0]],
        "observable_components": list(components),
        "max_memory_mb": 262144.0,
        "krylov_steps": 40,
        "random_samples": 24,
        "seed": 0,
    }
    result = solve_generic_thermodynamics(model, request)
    rows = []
    for row in result.get("grid", []):
        rows.append({"beta": float(row["beta"]),
                     "temperature": 1.0 / float(row["beta"]),
                     "energy_per_site": row["energy_per_site"],
                     "energy_per_site_value": (row["energy_per_site"].get("value")
                                               if isinstance(row["energy_per_site"], dict) else row["energy_per_site"]),
                     "heat_capacity_per_site": row["heat_capacity_per_site"],
                     "susceptibility": _susceptibility(row)})
    return {"status": result.get("status"), "rows": rows}


def response(model, temperatures, momenta, components, grid, gamma, chi,
             beta_step, time_step, time_steps):
    payload = {}
    for component in components:
        request = {
            "supercell_shape": [2, 2, 2],
            "temperature": float(temperatures[0]),
            "mps_maxdim": int(chi), "mps_beta_step": float(beta_step),
            "mps_cutoff": 1e-10,
            "dynamics": {
                "observable_id": "magnetic_moment", "component": component,
                "momenta": [list(q) for q in momenta],
                "frequency_grid": list(grid),
                "broadening": {"kind": "lorentzian", "gamma": float(gamma)},
                "time_step": float(time_step), "time_steps": int(time_steps),
                "maxdim": int(chi), "cutoff": 1e-10, "truncation_tolerance": 1e-10,
                # 3D periodic cluster: the purification worker applies the bond
                # gates with site moves, so the multi-dimensional supercell is
                # allowed explicitly (validated in e2e/verify_multidim_mps.py).
                "allow_multidimensional_mps": True,
            },
        }
        payload[component] = mps_finite_temperature_response(model, request)
    return payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--label", default="order0")
    parser.add_argument("--temperatures", type=float, nargs="+", default=[4.0])
    parser.add_argument("--momenta", type=float, nargs="+", default=None,
                        help="flattened q list, e.g. 0.5 0 0 0.5 0.5 0")
    parser.add_argument("--components", nargs="+", default=["x", "y", "z"])
    parser.add_argument("--chi", type=int, default=32)
    parser.add_argument("--beta-step", type=float, default=0.05)
    parser.add_argument("--time-step", type=float, default=0.05)
    parser.add_argument("--time-steps", type=int, default=40)
    parser.add_argument("--gamma", type=float, default=0.15)
    parser.add_argument("--grid", type=float, nargs=3, default=[-4.0, 4.0, 321])
    parser.add_argument("--skip-thermo", action="store_true")
    parser.add_argument("--outdir", default="/tmp")
    args = parser.parse_args()

    if args.momenta:
        values = list(args.momenta)
        if len(values) % 3:
            raise SystemExit("--momenta must be a flattened multiple of three")
        momenta = [values[i:i + 3] for i in range(0, len(values), 3)]
    else:
        momenta = [[0.5, 0.0, 0.0]]
    grid = np.linspace(args.grid[0], args.grid[1], int(args.grid[2]))

    model = load_model(args.model)
    started = time.time()
    output = {"label": args.label, "model_path": args.model,
              "temperatures": args.temperatures, "momenta": momenta,
              "components": args.components, "chi": args.chi,
              "beta_step": args.beta_step, "time_step": args.time_step,
              "time_steps": args.time_steps, "gamma": args.gamma,
              "frequency_grid": grid.tolist()}
    if not args.skip_thermo:
        output["thermodynamics"] = thermodynamics(model, args.temperatures, [2, 2, 2],
                                                  args.components)
    responses = response(model, args.temperatures, momenta, args.components, grid,
                         args.gamma, args.chi, args.beta_step, args.time_step,
                         args.time_steps)
    ins = []
    for q_index, q in enumerate(momenta):
        spectra = {component: np.asarray(responses[component]["q_points"][q_index]["response"]["spectrum"])
                   for component in args.components}
        projected = transverse_spectrum(spectra, q)
        ins.append({
            "q": q,
            "components": {component: spectra[component].tolist() for component in args.components},
            "s_perp": projected.tolist(),
            "peak_mev": float(grid[int(np.argmax(projected))]),
            "maximum": float(np.max(projected)),
            "weight": float(np.sum(projected) * (grid[1] - grid[0])),
        })
    output["ins"] = ins
    output["elapsed_s"] = round(time.time() - started, 1)

    os.makedirs(args.outdir, exist_ok=True)
    base = os.path.join(args.outdir, "srmno3_%s" % args.label)
    write_ins_json(base + "_ins.json", output)
    write_spectrum_table(base + "_ins.csv", grid,
                         [np.asarray(ins[0]["components"][c]) for c in args.components]
                         + [np.asarray(ins[0]["s_perp"])],
                         header=["S%s" % c for c in args.components] + ["S_perp"])
    print(json.dumps({"label": args.label, "elapsed_s": output["elapsed_s"],
                      "ins": [{k: v for k, v in row.items() if k != "components"}
                              for row in ins]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
