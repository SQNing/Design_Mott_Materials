"""One-command check of the finite-temperature purification response.

Runs the 4-site Heisenberg ring at beta=1 with the purification MPS dynamics and
compares it with the exact finite-temperature Lehmann module:

* the q=(1/2,0,0) spectrum must peak at the exact 1.0 meV;
* the q=(1/2,0,0) complex correlation must match the pole-synthesised exact one
  to better than 1% (the reproduced run gives 1e-4);
* the q=0 mode must stay elastic.

Usage (from scripts/, with SPINFORGE_JULIA_CMD pointing at a Julia wrapper):

    PYTHONPATH=. python e2e/verify_finite_t_mps.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.canonical_hamiltonian import compile_canonical_hamiltonian
from common.cpn_pair_model import normalize_cpn_pair_model
from quantum.finite_temperature_mps_response import mps_finite_temperature_response
from quantum.finite_temperature_response import finite_temperature_response


def _model(dmi=0.0):
    """Four-site ring; ``dmi`` adds a complex, site-exchange-asymmetric bond.

    The antisymmetric part is Hermitian but its pair matrix is not symmetric
    under exchanging the two sites, and its entries are complex.  It exercises
    the conjugation of the ancilla copy and the little-endian index order of the
    doubled gates.
    """
    sz = np.diag([0.5, -0.5])
    sx = np.array([[0.0, 0.5], [0.5, 0.0]])
    sy = np.array([[0.0, -0.5j], [0.5j, 0.0]])
    sp = np.array([[0.0, 1.0], [0.0, 0.0]])
    sm = sp.T
    pair = np.kron(sz, sz) + 0.5 * (np.kron(sp, sm) + np.kron(sm, sp))
    if dmi:
        pair = pair + dmi * (np.kron(sx, sy) - np.kron(sy, sx))

    def enc(matrix):
        matrix = np.asarray(matrix, complex)
        return [[complex(float(v.real), float(v.imag)) for v in row] for row in matrix]

    payload = {
        "schema_version": 1, "energy_unit": "meV", "local_dimension": 2,
        "local_basis_labels": ["up", "down"],
        "onsite_terms": [{"kind": "local_operator_matrix", "site": 0,
                          "payload": {"matrix": enc(0.2 * sz)}}],
        "bond_terms": [{"source": 0, "target": 0, "translation": [1, 0, 0],
                        "pair_matrix": enc(pair)}],
        "structure": {"lattice_vectors": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                      "positions": [[0, 0, 0]]},
        "physical_observables": {
            "schema_version": "local-observables/v1",
            "operators": [{
                "observable_id": "magnetic_moment", "site": 0,
                "basis_ref": "basis:retained_local", "components": ["z"],
                "units": "mu_B", "coordinate_frame": "global_cartesian",
                "matrices": [enc(sz)],
            }],
        },
    }
    return compile_canonical_hamiltonian(normalize_cpn_pair_model(payload))


def _check(label, dmi):
    model = _model(dmi)
    shape = [4, 1, 1]
    momenta = [[0.0, 0.0, 0.0], [0.5, 0.0, 0.0]]
    grid = np.linspace(-3.0, 3.0, 241)
    dt, steps = 0.05, 40
    exact = finite_temperature_response(model, {
        "supercell_shape": shape, "temperatures": [1.0],
        "observable_id": "magnetic_moment", "component": "z",
        "momenta": momenta, "frequency_grid": grid.tolist(),
        "broadening": {"kind": "lorentzian", "gamma": 0.1}, "max_dimension": 64,
    })
    mps = mps_finite_temperature_response(model, {
        "supercell_shape": shape, "temperature": 1.0, "mps_maxdim": 32,
        "mps_beta_step": 0.05, "mps_cutoff": 1e-10,
        "dynamics": {
            "observable_id": "magnetic_moment", "component": "z",
            "momenta": momenta, "frequency_grid": grid.tolist(),
            "broadening": {"kind": "lorentzian", "gamma": 0.1},
            "time_step": dt, "time_steps": steps, "maxdim": 32,
            "cutoff": 1e-10, "truncation_tolerance": 1e-10,
        },
    })
    times = np.arange(steps + 1) * dt
    ok = True
    for index, q in enumerate(momenta):
        row = exact["q_points"][index]["temperatures"][0]
        poles = row["poles"]
        peak_exact = float(grid[int(np.argmax(row["spectrum"]))])
        point = mps["q_points"][index]
        peak_mps = float(grid[int(np.argmax(point["response"]["spectrum"]))])
        correlation = np.asarray([complex(c["real"], c["imag"])
                                  for c in point["derotated"]])
        reference = np.asarray([sum(p["weight"] * np.exp(-1j * p["omega"] * t)
                                    for p in poles) for t in times])
        phase = np.angle(np.vdot(reference, correlation))
        distance = np.linalg.norm(correlation - reference * np.exp(1j * phase)) / np.linalg.norm(reference)
        print("[%s] q=%s exact peak %.3f  mps peak %.3f  weight %.6f vs %.6f  C(t) distance %.4f"
              % (label, q, peak_exact, peak_mps, point["weight"],
                 row["thermodynamic_weight"], distance))
        # The q=0 elastic mode is dominated by the chi=32 truncation of its
        # equal-time weight (2%), so it is only required to stay elastic; the
        # inelastic q=(1/2,0,0) correlation must match to 1%.
        inelastic = np.any(np.abs(np.asarray(q)) > 0)
        ok = ok and abs(peak_mps - peak_exact) < 0.15 and distance < (0.01 if inelastic else 0.05)
    return ok


def main():
    # Real Heisenberg bonds (validated reference point) and the same cluster
    # with a complex, site-exchange-asymmetric DMI-like bond.
    ok = _check("heisenberg", 0.0)
    ok = _check("complex-dmi", 0.3) and ok
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
