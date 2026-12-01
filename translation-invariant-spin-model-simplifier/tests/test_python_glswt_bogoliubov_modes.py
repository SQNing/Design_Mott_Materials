"""The Bogoliubov eigenvector path of the GSWT solver.

The solver used to keep eigenvalues only, which is enough for a dispersion and
not enough for a weight. These checks pin the two properties the weight code
will rely on: the bands are exactly what the eigenvalue path produced, and the
eigenvectors are sigma3-orthonormal inside a degenerate group, where
``numpy.linalg.eig`` returns an arbitrary unnormalised basis.
"""
import sys
from pathlib import Path

import numpy
import pytest

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from lswt.python_glswt_solver import (
    _bdg_modes,
    _positive_branch_indices,
    _positive_branches,
    _sigma3_metric,
)


def _afm_like_block(amplitude=1.0, pairing=0.5):
    normal = numpy.array([[amplitude, 0.0], [0.0, amplitude]], dtype=complex)
    pair = numpy.array([[0.0, pairing], [pairing, 0.0]], dtype=complex)
    hamiltonian = numpy.block([[normal, pair], [pair.conjugate().T, normal.T]])
    hamiltonian = 0.5 * (hamiltonian + hamiltonian.conjugate().T)
    return _sigma3_metric(2) @ hamiltonian


def test_the_selected_indices_reproduce_the_band_order():
    values = numpy.array([0.5, -0.5, 0.5, 0.0, 2.0], dtype=complex)

    indices = _positive_branch_indices(values, 3)
    branches = _positive_branches(values, 3)

    assert [values[index] for index in indices] == list(branches)
    # The zero branch only survives when there are not enough positive ones.
    assert [values[index].real for index in indices] == pytest.approx([0.5, 0.5, 2.0])


def test_the_eigenvectors_are_sigma3_orthonormal_inside_a_degenerate_group():
    matrix = _afm_like_block()
    bands, modes = _bdg_modes(matrix, 2)

    assert len(bands) == 2
    assert bands[0] == pytest.approx(bands[1], abs=1e-12)
    metric = _sigma3_metric(2)
    gram = numpy.array([[mode.conjugate() @ metric @ other for other in modes] for mode in modes])
    assert numpy.allclose(gram, numpy.eye(2), atol=1e-10)


def test_every_mode_solves_its_own_eigenvalue_problem():
    matrix = _afm_like_block()
    bands, modes = _bdg_modes(matrix, 2)

    for omega, mode in zip(bands, modes):
        residual = matrix @ mode - omega * mode
        assert numpy.linalg.norm(residual) < 1e-10


def test_a_zero_branch_is_kept_without_a_singular_normalisation():
    """A Goldstone mode has no canonical normalisation, so it is returned as is."""
    amplitude, pairing = 1.0, 1.0
    matrix = _afm_like_block(amplitude, pairing)
    bands, modes = _bdg_modes(matrix, 2)

    assert bands[0] == pytest.approx(0.0, abs=1e-9)
    assert all(numpy.all(numpy.isfinite(mode)) for mode in modes)


def test_the_bands_are_unchanged_by_the_eigenvector_path():
    """The refactor must not move a single band."""
    matrix = _afm_like_block(1.3, 0.4)
    values = numpy.linalg.eigvals(matrix)

    expected = [float(numpy.real(value)) for value in _positive_branches(values, 2)]
    bands, _modes = _bdg_modes(matrix, 2)

    assert bands == expected
