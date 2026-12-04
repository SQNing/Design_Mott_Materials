"""Multi-dimensional supercells are opt-in for the MPS dynamics backend."""

import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))


def _model():
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    sz = np.diag([0.5, -0.5])
    sp = np.array([[0.0, 1.0], [0.0, 0.0]])
    pair = np.kron(sz, sz) + 0.5 * (np.kron(sp, sp.T) + np.kron(sp.T, sp))
    raw = pair_model(2, [(0, 0.2 * sz)],
                     [(0, 0, [1, 0, 0], pair), (0, 0, [0, 1, 0], pair)])
    raw["physical_observables"] = {
        "schema_version": "local-observables/v1",
        "operators": [{
            "observable_id": "magnetic_moment", "site": 0,
            "basis_ref": "basis:retained_local", "components": ["z"],
            "units": "mu_B", "coordinate_frame": "input",
            "matrices": [encoded(sz)],
        }],
    }
    return canonical(raw)


def _request(shape=None):
    return {"supercell_shape": [2, 2, 1], "max_memory_mb": 64,
            "dynamics": {
                "observable_id": "magnetic_moment", "component": "z",
                "momenta": [[0.5, 0.0, 0.0]],
                "frequency_grid": [0.0, 0.5, 1.0],
                "broadening": {"kind": "lorentzian", "gamma": 0.1},
                "time_step": 0.05, "time_steps": 4, "maxdim": 8,
                "cutoff": 1e-10, "truncation_tolerance": 1e-10,
                **(shape or {}),
            }}


def test_multidimensional_mps_requires_explicit_opt_in():
    from quantum.dynamical_response import prepare_dynamics
    with pytest.raises(ValueError, match="allow_multidimensional_mps"):
        prepare_dynamics(_model(), _request(), backend="mps")


def test_multidimensional_mps_accepts_the_flag():
    from quantum.dynamical_response import prepare_dynamics
    plan = prepare_dynamics(_model(), _request({"allow_multidimensional_mps": True}),
                            backend="mps")
    assert plan is not None
    assert plan["site_count"] == 4
    assert plan["local_operators"]
