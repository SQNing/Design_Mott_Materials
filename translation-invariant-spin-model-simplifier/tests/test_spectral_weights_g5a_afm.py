"""Stage G5a-AFM: the antiferromagnetic transverse weights against closed form.

The antiferromagnet is the second acceptance case for the spectral-weight
contract, and unlike the ferromagnet it has a degenerate branch: two transverse
polarisations at every q. What is physical is their total, and the total has to
reproduce the equal-time structure factor exactly.
"""
import math
import sys
from pathlib import Path

import numpy
import pytest

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from lswt.antiferromagnetic_weights import (
    _SIGMA3_COMBINED,
    _bdg_block,
    _positive_modes,
    antiferromagnetic_chain_spectral_weights,
    dispersion,
    transverse_static,
    transverse_weight,
)
from research.contracts import validate_spectral_weights_block

SPIN = 0.5
EXCHANGE = 1.0
Q_GRID = [0.25, 0.5, 1.0, math.pi / 2.0, 2.0, 2.5, math.pi]


def test_dispersion_matches_the_closed_form():
    for q in Q_GRID:
        expected = 2.0 * EXCHANGE * SPIN * abs(math.sin(q / 2.0))
        for value in dispersion(q, EXCHANGE, SPIN):
            assert value == pytest.approx(expected, abs=1e-12)


def test_the_branch_is_two_fold_degenerate():
    """Two transverse polarisations, and neither is singled out by the model."""
    for q in (0.5, 1.0, math.pi):
        values = dispersion(q, EXCHANGE, SPIN)
        assert len(values) == 2
        assert values[0] == pytest.approx(values[1], abs=1e-12)


def test_the_total_weight_reproduces_the_equal_time_structure_factor():
    """The sum rule, against a contraction computed on a different path."""
    for q in Q_GRID:
        assert transverse_weight(q, EXCHANGE, SPIN) == pytest.approx(
            transverse_static(q, EXCHANGE, SPIN), abs=1e-10
        )


def test_the_weight_follows_the_inverse_dispersion():
    """S^{xx}(q) = S / omega_q is the LSWT infrared law of the ordered phase."""
    for q in (0.05, 0.1, 0.5, 1.0, math.pi):
        omega = 2.0 * EXCHANGE * SPIN * abs(math.sin(q / 2.0))
        assert transverse_weight(q, EXCHANGE, SPIN) * omega == pytest.approx(
            SPIN, abs=1e-10
        )


def test_the_total_is_invariant_under_a_rotation_inside_the_degenerate_space():
    """Only the total is physical; the split between polarisations is a gauge."""
    q = 1.0
    left = _bdg_block(q, EXCHANGE, SPIN)
    right = _bdg_block(-q, EXCHANGE, SPIN)
    zero = numpy.zeros_like(left)
    combined = numpy.block([[left, zero], [zero, right]])
    modes = _positive_modes(_SIGMA3_COMBINED @ combined, _SIGMA3_COMBINED)
    coefficients = numpy.zeros(8, dtype=complex)
    coefficients[4] = coefficients[6] = 1.0
    coefficients[1] = coefficients[3] = numpy.exp(1j * q / 2.0)
    coefficients *= math.sqrt(SPIN / 2.0)

    reference = sum(abs(coefficients.conjugate() @ mode) ** 2 for mode in modes)
    generator = numpy.random.default_rng(11)
    size = len(modes)
    for _trial in range(3):
        raw = generator.normal(size=(size, size)) + 1j * generator.normal(size=(size, size))
        unitary, _ = numpy.linalg.qr(raw)
        rotated = [
            sum(unitary[m, n] * modes[m] for m in range(size)) for n in range(size)
        ]
        total = sum(abs(coefficients.conjugate() @ mode) ** 2 for mode in rotated)
        assert total == pytest.approx(reference, abs=1e-11)


def test_the_block_satisfies_the_contract_and_its_own_sum_rule():
    block = antiferromagnetic_chain_spectral_weights(SPIN, EXCHANGE, Q_GRID)

    validate_spectral_weights_block(block)
    assert block["status"] == "ok"
    assert block["normalization"] == "total_over_degenerate_branch"
    assert len(block["q_points"]) == len(Q_GRID)
    for point, static in zip(block["q_points"], block["sum_rule"]["values"]):
        total = sum(band["weight"] for band in point["bands"])
        assert total == pytest.approx(static, abs=1e-10)
        assert point["bands"][0]["omega"] == pytest.approx(
            2.0 * EXCHANGE * SPIN * abs(math.sin(point["q"][0] / 2.0)), abs=1e-12
        )


def test_the_goldstone_point_is_reported_instead_of_truncated():
    """At q = 0 the weight diverges; a finite number there would be a lie."""
    block = antiferromagnetic_chain_spectral_weights(SPIN, EXCHANGE, [0.0, 1.0])

    validate_spectral_weights_block(block)
    assert block["status"] == "unsupported"
    assert "q = 0.000000" in block["reason"]
