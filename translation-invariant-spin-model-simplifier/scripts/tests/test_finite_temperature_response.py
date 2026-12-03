"""Finite-temperature Lehmann response: detailed balance and a Gibbs check."""

import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))


def _spin_half_model():
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    sz = np.diag([0.5, -0.5])
    pair = np.kron(sz, sz)  # Ising-like so the finite cluster is trivially solvable
    raw = pair_model(2, [(0, 0.2 * sz)], [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {
        "schema_version": "local-observables/v1",
        "operators": [{
            "observable_id": "moment", "site": 0, "basis_ref": "basis:retained_local",
            "components": ["z"], "units": "mu_B", "coordinate_frame": "input",
            "matrices": [encoded(sz)],
        }],
    }
    return canonical(raw)


def _request(**extra):
    return {
        "supercell_shape": [2, 1, 1],
        "temperatures": [0.5, 2.0],
        "observable_id": "moment",
        "component": "z",
        "momenta": [[0.0, 0.0, 0.0], [0.5, 0.0, 0.0]],
        "frequency_grid": np.linspace(-3.0, 3.0, 121).tolist(),
        "broadening": {"kind": "lorentzian", "gamma": 0.05},
        "max_dimension": 64,
        **extra,
    }


def test_pole_detailed_balance_is_exact_and_spectrum_is_nonnegative():
    from quantum.finite_temperature_response import finite_temperature_response
    result = finite_temperature_response(_spin_half_model(), _request())
    assert result["status"] == "ok"
    assert result["dimension"] == 4
    for point in result["q_points"]:
        for temperature in point["temperatures"]:
            assert temperature["pole_detailed_balance_max_relative_error"] < 1e-10
            spectrum = np.asarray(temperature["spectrum"])
            assert np.all(spectrum >= -1e-12)
            # Lorentzian broadening is not detailed-balance preserving at finite
            # gamma; the diagnostic must at least be a finite number.
            diagnostic = temperature["broadened_detailed_balance_max_relative_error"]
            assert diagnostic is None or np.isfinite(diagnostic)


def test_dimension_cap_refuses_instead_of_truncating_the_boltzmann_sum():
    from quantum.finite_temperature_response import finite_temperature_response
    with pytest.raises(ValueError, match="max_dimension|dimension <="):
        finite_temperature_response(_spin_half_model(), _request(max_dimension=2))
