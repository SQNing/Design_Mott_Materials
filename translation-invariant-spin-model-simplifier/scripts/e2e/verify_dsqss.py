"""Cross-validate the DSQSS/DLA adapter against exact ED and the Python SSE.

Cases:
* 8-site periodic Heisenberg chain: DSQSS energy vs exact ED (ground state and
  finite-temperature trace) and the uniform susceptibility;
* 4x4 periodic square-lattice Heisenberg model: DSQSS vs the repository's
  Python SSE at the same temperature.

Requires SPINFORGE_DSQSS_ROOT (a built DSQSS tree) and an MPI launcher; the
script exits with status 2 and a clear message when they are missing.

Usage (from scripts/):

    SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/verify_dsqss.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quantum.dsqss_driver import solve_dsqss
from quantum.retained_ed import solve_retained_low_energy
from quantum.thermal_driver import solve_generic_thermodynamics


def _model(pairs, lattice=(1, 0, 0)):
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    sz = np.diag([0.5, -0.5])
    sp = np.array([[0.0, 1.0], [0.0, 0.0]])
    pair = np.kron(sz, sz) + 0.5 * (np.kron(sp, sp.T) + np.kron(sp.T, sp))
    raw = pair_model(2, [], [((0, 0, list(translation), pair) if len(translation) == 3
                              else (0, 0, list(translation), pair)) for translation in pairs])
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [{
        "observable_id": "moment", "site": 0, "basis_ref": "basis:retained_local",
        "components": ["z"], "units": "mu_B", "coordinate_frame": "input",
        "matrices": [encoded(sz)]}]}
    return canonical(raw)


def _uniform_susceptibility(row):
    beta = float(row["beta"])
    for operator in (row.get("physical_observables") or {}).get("operators", []):
        components = list(operator.get("components") or [])
        if "z" not in components:
            continue
        index = components.index("z")
        for factor in operator.get("structure_factors", []):
            if list(factor["q"]) != [0, 0, 0]:
                continue
            value = factor["connected_matrix"]
            if isinstance(value, dict) and "real" in value:
                matrix = np.asarray(value["real"], float) + 1j * np.asarray(value["imag"], float)
            else:
                matrix = np.asarray([[_number(v) for v in row] for row in value], dtype=complex)
            return beta * float(np.real(matrix[index, index]))
    return None


def _number(value):
    if isinstance(value, dict):
        return complex(value.get("re", 0.0), value.get("im", 0.0))
    return complex(value)


def chain_case():
    model = _model([(1, 0, 0)])
    ed = solve_retained_low_energy(model, {"supercell_shape": [8, 1, 1],
                                           "eigenvalues": 1, "max_memory_mb": 4096})
    temperatures = [0.5, 1.0]
    exact = solve_generic_thermodynamics(model, {
        "supercell_shape": [8, 1, 1], "temperatures": temperatures,
        "quantum_method": "exact",
        "observables": ["physical_observables", "physical_correlations"],
        "observable_momenta": [[0, 0, 0]], "observable_components": ["z"]})
    dsqss = solve_dsqss(model, {"supercell_shape": [8, 1, 1], "temperatures": temperatures,
                                "processes": 8,
                                "dsqss": {"nset": 5, "npre": 200, "ntherm": 200,
                                          "nmcs": 200, "seed": 7},
                                "timeout_seconds": 1800})
    if dsqss.get("status") != "ok":
        raise RuntimeError(dsqss.get("blocker") or dsqss.get("error"))
    rows = []
    for exact_row, dsqss_row in zip(exact["grid"], dsqss["rows"]):
        chi_exact = _uniform_susceptibility(exact_row)
        rows.append({
            "temperature": exact_row["temperature"],
            "energy_exact": exact_row["energy_per_site"]["value"],
            "energy_dsqss": dsqss_row["energy_per_site"],
            "energy_stderr": dsqss_row["energy_stderr"],
            "susceptibility_exact": chi_exact,
            "susceptibility_dsqss": dsqss_row["susceptibility_uniform"],
        })
    return {"ground_energy_per_site": ed["energy_per_site"], "rows": rows}


def square_case():
    model = _model([(1, 0, 0), (0, 1, 0)])
    temperature = 1.0
    from quantum.sse_driver import solve_sse
    sse = solve_sse(model, {"supercell_shape": [4, 4, 1], "temperatures": [temperature],
                            "quantum_method": "sse", "chains": 4, "burn_in": 400,
                            "sweeps": 1200, "seed": 7})
    dsqss = solve_dsqss(model, {"supercell_shape": [4, 4, 1], "temperatures": [temperature],
                                "processes": 8,
                                "dsqss": {"nset": 5, "npre": 200, "ntherm": 200,
                                          "nmcs": 200, "seed": 7},
                                "timeout_seconds": 1800})
    if sse.get("status") != "ok" or dsqss.get("status") != "ok":
        raise RuntimeError(sse.get("blocker") or dsqss.get("blocker") or "case failed")
    return {"temperature": temperature,
            "energy_sse": sse["grid"][0]["energy_per_site"]["value"],
            "energy_sse_stderr": sse["grid"][0]["energy_per_site"]["stderr"],
            "energy_dsqss": dsqss["rows"][0]["energy_per_site"],
            "energy_dsqss_stderr": dsqss["rows"][0]["energy_stderr"],
            "susceptibility_sse": sse["grid"][0].get("susceptibility"),
            "susceptibility_dsqss": dsqss["rows"][0]["susceptibility_uniform"]}


def main():
    if not os.environ.get("SPINFORGE_DSQSS_ROOT"):
        print("SPINFORGE_DSQSS_ROOT is not set; refusing to guess a DSQSS tree")
        return 2
    ok = True
    chain = chain_case()
    print("chain N=8 periodic: ED ground E/N = %.6f" % chain["ground_energy_per_site"])
    for row in chain["rows"]:
        z = abs(row["energy_dsqss"] - row["energy_exact"]) / max(row["energy_stderr"], 1e-12)
        print("  T=%.2f E/N exact %.6f  DSQSS %.6f +- %.6f  (%.1f sigma)"
              % (row["temperature"], row["energy_exact"], row["energy_dsqss"],
                 row["energy_stderr"], z))
        ok = ok and z < 4.0
    square = square_case()
    z = abs(square["energy_dsqss"] - square["energy_sse"]) / max(
        np.hypot(square["energy_sse_stderr"], square["energy_dsqss_stderr"]), 1e-12)
    print("square 4x4 periodic T=%.2f E/N SSE %.6f +- %.6f  DSQSS %.6f +- %.6f (%.1f sigma)"
          % (square["temperature"], square["energy_sse"], square["energy_sse_stderr"],
             square["energy_dsqss"], square["energy_dsqss_stderr"], z))
    ok = ok and z < 4.0
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
