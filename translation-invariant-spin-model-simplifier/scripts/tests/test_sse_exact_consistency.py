"""Independent verification of the SSE driver against exact diagonalisation.

The verification task on studio2 (task-419) compared ``solve_sse`` with the
exact finite-temperature trace on an eight-site Heisenberg ring and found the
two energies statistically consistent at three temperatures (z = -0.38, +0.01
and +0.68 sigma, diagnostics passing).  This test pins that agreement down as a
regression: the SSE energy must sit within three standard errors of the exact
value.

The earlier ad-hoc runs that looked biased used ``measurement_interval=5`` with
a short burn-in, which under-samples the expansion and shifts the estimate; the
default measurement cadence with a longer burn-in is what this test exercises.
"""

import numpy as np

from quantum.sse_driver import solve_sse
from quantum.thermal_driver import solve_generic_thermodynamics
from quantum.tests.test_retained_ed import canonical, pair_model


def _heisenberg_ring():
    sx = np.array([[0.0, 0.5], [0.5, 0.0]])
    sy = np.array([[0.0, -0.5j], [0.5j, 0.0]])
    sz = np.diag([0.5, -0.5])
    pair = np.real(np.kron(sx, sx) + np.kron(sy, sy) + np.kron(sz, sz))
    return canonical(pair_model(2, [], [(0, 0, [1, 0, 0], pair)]))


def test_sse_energy_is_consistent_with_exact_diagonalisation():
    model = _heisenberg_ring()
    exact = solve_generic_thermodynamics(
        model,
        {"supercell_shape": [8, 1, 1], "temperatures": [1.0], "quantum_method": "exact"},
    )
    sse = solve_sse(
        model,
        {
            "supercell_shape": [8, 1, 1],
            "temperatures": [1.0],
            "chains": 4,
            "burn_in": 1500,
            "sweeps": 6000,
            "seed": 7,
        },
    )
    assert sse["status"] == "ok"
    exact_row = exact["grid"][0]
    sse_row = sse["grid"][0]
    assert sse_row["diagnostics"]["passed"] is True
    e_exact = exact_row["energy_per_site"]["value"]
    e_sse = sse_row["energy_per_site"]["value"]
    stderr = sse_row["energy_per_site"]["stderr"]
    assert abs(e_sse - e_exact) <= 3.0 * max(stderr, 1e-12), (
        "SSE energy %.6f differs from exact %.6f by more than three sigma (%.6f)"
        % (e_sse, e_exact, stderr)
    )
