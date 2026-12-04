"""Cross-validate DSQSS single-ion anisotropy D (Sz)^2 and a z field.

Builds an S=1 Heisenberg chain with a single-ion anisotropy
``D (S^z)^2`` and a field ``h S^z``, compiles it through the DSQSS driver
(which maps the onsite term to the directed-loop model's ``D``/``h`` site
parameters), and compares the energy and uniform susceptibility with the exact
finite-temperature trace of the same canonical model.

Usage (from scripts/, with a built DSQSS tree):

    SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/verify_dsqss_anisotropy.py
"""

import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from e2e.verify_dsqss import _uniform_susceptibility
from quantum.dsqss_driver import solve_dsqss
from quantum.thermal_driver import solve_generic_thermodynamics


def _spin_one_operators():
    spin = 1.0
    magnetization = np.array([1.0, 0.0, -1.0])
    sz = np.diag(magnetization)
    sp = np.zeros((3, 3))
    sm = np.zeros((3, 3))
    for index in range(3):
        if index - 1 >= 0:
            sp[index - 1, index] = math.sqrt(spin * (spin + 1)
                                             - magnetization[index] * (magnetization[index] + 1))
        if index + 1 < 3:
            sm[index + 1, index] = math.sqrt(spin * (spin + 1)
                                             - magnetization[index] * (magnetization[index] - 1))
    return {"x": 0.5 * (sp + sm), "y": -0.5j * (sp - sm), "z": sz}


def _model(anisotropy=0.4, field=0.1):
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    spin = _spin_one_operators()
    kron = np.kron
    pair = (kron(spin["x"], spin["x"]) + kron(spin["y"], spin["y"])
            + kron(spin["z"], spin["z"]))
    onsite = anisotropy * (spin["z"] @ spin["z"]) + field * spin["z"]
    raw = pair_model(3, [(0, onsite)], [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {"schema_version": "local-observables/v1",
                                   "operators": [{
                                       "observable_id": "moment", "site": 0,
                                       "basis_ref": "basis:retained_local",
                                       "components": ["x", "y", "z"], "units": "mu_B",
                                       "coordinate_frame": "input",
                                       "matrices": [encoded(spin["x"]), encoded(spin["y"]),
                                                    encoded(spin["z"])]}]}
    return canonical(raw)


def main():
    if not os.environ.get("SPINFORGE_DSQSS_ROOT"):
        print("SPINFORGE_DSQSS_ROOT is not set")
        return 2
    model = _model()
    shape = [4, 1, 1]
    temperatures = [1.0, 2.0]
    exact = solve_generic_thermodynamics(model, {
        "supercell_shape": shape, "temperatures": temperatures,
        "quantum_method": "exact",
        "observables": ["physical_observables", "physical_correlations"],
        "observable_momenta": [[0, 0, 0]], "observable_components": ["z"],
        "max_memory_mb": 4096})
    dsqss = solve_dsqss(model, {
        "supercell_shape": shape, "temperatures": temperatures,
        "processes": 8,
        "dsqss": {"nset": 5, "npre": 150, "ntherm": 200, "nmcs": 200, "seed": 11},
        "timeout_seconds": 1200})
    if dsqss.get("status") != "ok":
        print("DSQSS failed:", dsqss.get("blocker") or dsqss.get("error"))
        return 1
    print("D_DSQSS = %s , h_DSQSS = %s , energy offset = %.6g"
          % (dsqss["site_types"][0]["D"], dsqss["site_types"][0]["h"],
             dsqss["energy_offset_meV_per_site"]))
    ok = True
    for exact_row, dsqss_row in zip(exact["grid"], dsqss["rows"]):
        difference = abs(dsqss_row["energy_per_site"] - exact_row["energy_per_site"]["value"])
        sigma = max(dsqss_row["energy_stderr"], 1e-9)
        chi_exact = _uniform_susceptibility(exact_row)
        chi_dsqss = dsqss_row["susceptibility_uniform"]
        print("T=%.2f  E/N exact %.6f  DSQSS %.6f +- %.6f  (%.1f sigma)"
              % (exact_row["temperature"], exact_row["energy_per_site"]["value"],
                 dsqss_row["energy_per_site"], dsqss_row["energy_stderr"],
                 difference / sigma))
        if chi_exact is not None and chi_dsqss is not None:
            print("         chi exact %.5f  DSQSS %.5f  (%.1f%%)"
                  % (chi_exact, chi_dsqss,
                     100.0 * abs(chi_dsqss - chi_exact) / max(abs(chi_exact), 1e-9)))
            ok = ok and abs(chi_dsqss - chi_exact) < 0.1 * max(abs(chi_exact), 1e-9)
        ok = ok and difference < 4.0 * sigma
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
