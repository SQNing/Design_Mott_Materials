import sys
from pathlib import Path

import pytest

SKILL_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from research.contracts import validate_observables_block, validate_spectral_weights_block


def _block(**overrides):
    block = {
        "status": "ok",
        "polarization": "z",
        "broadening": {"kind": "none"},
        "q_points": [
            {"q": [0.0, 0.0, 0.0], "bands": [{"omega": 0.0, "weight": 0.0},
                                            {"omega": 12.5, "weight": 0.375}]},
        ],
        "sum_rule": {"kind": "static_structure_factor", "values": [0.375]},
    }
    block.update(overrides)
    return block


def test_a_consistent_block_passes():
    assert validate_spectral_weights_block(_block())["status"] == "ok"


def test_weights_that_do_not_add_up_are_rejected():
    """The sum rule is the only check that catches a mis-dressed operator."""
    with pytest.raises(ValueError, match="sum_rule disagrees"):
        validate_spectral_weights_block(_block(sum_rule={"kind": "static_structure_factor",
                                                         "values": [0.5]}))


def test_deferred_needs_a_reason():
    with pytest.raises(ValueError, match="requires a reason"):
        validate_spectral_weights_block({"status": "deferred"})
    assert validate_spectral_weights_block(
        {"status": "deferred", "reason": "G5a not implemented"})["status"] == "deferred"


def test_negative_weight_is_rejected():
    block = _block(q_points=[{"q": [0.0, 0.0, 0.0],
                              "bands": [{"omega": 1.0, "weight": -0.5}]}],
                   sum_rule={"kind": "static_structure_factor", "values": [-0.5]})
    with pytest.raises(ValueError, match="non-negative"):
        validate_spectral_weights_block(block)


def test_lorentzian_broadening_needs_a_width():
    with pytest.raises(ValueError, match="numeric gamma"):
        validate_spectral_weights_block(_block(broadening={"kind": "lorentzian"}))


def test_the_observables_block_routes_into_the_new_check():
    observables = {
        "schema_version": "observables/v1",
        "provenance": {"backend": "python-glswt", "cluster": "c", "sector": "s",
                       "convergence": "ok", "state": "ground"},
        "static": {"energy": -1.0},
        "dynamic": {"spectral_weights": _block(sum_rule={"kind": "static_structure_factor",
                                                         "values": [1.0]})},
    }
    with pytest.raises(ValueError, match="sum_rule disagrees"):
        validate_observables_block(observables)
