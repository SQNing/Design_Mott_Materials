"""Phase 3 tests: bond-corrected SSE estimators and cross-sector Lanczos dynamics."""
import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def _dressed_xxz_model(offdiag_bond=False):
    from quantum.tests.test_retained_ed import pair_model, canonical, encoded
    sx = np.array([[0.0, 0.5], [0.5, 0.0]])
    sy = np.array([[0.0, -0.5j], [0.5j, 0.0]])
    sz = np.diag([0.5, -0.5])
    # Sign-free antiferromagnetic XXZ on even periodic ring
    pair = np.real(np.kron(sz, sz) + 0.5 * (np.kron(sx, sx) + np.kron(sy, sy)))
    raw = pair_model(2, [(0, 0.2 * sz)], [(0, 0, [1, 0, 0], pair)])
    bond_mat = 0.25 * np.kron(sz, sz) if not offdiag_bond else 0.25 * np.kron(sx, sx)
    raw["physical_observables"] = {
        "schema_version": "local-observables/v1",
        "operators": [
            {
                "observable_id": "dressed_m",
                "site": 0,
                "basis_ref": "basis:retained_local",
                "components": ["z"],
                "units": "muB",
                "coordinate_frame": "input",
                "matrices": [encoded(sz)],
                "bond_corrections": [
                    {
                        "source": 0,
                        "target": 0,
                        "translation": [1, 0, 0],
                        "anchor": "source",
                        "order": 2,
                        "matrices": [encoded(bond_mat)],
                    }
                ],
            }
        ],
    }
    return canonical(raw)


def _dressed_spin1_model():
    from quantum.tests.test_retained_ed import pair_model, canonical, encoded
    z = np.diag([1.0, 0.0, -1.0])
    plus = np.sqrt(2.0) * np.diag(np.ones(2), 1)
    x = (plus + plus.T) / 2.0
    pair = np.kron(z, z) + 0.5 * (np.kron(plus, plus.T) + np.kron(plus.T, plus))
    raw = pair_model(3, [(0, 0.1 * (z @ z) + 0.15 * z)], [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {
        "schema_version": "local-observables/v1",
        "operators": [
            {
                "observable_id": "dressed_spin",
                "site": 0,
                "basis_ref": "basis:retained_local",
                "components": ["x", "z"],
                "units": "hbar",
                "coordinate_frame": "input",
                "matrices": [encoded(x), encoded(z)],
                "bond_corrections": [
                    {
                        "source": 0,
                        "target": 0,
                        "translation": [1, 0, 0],
                        "anchor": "source",
                        "order": 2,
                        "matrices": [
                            encoded(0.15 * (np.kron(x, z) + np.kron(z, x))),
                            encoded(0.2 * np.kron(z, z)),
                        ],
                    }
                ],
            }
        ],
    }
    return canonical(raw)


def test_sse_bond_corrected_binary_matches_exact_thermal_and_rejects_offdiag():
    from quantum.sse_driver import solve_sse, compile_sse
    from quantum.thermal_driver import solve_generic_thermodynamics

    with pytest.raises(ValueError, match="real diagonal"):
        compile_sse(
            _dressed_xxz_model(offdiag_bond=True),
            {
                "supercell_shape": [4, 1, 1],
                "temperatures": [1.0],
                "observable_id": "dressed_m",
                "component": "z",
            },
        )

    model = _dressed_xxz_model(offdiag_bond=False)
    exact = solve_generic_thermodynamics(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "temperatures": [1.0],
            "quantum_method": "exact",
            "observables": ["physical_observables", "physical_correlations"],
        },
    )
    assert exact["status"] == "ok"
    from research.contracts import restore_complex
    exact_op = exact["grid"][0]["physical_observables"]["operators"][0]
    exact_mean = float(np.mean([row[0] for row in exact_op["expectations"]]))
    corr_mat = np.asarray(restore_complex(exact_op["correlations"]["tensor"]), complex)
    exact_corr_01 = float(corr_mat[0, 0, 1, 0].real)

    sse = solve_sse(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "temperatures": [1.0],
            "observable_id": "dressed_m",
            "component": "z",
            "correlation_pairs": [[0, 1]],
            "chains": 4,
            "burn_in": 1000,
            "sweeps": 8000,
            "seed": 17,
        },
    )
    assert sse["status"] == "ok", sse
    assert sse["physical_definition"]["has_bond_corrections"] is True
    row = sse["grid"][0]
    m_val, m_se = row["moment_per_measured_site"]["value"], row["moment_per_measured_site"]["stderr"]
    c_val, c_se = row["correlations"][0]["value"], row["correlations"][0]["stderr"]
    assert abs(m_val - exact_mean) <= 4.0 * max(m_se, 1e-6)
    assert abs(c_val - exact_corr_01) <= 4.0 * max(c_se, 1e-6)


def test_sse_bond_corrected_multilevel_matches_exact_thermal():
    from quantum.sse_driver import solve_sse
    from quantum.thermal_driver import solve_generic_thermodynamics

    model = _dressed_spin1_model()
    exact = solve_generic_thermodynamics(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "temperatures": [2.0],
            "quantum_method": "exact",
            "observables": ["physical_observables"],
        },
    )
    exact_op = exact["grid"][0]["physical_observables"]["operators"][0]
    exact_mean = float(np.mean([row[1] for row in exact_op["expectations"]]))

    sse = solve_sse(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "temperatures": [2.0],
            "observable_id": "dressed_spin",
            "component": "z",
            "sse_charges": [{"name": "Sz", "local_values": [1, 0, -1]}],
            "chains": 4,
            "burn_in": 1000,
            "sweeps": 8000,
            "seed": 23,
        },
    )
    assert sse["status"] == "ok", sse
    row = sse["grid"][0]
    m_val, m_se = row["moment_per_measured_site"]["value"], row["moment_per_measured_site"]["stderr"]
    assert abs(m_val - exact_mean) <= 4.0 * max(m_se, 1e-6)


@pytest.mark.parametrize("component,expected_targets", [("z", [(0,)]), ("x", [(-1,), (1,)])])
def test_cross_sector_dynamics_matches_full_space_ed_with_dressed_operators(component, expected_targets):
    from quantum.retained_ed import solve_retained_low_energy
    from quantum.product_sectors import solve_product_ed

    # Use zero longitudinal field so ground state is uniquely in Sz=0
    from quantum.tests.test_retained_ed import pair_model, canonical, encoded
    z = np.diag([1.0, 0.0, -1.0])
    plus = np.sqrt(2.0) * np.diag(np.ones(2), 1)
    x = (plus + plus.T) / 2.0
    pair = np.kron(z, z) + 0.5 * (np.kron(plus, plus.T) + np.kron(plus.T, plus))
    raw = pair_model(3, [(0, 0.25 * (z @ z))], [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {
        "schema_version": "local-observables/v1",
        "operators": [
            {
                "observable_id": "dressed_spin",
                "site": 0,
                "basis_ref": "basis:retained_local",
                "components": ["x", "z"],
                "units": "hbar",
                "coordinate_frame": "input",
                "matrices": [encoded(x), encoded(z)],
                "bond_corrections": [
                    {
                        "source": 0,
                        "target": 0,
                        "translation": [1, 0, 0],
                        "anchor": "source",
                        "order": 2,
                        "matrices": [
                            encoded(0.15 * (np.kron(x, z) + np.kron(z, x))),
                            encoded(0.2 * np.kron(z, z)),
                        ],
                    }
                ],
            }
        ],
    }
    model = canonical(raw)
    grid = np.linspace(0.0, 6.0, 61).tolist()
    dyn_req = {
        "observable_id": "dressed_spin",
        "component": component,
        "momenta": [[0.0, 0.0, 0.0], [0.5, 0.0, 0.0]],
        "frequency_grid": grid,
        "broadening": {"kind": "lorentzian", "gamma": 0.15},
        "lanczos_steps": 64,
    }
    full_req = {"supercell_shape": [4, 1, 1], "eigenvalues": 2, "dynamics": dyn_req}
    full = solve_retained_low_energy(model, full_req)
    full_dyn = full["observables"]["dynamic"]["response"]
    assert full_dyn["status"] == "ok"

    sec_req = {
        "supercell_shape": [4, 1, 1],
        "eigenvalues": 2,
        "charge_sectors": [{"name": "Sz", "local_values": [1, 0, -1], "total": 0}],
        "dynamics": dyn_req,
    }
    sec = solve_product_ed(model, sec_req)
    assert sec["status"] == "ok"
    assert sec["dynamics"]["status"] == "ok"
    assert sec["observables"]["dynamic"]["response"]["status"] == "ok"
    assert sec["eigenvalues"][0] == pytest.approx(full["eigenvalues"][0], abs=1e-12)

    for p_full, p_sec in zip(full_dyn["q_points"], sec["dynamics"]["q_points"]):
        np.testing.assert_allclose(p_sec["spectral_density"], p_full["spectral_density"], atol=1e-11)
        assert p_sec["sum_rule"]["equal_time_connected"] == pytest.approx(p_full["sum_rule"]["equal_time_connected"], abs=1e-12)
        if p_sec["channels"]:
            got_targets = sorted(tuple(ch["target_charges"].values()) for ch in p_sec["channels"])
            for tgt in got_targets:
                assert tgt in expected_targets

    # Explicit target_charge_sectors filter on x component: Sz=+1 and Sz=-1 sum to full spectrum
    if component == "x":
        plus_only = solve_product_ed(model, {**sec_req, "dynamics": {**dyn_req, "target_charge_sectors": [{"Sz": 1}]}})
        minus_only = solve_product_ed(model, {**sec_req, "dynamics": {**dyn_req, "target_charge_sectors": [{"Sz": -1}]}})
        assert plus_only["dynamics"]["status"] == "ok" and minus_only["dynamics"]["status"] == "ok"
        for p_all, p_plus, p_minus in zip(
            sec["dynamics"]["q_points"], plus_only["dynamics"]["q_points"], minus_only["dynamics"]["q_points"]
        ):
            assert p_plus["pole_weight_sum"] + p_plus["excluded_channel_weight"] == pytest.approx(
                p_all["sum_rule"]["equal_time_connected"], abs=1e-12
            )
            assert p_plus["pole_weight_sum"] + p_minus["pole_weight_sum"] == pytest.approx(
                p_all["pole_weight_sum"], abs=1e-11
            )
            np.testing.assert_allclose(
                np.asarray(p_plus["spectral_density"]) + np.asarray(p_minus["spectral_density"]),
                np.asarray(p_all["spectral_density"]),
                atol=1e-11,
            )
