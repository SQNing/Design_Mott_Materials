"""INS polarisation factor and spectrum export."""

import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))

from quantum.scattering import (
    finite_temperature_ins,
    reciprocal_basis,
    transverse_projector,
    transverse_spectrum,
    unit_wavevector,
    write_ins_json,
    write_spectrum_table,
)


def test_projector_is_idempotent_and_transverse():
    for q in ([0.5, 0.0, 0.0], [1.0, 1.0, 0.0], [0.3, -0.4, 0.5]):
        projector = transverse_projector(q)
        qhat = unit_wavevector(q)
        assert np.allclose(projector @ qhat, 0.0, atol=1e-12)
        assert np.allclose(projector @ projector, projector, atol=1e-12)
        assert abs(np.trace(projector) - 2.0) < 1e-12


def test_transverse_spectrum_picks_the_two_perpendicular_components():
    grid = np.linspace(0.0, 2.0, 5)
    spectra = {"x": np.full_like(grid, 1.0), "y": np.full_like(grid, 3.0), "z": np.full_like(grid, 5.0)}
    # q along z: both x and y contribute with weight one, z drops out.
    projected = transverse_spectrum(spectra, [0.0, 0.0, 1.0])
    assert np.allclose(projected, 4.0)
    # q along x: only y and z survive.
    projected = transverse_spectrum(spectra, [1.0, 0.0, 0.0])
    assert np.allclose(projected, 8.0)
    with pytest.raises(ValueError):
        transverse_spectrum(spectra, [0.0, 0.0, 0.0])


def test_spectrum_table_roundtrip(tmp_path):
    grid = np.linspace(0.0, 1.0, 4)
    path = write_spectrum_table(tmp_path / "table.csv", grid, [grid * 2.0], header=["S_perp"])
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert lines[0] == "omega,S_perp"
    assert len(lines) == 5
    assert lines[1].startswith("0.0,")


def _fake_model(components=("x", "y", "z")):
    return {"physical_observables": {"operators": [{
        "observable_id": "magnetic_moment", "components": list(components),
        "matrices": [None] * len(components),
    }]}}


def _fake_response(grid, spectra_by_component):
    # finite_temperature_response is monkeypatched; return the flat schema.
    def fake(model, request):
        component = request["component"]
        values = spectra_by_component[component]
        return {"q_points": [{
            "q": request["momenta"][0],
            "temperatures": [{"temperature": request["temperatures"][0],
                              "spectrum": values}],
        }]}
    return fake


def test_ins_projects_the_diagonal_components(monkeypatch):
    import quantum.finite_temperature_response as module
    grid = [0.0, 1.0, 2.0]
    monkeypatch.setattr(module, "finite_temperature_response",
                        _fake_response(grid, {"x": [1.0, 1.0, 1.0],
                                              "y": [2.0, 2.0, 2.0],
                                              "z": [3.0, 3.0, 3.0]}))
    request = {"temperatures": [4.0], "momenta": [[0.0, 0.0, 1.0]],
               "frequency_grid": grid, "observable_id": "magnetic_moment"}
    payload = finite_temperature_ins(_fake_model(), request)
    # q || z: x and y contribute with weight 1, z drops out.
    assert np.allclose(payload["q_points"][0]["temperatures"][0]["s_perp"], 3.0)
    assert payload["components"] == ["x", "y", "z"]


def test_ins_rejects_zero_q_by_default(monkeypatch):
    import quantum.finite_temperature_response as module
    grid = [0.0, 1.0]
    monkeypatch.setattr(module, "finite_temperature_response",
                        _fake_response(grid, {"x": [1.0, 1.0], "y": [1.0, 1.0], "z": [1.0, 1.0]}))
    request = {"temperatures": [4.0], "momenta": [[0.0, 0.0, 0.0]],
               "frequency_grid": grid, "observable_id": "magnetic_moment"}
    with pytest.raises(ValueError):
        finite_temperature_ins(_fake_model(), request)


def test_ins_zero_q_mean_fallback(monkeypatch):
    import quantum.finite_temperature_response as module
    grid = [0.0, 1.0]
    monkeypatch.setattr(module, "finite_temperature_response",
                        _fake_response(grid, {"x": [1.0, 1.0], "y": [2.0, 2.0], "z": [3.0, 3.0]}))
    request = {"temperatures": [4.0], "momenta": [[0.0, 0.0, 0.0]],
               "frequency_grid": grid, "observable_id": "magnetic_moment"}
    payload = finite_temperature_ins(_fake_model(), request, on_zero_q="mean")
    assert np.allclose(payload["q_points"][0]["temperatures"][0]["s_perp"], 2.0)


def test_ins_requires_matching_components():
    request = {"temperatures": [4.0], "momenta": [[0.5, 0.0, 0.0]],
               "frequency_grid": [0.0, 1.0], "observable_id": "moment"}
    with pytest.raises(ValueError):
        finite_temperature_ins(_fake_model(components=("a", "b")), request)


def test_ins_json_roundtrip(tmp_path):
    payload = {"q_points": [], "components": ["z"]}
    path = write_ins_json(tmp_path / "ins.json", payload)
    import json
    assert path.exists()
    assert json.loads(path.read_text(encoding="utf-8"))["components"] == ["z"]


def test_reciprocal_basis_is_orthonormal():
    lattice = np.array([[1.0, 0.0, 0.0],
                        [0.5, np.sqrt(3.0) / 2.0, 0.0],
                        [0.0, 0.0, 1.4]])
    reciprocal = reciprocal_basis(lattice)
    assert np.allclose(lattice @ reciprocal.T, 2.0 * np.pi * np.eye(3), atol=1e-12)


def test_cubic_lattice_projection_is_unchanged():
    # For a cubic lattice the reciprocal basis is diagonal, so qhat agrees with
    # the naive fractional-coordinate direction.
    lattice = np.eye(3) * 3.81
    lattice = np.diag([3.81, 3.81, 3.81])
    reciprocal = reciprocal_basis(lattice)
    q = [0.5, 0.0, 0.0]
    assert np.allclose(unit_wavevector(q, reciprocal), unit_wavevector(q))


def test_hexagonal_lattice_rotates_the_polarisation_factor():
    lattice = np.array([[1.0, 0.0, 0.0],
                        [0.5, np.sqrt(3.0) / 2.0, 0.0],
                        [0.0, 0.0, 1.4]])
    reciprocal = reciprocal_basis(lattice)
    qhat = unit_wavevector([1.0, 0.0, 0.0], reciprocal)
    assert np.allclose(qhat, [np.sqrt(3.0) / 2.0, -0.5, 0.0], atol=1e-12)
    spectra = {"x": [1.0], "y": [2.0], "z": [3.0]}
    naive = transverse_spectrum(spectra, [1.0, 0.0, 0.0])
    rotated = transverse_spectrum(spectra, [1.0, 0.0, 0.0],
                                  reciprocal_lattice=reciprocal)
    assert abs(float(naive[0]) - 5.0) < 1e-12
    assert abs(float(rotated[0]) - 4.75) < 1e-12


def test_finite_temperature_ins_uses_the_model_lattice(monkeypatch):
    import quantum.finite_temperature_response as module
    grid = [0.0, 1.0]
    monkeypatch.setattr(module, "finite_temperature_response",
                        _fake_response(grid, {"x": [1.0, 1.0], "y": [2.0, 2.0], "z": [3.0, 3.0]}))
    model = _fake_model()
    model["lattice_structure"] = {"lattice_vectors": [
        [1.0, 0.0, 0.0],
        [0.5, np.sqrt(3.0) / 2.0, 0.0],
        [0.0, 0.0, 1.4],
    ]}
    request = {"temperatures": [4.0], "momenta": [[1.0, 0.0, 0.0]],
               "frequency_grid": grid, "observable_id": "magnetic_moment"}
    payload = finite_temperature_ins(model, request)
    assert abs(payload["q_points"][0]["temperatures"][0]["s_perp"][0] - 4.75) < 1e-12
    assert payload["reciprocal_lattice"] is not None
