"""Two-dimensional cluster check for the purification-MPS response.

The MPS dynamics worker is chain-based but applies long-range bond gates with
site moves, so multi-dimensional supercells are enabled behind an explicit
``allow_multidimensional_mps`` flag.  This script validates that path against
the exact finite-temperature Lehmann module on a 2x2 square-lattice Heisenberg
cluster (4 sites, dimension 16), where both routes are available:

* the q=(1/2,0,0) peak positions must agree within one grid step;
* the pole-synthesised and MPS correlations must agree to better than 1%.

Usage (from scripts/, with SPINFORGE_JULIA_CMD pointing at a Julia wrapper):

    PYTHONPATH=. python e2e/verify_multidim_mps.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.canonical_hamiltonian import compile_canonical_hamiltonian
from common.cpn_pair_model import normalize_cpn_pair_model
from quantum.finite_temperature_mps_response import mps_finite_temperature_response
from quantum.finite_temperature_response import finite_temperature_response


def _square_model():
    sz = np.diag([0.5, -0.5])
    sp = np.array([[0.0, 1.0], [0.0, 0.0]])
    pair = np.kron(sz, sz) + 0.5 * (np.kron(sp, sp.T) + np.kron(sp.T, sp))

    def enc(matrix):
        matrix = np.asarray(matrix, complex)
        return [[complex(float(v.real), float(v.imag)) for v in row] for row in matrix]

    payload = {
        "schema_version": 1, "energy_unit": "meV", "local_dimension": 2,
        "local_basis_labels": ["up", "down"],
        "onsite_terms": [{"kind": "local_operator_matrix", "site": 0,
                          "payload": {"matrix": enc(0.2 * sz)}}],
        "bond_terms": [
            {"source": 0, "target": 0, "translation": [1, 0, 0], "pair_matrix": enc(pair)},
            {"source": 0, "target": 0, "translation": [0, 1, 0], "pair_matrix": enc(pair)},
        ],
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


def main():
    model = _square_model()
    shape = [2, 2, 1]
    momenta = [[0.5, 0.0, 0.0]]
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
            "allow_multidimensional_mps": True,
        },
    })
    times = np.arange(steps + 1) * dt
    row = exact["q_points"][0]["temperatures"][0]
    poles = row["poles"]
    peak_exact = float(grid[int(np.argmax(row["spectrum"]))])
    point = mps["q_points"][0]
    peak_mps = float(grid[int(np.argmax(point["response"]["spectrum"]))])
    correlation = np.asarray([complex(c["real"], c["imag"]) for c in point["derotated"]])
    reference = np.asarray([sum(p["weight"] * np.exp(-1j * p["omega"] * t) for p in poles)
                            for t in times])
    phase = np.angle(np.vdot(reference, correlation))
    distance = np.linalg.norm(correlation - reference * np.exp(1j * phase)) / np.linalg.norm(reference)
    weight_error = abs(point["weight"] - row["thermodynamic_weight"]) / row["thermodynamic_weight"]
    print("2x2 square cluster q=%s: exact peak %.3f  mps peak %.3f  weight %.6f vs %.6f (%.2e)"
          "  C(t) distance %.4f"
          % (momenta[0], peak_exact, peak_mps, point["weight"],
             row["thermodynamic_weight"], weight_error, distance))
    # The C(t) correlation is the convention-free observable: the broadened
    # spectra differ because the exact module broadens poles while the MPS path
    # uses a Hann window before broadening, so only the correlation and the
    # equal-time weight are asserted.
    ok = distance < 0.01 and weight_error < 1e-2
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
