"""G5a acceptance: the ferromagnetic chain's weights are exact."""
import math
import sys
from pathlib import Path

import pytest

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from lswt.spectral_weights import harmonic_fm_spectral_weights
from research.contracts import validate_spectral_weights_block

Q_GRID = [0.0, math.pi / 2.0, math.pi]
SPIN = 0.5
EXCHANGE = 1.0


def _block():
    return harmonic_fm_spectral_weights(SPIN, EXCHANGE, Q_GRID)


def test_block_passes_the_contract():
    assert validate_spectral_weights_block(_block())["status"] == "ok"


def test_dispersion_matches_the_toy_branch():
    """omega_q = 2 |J| S (1 - cos q), so omega(pi) = 4 |J| S."""
    block = _block()
    for q, point in zip(Q_GRID, block["q_points"]):
        expected = max(0.0, 2.0 * EXCHANGE * SPIN * (1.0 - math.cos(q)))
        assert point["bands"][0]["omega"] == pytest.approx(expected)
    assert block["q_points"][-1]["bands"][0]["omega"] == pytest.approx(4.0 * EXCHANGE * SPIN)


def test_every_band_carries_the_full_weight():
    """S_q^x on the polarised ground state exhausts the weight: w = S per q."""
    block = _block()
    assert block["sum_rule"]["values"] == [SPIN for _ in Q_GRID]
    for point, value in zip(block["q_points"], block["sum_rule"]["values"]):
        total = sum(band["weight"] for band in point["bands"])
        assert total == pytest.approx(value)


def test_sum_rule_is_not_a_decoration():
    """Swap in a wrong static factor and the contract rejects the block."""
    block = _block()
    block["sum_rule"]["values"][1] *= 1.01
    with pytest.raises(ValueError, match="sum_rule disagrees"):
        validate_spectral_weights_block(block)
