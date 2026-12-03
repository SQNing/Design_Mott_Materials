"""Phase 4 VMC tests: open boundary, general charges, spatial symmetry, MLP/RBMModPhase, restarts."""
import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def _spin_half_af_model():
    from quantum.tests.test_retained_ed import pair_model, canonical
    sx = np.array([[0.0, 0.5], [0.5, 0.0]])
    sy = np.array([[0.0, -0.5j], [0.5j, 0.0]])
    sz = np.diag([0.5, -0.5])
    pair = np.real(np.kron(sx, sx) + np.kron(sy, sy) + np.kron(sz, sz))
    return canonical(pair_model(2, [], [(0, 0, [1, 0, 0], pair)]))


def _spin_one_af_model():
    from quantum.tests.test_retained_ed import pair_model, canonical
    z = np.diag([1.0, 0.0, -1.0])
    plus = np.sqrt(2.0) * np.diag(np.ones(2), 1)
    # Marshall-rotated bipartite AF spin-1 chain (exact same spectrum, stoquastic sign structure)
    pair = np.kron(z, z) - 0.5 * (np.kron(plus, plus.T) + np.kron(plus.T, plus))
    return canonical(pair_model(3, [(0, 0.2 * (z @ z))], [(0, 0, [1, 0, 0], pair)]))


def test_vmc_rejects_nonconserved_charge_and_inconsistent_symmetry_characters():
    from quantum.vmc_driver import compile_retained_vmc

    model = _spin_one_af_model()
    with pytest.raises(ValueError, match="conserve"):
        compile_retained_vmc(
            model,
            {
                "supercell_shape": [4, 1, 1],
                "charge_sectors": [{"name": "bad", "local_values": [0, 0, 1], "total": 1}],
            },
        )
    with pytest.raises(ValueError, match="inconsistent"):
        compile_retained_vmc(
            model,
            {
                "supercell_shape": [4, 1, 1],
                "symmetry_sector": {
                    "generators": [{"name": "P", "sites": [3, 2, 1, 0]}],
                    # P^2 = I, so character = i is inconsistent with P^2 = 1
                    "characters": {"P": {"kind": "complex", "re": 0.0, "im": 1.0}},
                },
            },
        )


def test_vmc_open_boundary_matches_exact_open_chain_live():
    from quantum.vmc_driver import solve_quantum_vmc
    from quantum.retained_operators import compile_retained_operators

    model = _spin_half_af_model()
    # Exact open 4-site S=1/2 Heisenberg ground energy
    ops = compile_retained_operators(model, [4, 1, 1], boundary="open")
    h_mat = np.zeros((16, 16), float)
    for (i, j), m in ops.terms:
        for a in range(16):
            da = [(a >> (3 - k)) & 1 for k in range(4)]
            for b in range(16):
                db = [(b >> (3 - k)) & 1 for k in range(4)]
                if all(da[k] == db[k] for k in range(4) if k not in (i, j)):
                    h_mat[a, b] += m[da[i] * 2 + da[j], db[i] * 2 + db[j]].real
    e0_open = float(np.linalg.eigvalsh(h_mat)[0])

    res = solve_quantum_vmc(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "boundary": "open",
            "ansatz": "rbm_multival",
            "vmc_sampler": "full_sum",
            "vmc_n_iter": 150,
            "vmc_learning_rate": 0.05,
            "observables": False,
            "seed": 11,
        },
    )
    assert res["status"] == "ok", res
    assert res["boundary"] == "open"
    assert res["energy"] == pytest.approx(e0_open, abs=1e-3)


def test_vmc_general_charge_sector_full_sum_and_metropolis_live():
    from quantum.vmc_driver import solve_quantum_vmc
    from quantum.product_sectors import solve_product_ed

    model = _spin_one_af_model()
    charge = [{"name": "Sz", "local_values": [1, 0, -1], "total": 0}]
    ed = solve_product_ed(model, {"supercell_shape": [4, 1, 1], "eigenvalues": 1, "charge_sectors": charge})
    e0 = float(ed["eigenvalues"][0])

    # 1) Constrained FullSumState (19 states instead of 81)
    fs = solve_quantum_vmc(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "charge_sectors": charge,
            "ansatz": "rbm_multival",
            "vmc_sampler": "full_sum",
            "vmc_n_iter": 150,
            "vmc_learning_rate": 0.05,
            "observables": False,
            "seed": 13,
        },
    )
    assert fs["status"] == "ok", fs
    assert fs["sampling"]["enumerated_states"] == 19
    assert fs["charge_symmetry"]["totals"] == [0]
    assert fs["energy"] == pytest.approx(e0, abs=1e-3)

    # 2) Constrained MetropolisSampler using GeneralChargeExchangeRule + restarts
    mc = solve_quantum_vmc(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "charge_sectors": charge,
            "ansatz": "rbm_multival",
            "vmc_sampler": "metropolis",
            "vmc_n_iter": 250,
            "vmc_restarts": 2,
            "vmc_n_samples": 1024,
            "vmc_final_samples": 4096,
            "vmc_n_chains": 8,
            "vmc_learning_rate": 0.01,
            "vmc_sr_diag_shift": 0.1,
            "vmc_variance_tol": 0.05,
            "observables": False,
            "seed": 17,
        },
    )
    assert mc["status"] in {"ok", "inconclusive"}, mc
    assert mc["sampling"]["transition_rule"] == "general-charge-pair-exchange"
    assert abs(mc["energy"] - e0) < 0.05


@pytest.mark.parametrize("ansatz,extra", [
    ("mlp", {"mlp_hidden_dims": [12, 6]}),
    ("rbm_modphase", {"rbm_alpha": 2}),
])
def test_vmc_new_ansatze_space_symmetry_and_restarts_live(ansatz, extra):
    from quantum.vmc_driver import solve_quantum_vmc
    from quantum.product_sectors import solve_product_ed

    model = _spin_half_af_model()
    ed = solve_product_ed(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "eigenvalues": 1,
            "charge_sectors": [{"name": "Sz", "local_values": [1, -1], "total": 0}],
        },
    )
    e0 = float(ed["eigenvalues"][0])

    d4 = {
        "generators": [
            {"name": "T", "sites": [1, 2, 3, 0]},
            {"name": "P", "sites": [3, 2, 1, 0]},
        ],
        "characters": {"T": 1.0, "P": 1.0},
    }
    res = solve_quantum_vmc(
        model,
        {
            "supercell_shape": [4, 1, 1],
            "ansatz": ansatz,
            **extra,
            "charge_sectors": [{"name": "Sz", "local_values": [1, -1], "total": 0}],
            "symmetry_sector": d4,
            "vmc_sampler": "full_sum",
            "vmc_restarts": 2,
            "vmc_n_iter": 120,
            "vmc_learning_rate": 0.05,
            "observables": False,
            "seed": 21,
        },
    )
    assert res["status"] == "ok", res
    assert res["ansatz"] == ansatz
    assert res["space_symmetry"]["group_order"] == 8
    assert len(res["restarts"]) == 2
    assert res["restart_energy_spread"] >= 0.0
    assert res["energy"] == pytest.approx(e0, abs=1e-3)
