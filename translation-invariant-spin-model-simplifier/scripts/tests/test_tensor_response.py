"""Exact finite-temperature spectral tensor with off-diagonal cross terms."""

import sys
from pathlib import Path

import numpy as np

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))

from quantum.finite_temperature_response import (finite_temperature_response,
                                                 finite_temperature_tensor_response)
from quantum.scattering import (contract_transverse_tensor, finite_temperature_ins,
                                transverse_projector)


def _spin_matrices():
    sx = np.array([[0.0, 0.5], [0.5, 0.0]], dtype=complex)
    sy = np.array([[0.0, -0.5j], [0.5j, 0.0]], dtype=complex)
    sz = np.array([[0.5, 0.0], [0.0, -0.5]], dtype=complex)
    return {"x": sx, "y": sy, "z": sz}


def _anisotropic_model():
    """Heisenberg pair plus a field along z: breaks SU(2), so S^{xy} != 0."""
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    spin = _spin_matrices()
    kron = np.kron
    pair = 1.0 * (kron(spin["x"], spin["x"]) + kron(spin["y"], spin["y"])
                  + kron(spin["z"], spin["z"]))
    raw = pair_model(2, [(0, 0.4 * spin["x"]), (0, 0.4 * spin["y"]),
                         (0, 0.4 * spin["z"])],
                     [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {"schema_version": "local-observables/v1",
                                   "operators": [{
                                       "observable_id": "moment", "site": 0,
                                       "basis_ref": "basis:retained_local",
                                       "components": ["x", "y", "z"], "units": "mu_B",
                                       "coordinate_frame": "input",
                                       "matrices": [encoded(spin["x"]), encoded(spin["y"]),
                                                    encoded(spin["z"])]}]}
    return canonical(raw)


def _request(**overrides):
    settings = {"observable_id": "moment",
                "supercell_shape": [2, 1, 1], "temperatures": [1.0],
                "momenta": [[0.5, 0.5, 0.5]],
                "frequency_grid": np.linspace(-4.0, 4.0, 401).tolist(),
                "broadening": {"kind": "lorentzian", "gamma": 0.1},
                "max_dimension": 64, "max_memory_mb": 1024}
    settings.update(overrides)
    return settings


def test_diagonal_tensor_matches_the_single_component_response():
    model = _anisotropic_model()
    request = _request()
    tensor = finite_temperature_tensor_response(model, request)
    entry = tensor["q_points"][0]["temperatures"][0]["tensor"]
    for component in ("x", "y", "z"):
        response = finite_temperature_response(
            model, dict(request, component=component))
        spectrum = response["q_points"][0]["temperatures"][0]["spectrum"]
        assert np.allclose(np.asarray(entry[component + component]).real, spectrum,
                           atol=1e-10)


def test_off_diagonal_pairs_are_conjugate_and_nonzero():
    model = _anisotropic_model()
    tensor = finite_temperature_tensor_response(model, _request())
    entry = tensor["q_points"][0]["temperatures"][0]["tensor"]
    for first, second in (("x", "y"), ("x", "z"), ("y", "z")):
        forward = np.asarray(entry[first + second])
        backward = np.asarray(entry[second + first])
        assert np.allclose(backward, np.conj(forward), atol=1e-10)
    cross = np.asarray(entry["xy"])
    assert np.max(np.abs(cross)) > 1e-3  # the DMI term makes S^{xy} nonzero


def test_contraction_of_the_tensor_is_real_and_differs_from_diagonal_only():
    model = _anisotropic_model()
    request = _request()
    q = request["momenta"][0]
    tensor = finite_temperature_tensor_response(model, request)
    entry = tensor["q_points"][0]["temperatures"][0]["tensor"]
    spectra = {key: np.asarray(values) for key, values in entry.items()}
    projected = contract_transverse_tensor(spectra, q)
    matrix = np.array([[spectra["xx"], spectra["xy"], spectra["xz"]],
                       [spectra["yx"], spectra["yy"], spectra["yz"]],
                       [spectra["zx"], spectra["zy"], spectra["zz"]]])
    projector = transverse_projector(q)
    expected = np.einsum("ab,abw->w", projector, matrix).real
    assert np.allclose(projected, expected, atol=1e-10)
    diagonal_only = sum(projector["xyz".index(component), "xyz".index(component)]
                        * spectra[component + component].real for component in "xyz")
    assert np.max(np.abs(projected - diagonal_only)) > 1e-3
    # The exact contraction is non-negative up to Lorentzian-tail leakage.
    assert float(np.min(projected)) > -1e-3 * float(np.max(projected))


def test_ins_payload_supports_the_cross_term_path():
    model = _anisotropic_model()
    request = _request()
    diagonal = finite_temperature_ins(model, request)
    crossed = finite_temperature_ins(model, request, include_cross_terms=True)
    assert crossed["includes_cross_terms"] is True
    row_diagonal = diagonal["q_points"][0]["temperatures"][0]
    row_crossed = crossed["q_points"][0]["temperatures"][0]
    # The diagonal-only INS path and the full tensor path must differ when the
    # response has off-diagonal spin components.
    difference = np.max(np.abs(np.asarray(row_crossed["s_perp"])
                               - np.asarray(row_crossed["s_perp_diagonal_only"])))
    assert difference > 1e-3
    assert np.allclose(np.asarray(row_crossed["cross_terms"]),
                       np.asarray(row_crossed["s_perp"])
                       - np.asarray(row_crossed["s_perp_diagonal_only"]))
    exported = row_crossed["components"]
    for component in "xyz":
        assert np.max(np.abs(np.asarray(exported[component]))) > 0
