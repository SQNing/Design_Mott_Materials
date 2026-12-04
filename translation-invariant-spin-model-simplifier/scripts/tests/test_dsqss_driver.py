"""DSQSS adapter: model compilation, XXZ decomposition and log parsing."""

import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))

from quantum.dsqss_driver import (
    _onsite_parameters,
    compile_dsqss_inputs,
    kpoint_grid,
    parse_dsqss_log,
    parse_structure_factor,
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
    assert compiled["site_count"] == 4  # 4 cells x 1 basis site
    unitcell = compiled["unitcell"]
    assert len(unitcell["sites"]) == 1
    assert len(unitcell["bonds"]) == 1  # one representative bond per cell
    bond = unitcell["bonds"][0]
    assert bond["offset"] == [1, 0, 0] and bond["type"] == 0
    assert compiled["lattice_parameter"]["L"] == [4, 1, 1]
    assert compiled["lattice_parameter"]["bc"] == [True, True, True]
    # H = +S.S corresponds to DSQSS Jz = Jxy = -1
    assert abs(compiled["hamiltonian"]["Jz"][0] + 1.0) < 1e-12
    assert abs(compiled["hamiltonian"]["Jxy"][0] + 1.0) < 1e-12
    assert compiled["local_dimension"] == 2 and compiled["spin"] == 0.5


def test_kpoint_grid_maps_to_reciprocal_lattice_units():
    grid = kpoint_grid([4, 4, 1], [2, 2, 0])
    assert [0.0, 0.0, 0.0] in grid
    assert [0.5, 0.0, 0.0] in grid
    assert all(abs(k[2]) < 1e-12 for k in grid)


def test_parse_structure_factor(tmp_path):
    path = tmp_path / "sf.dat"
    path.write_text("R C0t0 = 1.325e-03 1.409e-04\nR C0t1 = 1.300e-03 1.400e-04\n"
                    "R C1t0 = 7.352e-02 3.180e-04\n", encoding="utf-8")
    entries = parse_structure_factor(path)
    assert abs(entries[(0, 0)][0] - 1.325e-3) < 1e-12
    assert abs(entries[(1, 0)][0] - 7.352e-2) < 1e-12
    assert len(entries) == 3


def test_parse_dsqss_log_reads_value_error_rows(tmp_path):
    log = tmp_path / "dsqss.log"
    log.write_text("C comment\nR ene = -4.05159254e-01 1.21966080e-03\n"
                   "R xmzu = 1.85744696e-33 1.69618855e-34\n", encoding="utf-8")
    values = parse_dsqss_log(log)
    assert abs(values["ene"][0] + 0.405159254) < 1e-9
    assert abs(values["ene"][1] - 0.00121966080) < 1e-12
    assert values["xmzu"][0] == pytest.approx(1.85744696e-33)


def _spin_one_matrices():
    import math
    s = 1.0
    m = np.array([1.0, 0.0, -1.0])
    sz = np.diag(m)
    sp = np.zeros((3, 3))
    sm = np.zeros((3, 3))
    for i in range(3):
        if i - 1 >= 0:
            sp[i - 1, i] = math.sqrt(s * (s + 1) - m[i] * (m[i] + 1))
        if i + 1 < 3:
            sm[i + 1, i] = math.sqrt(s * (s + 1) - m[i] * (m[i] - 1))
    return {"x": 0.5 * (sp + sm), "y": -0.5j * (sp - sm), "z": sz}


def test_onsite_parameters_recovers_single_ion_anisotropy():
    sz = _spin_one_matrices()["z"]
    matrix = 0.7 * np.eye(3) + 0.4 * (sz @ sz) + 0.2 * sz
    parameters = _onsite_parameters(matrix, sz, 1.0, 3)
    assert abs(parameters["constant"] - 0.7) < 1e-10
    assert abs(parameters["D"] - 0.4) < 1e-10
    assert abs(parameters["h"] + 0.2) < 1e-10  # -h*m matches +0.2*m
    assert parameters["anisotropic"] is True


def test_onsite_parameters_scales_with_the_g_factor():
    sz = _spin_one_matrices()["z"]
    moment = 2.0 * sz  # g = 2 retained-moment basis
    matrix = 0.5 * (moment @ moment) - 0.3 * moment
    parameters = _onsite_parameters(matrix, moment, 2.0, 3)
    assert abs(parameters["D"] - 0.5 * 4.0) < 1e-10
    assert abs(parameters["h"] - 0.3 * 2.0) < 1e-10


def test_onsite_parameters_rejects_non_z_anisotropy():
    sz = _spin_one_matrices()["z"]
    transverse = np.zeros((3, 3))
    transverse[0, 2] = transverse[2, 0] = 1.0  # Sx^2 - Sy^2 like term
    try:
        _onsite_parameters(transverse, sz, 1.0, 3)
    except ValueError as exc:
        assert "single-ion anisotropy" in str(exc)
    else:
        raise AssertionError("transverse onsite anisotropy must be rejected")


def _spin_one_chain_model(anisotropy=0.4, field=0.1):
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    spin = _spin_one_matrices()
    kron = np.kron
    pair = (kron(spin["x"], spin["x"]) + kron(spin["y"], spin["y"])
            + kron(spin["z"], spin["z"]))
    onsite = anisotropy * (spin["z"] @ spin["z"]) + field * spin["z"]
    raw = pair_model(3, [(0, onsite)], [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {"schema_version": "local-observables/v1",
                                   "operators": [{
                                       "observable_id": "moment", "site": 0,
                                       "basis_ref": "basis:retained_local",
                                       "components": ["x", "y", "z"], "units": "mu_B",
                                       "coordinate_frame": "input",
                                       "matrices": [encoded(spin["x"]), encoded(spin["y"]),
                                                    encoded(spin["z"])]}]}
    return canonical(raw)


def test_chain_with_single_ion_anisotropy_compiles():
    model = _spin_one_chain_model()
    compiled = compile_dsqss_inputs(model, {"supercell_shape": [4, 1, 1],
                                            "temperatures": [1.0]})
    hamiltonian = compiled["hamiltonian"]
    assert len(hamiltonian["D"]) == 1 and len(hamiltonian["h"]) == 1
    assert abs(hamiltonian["D"][0] - 0.4) < 1e-10
    assert abs(hamiltonian["h"][0] + 0.1) < 1e-10  # -h*m matches +0.1*m
    assert abs(hamiltonian["Jz"][0] + 1.0) < 1e-12
    assert compiled["local_dimension"] == 3 and compiled["spin"] == 1.0
    # A pure D (Sz)^2 term is stored entirely as D*m^2 by DSQSS, so no energy
    # offset is needed; a separate scalar identity part would be reported as an
    # offset instead (tested below).
    assert abs(compiled["energy_offset_meV_per_site"]) < 1e-12


def test_scalar_part_of_an_anisotropic_onsite_term_becomes_an_energy_offset():
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    spin = _spin_one_matrices()
    kron = np.kron
    pair = (kron(spin["x"], spin["x"]) + kron(spin["y"], spin["y"])
            + kron(spin["z"], spin["z"]))
    # Trace-removed anisotropy: D (Sz^2 - 2/3) = D Sz^2 - (2D/3) I.
    onsite = 0.4 * (spin["z"] @ spin["z"]) - (2.0 * 0.4 / 3.0) * np.eye(3)
    raw = pair_model(3, [(0, onsite)], [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {"schema_version": "local-observables/v1",
                                   "operators": [{
                                       "observable_id": "moment", "site": 0,
                                       "basis_ref": "basis:retained_local",
                                       "components": ["x", "y", "z"], "units": "mu_B",
                                       "coordinate_frame": "input",
                                       "matrices": [encoded(spin["x"]), encoded(spin["y"]),
                                                    encoded(spin["z"])]}]}
    model = canonical(raw)
    compiled = compile_dsqss_inputs(model, {"supercell_shape": [4, 1, 1],
                                            "temperatures": [1.0]})
    assert abs(compiled["hamiltonian"]["D"][0] - 0.4) < 1e-10
    assert abs(compiled["energy_offset_meV_per_site"] + 2.0 * 0.4 / 3.0) < 1e-10
