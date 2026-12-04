"""INS polarisation factor and spectrum export."""

import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))

from quantum.scattering import transverse_projector, transverse_spectrum, unit_wavevector, write_spectrum_table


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
