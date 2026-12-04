"""DSQSS adapter: model compilation, XXZ decomposition and log parsing."""

import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))

from quantum.dsqss_driver import (
    compile_dsqss_inputs,
    parse_dsqss_log,
    spin_operators,
    xxz_decomposition,
)


def _chain_model(sites=4, spin_half=True):
    from quantum.tests.test_retained_ed import canonical, pair_model
    sz = np.diag([0.5, -0.5])
    sp = np.array([[0.0, 1.0], [0.0, 0.0]])
    pair = np.kron(sz, sz) + 0.5 * (np.kron(sp, sp.T) + np.kron(sp.T, sp))
    return canonical(pair_model(2, [], [(0, 0, [1, 0, 0], pair)]))


def test_spin_operators_satisfy_su2_relations():
    operators = spin_operators(3)  # S = 1
    sz, sp, sm = operators["Sz"], operators["Sp"], operators["Sm"]
    assert np.allclose(sz, np.diag([1.0, 0.0, -1.0]))
    assert np.allclose(sp @ sm - sm @ sp, 2 * sz)
    assert np.allclose(np.linalg.matrix_power(sp, 3), 0.0)


def test_xxz_decomposition_recovers_the_coefficients():
    operators = spin_operators(4)  # S = 3/2
    sz, sp, sm = operators["Sz"], operators["Sp"], operators["Sm"]
    zz = np.kron(sz, sz)
    xx_yy = 0.5 * (np.kron(sp, sm) + np.kron(sm, sp))
    matrix = 0.7 * zz + 0.4 * xx_yy
    jz, jxy, residual, offset = xxz_decomposition(matrix, 4)
    assert abs(jz - 0.7) < 1e-10 and abs(jxy - 0.4) < 1e-10
    assert residual < 1e-10 and abs(offset) < 1e-10


def test_xxz_decomposition_rejects_non_xxz_terms():
    operators = spin_operators(2)
    sz, sp, sm = operators["Sz"], operators["Sp"], operators["Sm"]
    dmi = np.kron(sp, sm) - np.kron(sm, sp)  # DMI-like antisymmetric part
    with pytest.raises(ValueError):
        xxz_decomposition(dmi, 2)


def test_chain_compiles_to_dsqss_inputs():
    model = _chain_model()
    compiled = compile_dsqss_inputs(model, {"supercell_shape": [4, 1, 1],
                                            "temperatures": [1.0, 2.0]})
    assert compiled["site_count"] == 4
    assert len(compiled["bonds"]) == 4  # periodic chain: 4 bonds
    assert compiled["bonds"][0][2] == 0
    # H = +S.S corresponds to DSQSS Jz = Jxy = -1
    assert abs(compiled["hamiltonian"]["Jz"][0] + 1.0) < 1e-12
    assert abs(compiled["hamiltonian"]["Jxy"][0] + 1.0) < 1e-12
    assert compiled["local_dimension"] == 2 and compiled["spin"] == 0.5


def test_parse_dsqss_log_reads_value_error_rows(tmp_path):
    log = tmp_path / "dsqss.log"
    log.write_text("C comment\nR ene = -4.05159254e-01 1.21966080e-03\n"
                   "R xmzu = 1.85744696e-33 1.69618855e-34\n", encoding="utf-8")
    values = parse_dsqss_log(log)
    assert abs(values["ene"][0] + 0.405159254) < 1e-9
    assert abs(values["ene"][1] - 0.00121966080) < 1e-12
    assert values["xmzu"][0] == pytest.approx(1.85744696e-33)
