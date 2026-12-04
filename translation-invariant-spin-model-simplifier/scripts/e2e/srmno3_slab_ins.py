"""SrMnO3 slab finite-temperature INS comparison (observable_order 0 vs 2).

The exported cubic model is reduced to a 2x2x1 slab (the +z bond is dropped) so
that the retained-ED dimension is 256 and the exact finite-temperature Lehmann
module applies.  This is the documented truncation: the 3D 2x2x2 cluster needs
dimension 65536, for which only the purification-MPS route is available.

For each order the script writes:

* thermodynamics: E/N, C/N and the uniform susceptibility chi_z(T) (exact);
* INS: the x/y/z spectra and the transverse structure factor
  S_perp = sum_a (1 - qhat_a^2) S^{aa} for a list of momenta and temperatures;
* a comparison block: relative differences of chi(T) and of the INS weight
  between observable_order 0 and 2 (the virtual-charge dressing effect).

Usage (from scripts/):

    PYTHONPATH=. python e2e/srmno3_slab_ins.py \\
        --order0 .../order0/effective_model.json \\
        --order2 .../order2/effective_model.json --outdir /tmp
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
from quantum.scattering import finite_temperature_ins, write_ins_json, write_spectrum_table


def load_slab(path):
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    payload["bond_terms"] = [bond for bond in payload["bond_terms"]
                             if list(bond["translation"]) != [0, 0, 1]]
    # The order-2 moment has pair/ring dressing corrections along every bond
    # direction; the +-z corrections must be dropped together with the +z
    # Hamiltonian bond, otherwise they wrap onto a self pair on the slab.
    dropped = ([0, 0, 1], [0, 0, -1])
    for operator in (payload.get("physical_observables") or {}).get("operators", []):
        corrections = operator.get("bond_corrections") or []
        operator["bond_corrections"] = [correction for correction in corrections
                                        if list(correction.get("translation") or []) not in dropped]
    return compile_canonical_hamiltonian(normalize_cpn_pair_model(payload)), payload


def thermodynamics(model, temperatures):
    from quantum.thermal_driver import solve_generic_thermodynamics
    result = solve_generic_thermodynamics(model, {
        "supercell_shape": [2, 2, 1],
        "temperatures": [float(t) for t in temperatures],
        "quantum_method": "exact",
        "observables": ["physical_observables", "physical_correlations"],
        "observable_momenta": [[0.0, 0.0, 0.0]],
        "observable_components": ["z"],
        "max_memory_mb": 65536.0,
    })
    rows = []
    for row in result.get("grid", []):
        rows.append({"beta": float(row["beta"]), "temperature": 1.0 / float(row["beta"]),
                     "energy_per_site": row["energy_per_site"],
                     "heat_capacity_per_site": row["heat_capacity_per_site"],
                     "physical_observables": row.get("physical_observables")})
    return {"status": result.get("status"), "rows": rows}


def _number(value):
    if isinstance(value, dict):
        if value.get("kind") == "complex":
            return complex(value["re"], value["im"])
        return complex(value["real"], value.get("imag", 0.0))
    return complex(value)


def _decode_matrix(value):
    if isinstance(value, dict) and "real" in value:
        return np.asarray(value["real"], float) + 1j * np.asarray(value["imag"], float)
    return np.asarray([[_number(v) for v in row] for row in value], dtype=complex)


def susceptibility(row):
    beta = float(row["beta"])
    for operator in (row.get("physical_observables") or {}).get("operators", []):
        components = list(operator.get("components") or [])
        if "z" not in components:
            continue
        index = components.index("z")
        for factor in operator.get("structure_factors", []):
            if list(factor["q"]) != [0, 0, 0]:
                continue
            matrix = _decode_matrix(factor["connected_matrix"])
            return beta * float(np.real(matrix[index, index]))
    return None


def run_order(label, path, temperatures, momenta, grid, gamma):
    started = time.time()
    model, payload = load_slab(path)
    thermo = thermodynamics(model, temperatures)
    for row in thermo["rows"]:
        row["chi_uniform"] = susceptibility(row)
    request = {"supercell_shape": [2, 2, 1], "temperatures": temperatures,
               "observable_id": "magnetic_moment", "momenta": momenta,
               "frequency_grid": grid.tolist(),
               "broadening": {"kind": "lorentzian", "gamma": gamma},
               "max_dimension": 512}
    ins = finite_temperature_ins(model, request)
    return {"label": label, "model_path": path,
            "local_dimension": payload.get("local_dimension"),
            "bond_translations": [list(bond["translation"]) for bond in payload["bond_terms"]],
            "thermodynamics": thermo, "ins": ins,
            "elapsed_s": round(time.time() - started, 1)}


def compare(order0, order2):
    out = {"chi": [], "ins": []}
    chi0 = {round(row["temperature"], 6): row["chi_uniform"] for row in order0["thermodynamics"]["rows"]}
    for row in order2["thermodynamics"]["rows"]:
        key = round(row["temperature"], 6)
        if key in chi0 and chi0[key] is not None and row["chi_uniform"] is not None:
            out["chi"].append({"temperature": key, "order0": chi0[key],
                               "order2": row["chi_uniform"],
                               "relative_difference": (row["chi_uniform"] - chi0[key]) / chi0[key]})
    for q0, q2 in zip(order0["ins"]["q_points"], order2["ins"]["q_points"]):
        for t0, t2 in zip(q0["temperatures"], q2["temperatures"]):
            out["ins"].append({
                "q": q0["q"], "temperature": t0["temperature"],
                "peak_order0": t0["peak_mev"], "peak_order2": t2["peak_mev"],
                "weight_order0": t0["integrated"], "weight_order2": t2["integrated"],
                "relative_weight_difference": (t2["integrated"] - t0["integrated"]) / t0["integrated"],
            })
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--order0", required=True)
    parser.add_argument("--order2", required=True)
    parser.add_argument("--temperatures", type=float, nargs="+", default=[4.0, 2.5, 1.6, 1.0])
    parser.add_argument("--momenta", type=float, nargs="+", default=None)
    parser.add_argument("--gamma", type=float, default=0.1)
    parser.add_argument("--grid", type=float, nargs=3, default=[-4.0, 4.0, 321])
    parser.add_argument("--outdir", default="/tmp")
    args = parser.parse_args()
    if args.momenta:
        values = list(args.momenta)
        momenta = [values[i:i + 3] for i in range(0, len(values), 3)]
    else:
        momenta = [[0.5, 0.0, 0.0], [0.5, 0.5, 0.0], [0.0, 0.0, 0.5]]
    grid = np.linspace(args.grid[0], args.grid[1], int(args.grid[2]))
    order0 = run_order("order0", args.order0, args.temperatures, momenta, grid, args.gamma)
    order2 = run_order("order2", args.order2, args.temperatures, momenta, grid, args.gamma)
    comparison = compare(order0, order2)
    output = {"material": "SrMnO3", "slab": [2, 2, 1],
              "dropped_translation": [0, 0, 1],
              "temperatures": args.temperatures, "momenta": momenta,
              "gamma": args.gamma, "frequency_grid": grid.tolist(),
              "order0": order0, "order2": order2, "comparison": comparison}
    os.makedirs(args.outdir, exist_ok=True)
    write_ins_json(os.path.join(args.outdir, "srmno3_slab_ins.json"), output)
    for order in (order0, order2):
        components = order["ins"]["components"]
        for index, point in enumerate(order["ins"]["q_points"]):
            first = point["temperatures"][0]
            spectra = [np.asarray(first["components"][component]) for component in components]
            spectra.append(np.asarray(first["s_perp"]))
            write_spectrum_table(
                os.path.join(args.outdir, "srmno3_%s_q%d.csv" % (order["label"], index)),
                grid, spectra, header=["S%s" % component for component in components] + ["S_perp"])
    print(json.dumps({"chi": comparison["chi"], "ins": comparison["ins"],
                      "elapsed": [order0["elapsed_s"], order2["elapsed_s"]]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
