"""DSQSS integration into the research solver registry and adapter dispatch."""

import sys
from pathlib import Path

import numpy as np

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))

from common.solver_capability_registry import registered_research_solver_capabilities
from quantum.tests.test_retained_ed import canonical, encoded, pair_model


def _chain_model():
    sz = np.diag([0.5, -0.5])
    sp = np.array([[0.0, 1.0], [0.0, 0.0]])
    pair = np.kron(sz, sz) + 0.5 * (np.kron(sp, sp.T) + np.kron(sp.T, sp))
    raw = pair_model(2, [], [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [{
        "observable_id": "moment", "site": 0, "basis_ref": "basis:retained_local",
        "components": ["z"], "units": "mu_B", "coordinate_frame": "input",
        "matrices": [encoded(sz)]}]}
    return canonical(raw)


def _settings():
    return {"backend": "dsqss", "supercell_shape": [4, 1, 1],
            "temperatures": [1.0], "processes": 4}


def test_registry_declares_an_environment_gated_dsqss_solver():
    entry = next(cap for cap in registered_research_solver_capabilities()
                 if cap["solver_id"] == "quantum-dsqss-dla")
    assert entry["connection"] == "environment-gated"
    assert set(entry["tasks"]) == {"quantum_thermodynamics", "quantum_finite_size"}
    assert "complex_projective_space" in entry["classical_spaces"]


def test_capability_reports_backend_not_connected_without_dsqss(monkeypatch):
    import quantum.dsqss_driver as driver
    monkeypatch.setattr(driver, "available", lambda: False)
    monkeypatch.setattr(driver, "backend_info", lambda: {
        "name": "DSQSS", "mode": "DLA", "root": None, "mpirun": None, "available": False})
    from research.adapters import capability_for
    capability = capability_for(_chain_model(), "quantum_thermodynamics", _settings())
    assert capability["status"] == "unsupported"
    assert "backend-not-connected" in capability["blocker"]


def test_capability_accepts_available_dsqss(monkeypatch):
    import quantum.dsqss_driver as driver
    monkeypatch.setattr(driver, "available", lambda: True)
    monkeypatch.setattr(driver, "backend_info", lambda: {
        "name": "DSQSS", "mode": "DLA", "root": "/tmp/dsqss",
        "mpirun": "/opt/homebrew/bin/mpirun", "available": True})
    from research.adapters import capability_for
    capability = capability_for(_chain_model(), "quantum_thermodynamics", _settings())
    assert capability["status"] == "supported", capability
    assert capability["solver_id"] == "quantum-dsqss-dla"


def test_capability_rejects_non_thermal_tasks():
    from research.adapters import capability_for
    capability = capability_for(_chain_model(), "quantum_low_energy", _settings())
    assert capability["status"] == "unsupported"
    assert "DSQSS" in capability["blocker"]


def test_run_calculation_dispatches_to_the_dsqss_driver(monkeypatch):
    import quantum.dsqss_driver as driver
    calls = {}

    def fake_solve(model, settings):
        calls["settings"] = dict(settings)
        return {"status": "ok", "task": "quantum_thermodynamics",
                "method": "dsqss-dla", "rows": [], "grid": [],
                "backend": {"name": "DSQSS", "mode": "DLA"}}

    monkeypatch.setattr(driver, "solve_dsqss", fake_solve)
    from research.adapters import run_calculation
    from research.contracts import code_identity, json_safe
    settings = _settings()
    capability = {"solver_id": "quantum-dsqss-dla"}
    inputs = {"task": "quantum_thermodynamics", "model": json_safe(_chain_model()),
              "settings": settings, "reference": None,
              "capability": capability,
              "code_identity": code_identity(),
              "result_id": "result:dsqss-test", "model_id": "model:dsqss-test"}
    result = run_calculation(inputs)
    assert calls["settings"]["backend"] == "dsqss"
    assert result["execution_status"] == "succeeded"
    assert result["scientific_status"] == "usable_within_scope"
    assert result["calculation"]["method"] == "dsqss-dla"
    kinds = [item["kind"] for item in result["diagnostics"]]
    assert "dsqss_sampling" in kinds
