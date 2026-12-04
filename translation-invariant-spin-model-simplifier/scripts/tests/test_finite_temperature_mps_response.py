"""Purification-response driver: phase handling of the worker correlation.

The worker evolves the doubled Hamiltonian and reports no per-step phase; if a
payload does carry per-step phases (older worker), the driver must remove them.
Getting this wrong rotates the spectrum by a constant frequency, which is one
of the bugs found by the independent verification.
"""

import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))


def _model():
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    sz = np.diag([0.5, -0.5])
    pair = np.kron(sz, sz)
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


def _request():
    return {
        "supercell_shape": [4, 1, 1],
        "temperature": 1.0,
        "mps_maxdim": 8,
        "mps_beta_step": 0.1,
        "max_memory_mb": 256,
        "dynamics": {
            "observable_id": "moment",
            "component": "z",
            "momenta": [[0.0, 0.0, 0.0]],
            "frequency_grid": np.linspace(-3.0, 3.0, 241).tolist(),
            "broadening": {"kind": "lorentzian", "gamma": 0.05},
            "time_step": 0.1,
            "time_steps": 24,
            "maxdim": 8,
            "cutoff": 1e-10,
            "truncation_tolerance": 1e-10,
        },
    }


def _canned(omega, dt, steps, phase_per_step=0.0):
    times = np.arange(steps + 1) * dt
    values = np.exp(1j * (phase_per_step / dt) * times) * np.exp(-1j * omega * times)
    return {
        "status": "ok",
        "beta": 1.0,
        "energy": 0.0,
        "q_points": [{
            "q": [0.0, 0.0, 0.0],
            "weight": 1.0,
            "correlation": [{"real": float(z.real), "imag": float(z.imag)} for z in values],
            "time_step": dt,
            "time_steps": steps,
            "phase_steps": [phase_per_step] * steps,
        }],
    }


def _run(monkeypatch, canned):
    import quantum.finite_temperature_mps_response as module
    monkeypatch.setattr(module, "run_julia", lambda payload, **kwargs: canned)
    return module.mps_finite_temperature_response(_model(), _request())


def _peak(response):
    spectrum = np.asarray(response["q_points"][0]["response"]["spectrum"])
    grid = np.linspace(-3.0, 3.0, 241)
    return grid[int(np.argmax(spectrum))]


def test_worker_without_phase_keeps_the_correlation(monkeypatch):
    response = _run(monkeypatch, _canned(omega=0.7, dt=0.1, steps=24))
    assert abs(_peak(response) - 0.7) < 0.2
    derotated = np.asarray([complex(c["real"], c["imag"]) for c in response["q_points"][0]["derotated"]])
    raw = np.asarray([complex(c["real"], c["imag"]) for c in response["q_points"][0]["correlation"]])
    assert np.allclose(derotated, raw)


def test_reported_phase_steps_are_removed(monkeypatch):
    # A +0.5 rad per step artificial phase must be rotated out, leaving 0.7.
    response = _run(monkeypatch, _canned(omega=0.7, dt=0.1, steps=24, phase_per_step=0.5))
    assert abs(_peak(response) - 0.7) < 0.2
