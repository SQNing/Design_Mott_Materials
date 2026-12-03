"""Symmetry- and charge-blocked exact/TPQ finite-temperature public entry tests."""
import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def _spin_one_chain_model():
    from quantum.tests.test_retained_ed import pair_model, canonical, encoded
    z = np.diag([-1.0, 0.0, 1.0])
    plus = np.sqrt(2.0) * np.diag(np.ones(2), -1)
    pair = np.kron(z, z) + 0.5 * (np.kron(plus, plus.T) + np.kron(plus.T, plus))
    raw = pair_model(3, [(0, 0.15 * (z @ z))], [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {
        "schema_version": "local-observables/v1",
        "operators": [
            {
                "observable_id": "spin",
                "site": 0,
                "basis_ref": "basis:retained_local",
                "components": ["x", "z"],
                "units": "hbar",
                "coordinate_frame": "input",
                "matrices": [encoded((plus + plus.T) / 2), encoded(z)],
            }
        ],
    }
    return canonical(raw)


def test_full_gibbs_conserved_charges_and_nonabelian_irrep_match_unblocked_exact():
    from quantum.thermal_driver import solve_generic_thermodynamics

    model = _spin_one_chain_model()
    base_req = {
        "supercell_shape": [4, 1, 1],
        "betas": [0.0, 0.5, 1.2],
        "quantum_method": "exact",
        "observables": ["physical_observables", "physical_correlations"],
        "return_probabilities": True,
        "basis_samples": 12,
        "seed": 7,
    }
    ref = solve_generic_thermodynamics(model, base_req)
    assert ref["status"] == "ok"

    # 1) Full-Gibbs charge blocking only (Sz = -4..+4, 9 sectors, max dim 19 vs 81)
    by_charge = solve_generic_thermodynamics(
        model,
        {
            **base_req,
            "conserved_charges": [{"name": "Sz", "local_values": [-1, 0, 1]}],
        },
    )
    assert by_charge["status"] == "ok"
    assert by_charge["method"] == "exact-spectrum-sectors"
    assert by_charge["ensemble"] == "full_gibbs"
    assert by_charge["method_selection"]["sector_count"] == 9
    assert by_charge["method_selection"]["max_sector_dimension"] == 19
    assert by_charge["method_selection"]["total_sector_dimension"] == 81

    # 2) Full-Gibbs charge + non-Abelian D4 symmetry (translation + reflection)
    d4_sym = {
        "generators": [
            {"name": "T", "sites": [1, 2, 3, 0]},
            {"name": "P", "sites": [3, 2, 1, 0]},
        ]
    }
    by_both = solve_generic_thermodynamics(
        model,
        {
            **base_req,
            "conserved_charges": [{"name": "Sz", "local_values": [-1, 0, 1]}],
            "symmetry_sector": d4_sym,
        },
    )
    assert by_both["status"] == "ok"
    assert by_both["method_selection"]["max_sector_dimension"] < 19
    assert by_both["method_selection"]["total_sector_dimension"] == 81

    for variant in (by_charge, by_both):
        for r_ref, r_var in zip(ref["grid"], variant["grid"]):
            for key in ("energy", "heat_capacity", "entropy", "log_partition_function"):
                assert r_var[key]["value"] == pytest.approx(r_ref[key]["value"], rel=0, abs=1e-12)
            if r_ref["free_energy"] is not None:
                assert r_var["free_energy"]["value"] == pytest.approx(r_ref["free_energy"]["value"], rel=0, abs=1e-12)
            np.testing.assert_allclose(r_var["basis_probabilities"], r_ref["basis_probabilities"], atol=1e-12)
            assert len(r_var["basis_samples"]["configurations"]) == 12
            # Check physical observables match
            for k in r_ref["observables"]:
                assert r_var["observables"][k]["value"] == pytest.approx(r_ref["observables"][k]["value"], rel=0, abs=1e-12)


def test_fixed_charge_sector_and_single_irrep_exact():
    from quantum.thermal_driver import solve_generic_thermodynamics
    from quantum.product_sectors import prepare_product_ed, solve_product_ed

    model = _spin_one_chain_model()
    req = {
        "supercell_shape": [4, 1, 1],
        "betas": [0.5, 1.5],
        "quantum_method": "exact",
        "charge_sectors": [{"name": "Sz", "local_values": [-1, 0, 1], "total": 0}],
        "symmetry_sector": {
            "generators": [{"name": "T", "sites": [1, 2, 3, 0]}],
            "characters": {"T": 1.0},
        },
    }
    res = solve_generic_thermodynamics(model, req)
    assert res["status"] == "ok"
    assert res["ensemble"] == "fixed_charge_and_symmetry_sector"
    assert res["method_selection"]["sector_count"] == 1

    # Compare directly against ED full spectrum of the exact same sector
    ed_req = {
        "supercell_shape": [4, 1, 1],
        "eigenvalues": "all",
        "charge_sectors": req["charge_sectors"],
        "symmetry_sector": req["symmetry_sector"],
    }
    ed = solve_product_ed(model, ed_req)
    evals = np.asarray(ed["eigenvalues"], float)
    assert len(evals) == res["method_selection"]["total_sector_dimension"]
    for row in res["grid"]:
        beta = row["beta"]
        e0 = float(np.min(evals))
        w = np.exp(-beta * (evals - e0))
        z = float(w.sum())
        p = w / z
        e_exact = float(p @ evals)
        c_exact = float(beta**2 * (p @ ((evals - e_exact) ** 2)))
        lnz_exact = float(np.log(z) - beta * e0)
        assert row["energy"]["value"] == pytest.approx(e_exact, abs=1e-12)
        assert row["heat_capacity"]["value"] == pytest.approx(c_exact, abs=1e-12)
        assert row["log_partition_function"]["value"] == pytest.approx(lnz_exact, abs=1e-12)


def test_symmetry_blocked_tpq_combines_sectors_with_jackknife_errors():
    from quantum.thermal_driver import solve_generic_thermodynamics

    model = _spin_one_chain_model()
    ref = solve_generic_thermodynamics(
        model,
        {"supercell_shape": [4, 1, 1], "betas": [0.5, 1.0], "quantum_method": "exact"},
    )
    tpq = solve_generic_thermodynamics(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "betas": [0.5, 1.0],
            "quantum_method": "tpq",
            "thermal_exact_threshold": 1,  # force TPQ even on small sectors
            "random_samples": 32,
            "krylov_steps": 32,
            "seed": 19,
            "conserved_charges": [{"name": "Sz", "local_values": [-1, 0, 1]}],
        },
    )
    assert tpq["status"] == "ok"
    assert tpq["method"] == "tpq-lanczos-sectors"
    assert tpq["convergence"]["krylov_converged"] is True
    for r_ref, r_tpq in zip(ref["grid"], tpq["grid"]):
        for key in ("energy", "heat_capacity", "entropy", "log_partition_function"):
            diff = abs(r_tpq[key]["value"] - r_ref[key]["value"])
            se = max(r_tpq[key]["stderr"], 1e-12)
            assert diff <= 4.0 * se + 1e-6, (key, r_tpq[key], r_ref[key])


def test_nonconserved_charge_and_invalid_combinations_rejected():
    from quantum.thermal_driver import prepare_thermal

    model = _spin_one_chain_model()
    with pytest.raises(ValueError, match="conserve"):
        prepare_thermal(
            model,
            {
                "supercell_shape": [4, 1, 1],
                "betas": [0.5],
                "quantum_method": "exact",
                "conserved_charges": [{"name": "bad", "local_values": [0, 0, 1]}],
            },
        )
    with pytest.raises(ValueError, match="symmetry_sector"):
        prepare_thermal(
            model,
            {
                "supercell_shape": [4, 1, 1],
                "betas": [0.5],
                "quantum_method": "mps",
                "symmetry_sector": {"generators": [{"name": "T", "sites": [1, 2, 3, 0]}]},
            },
        )
