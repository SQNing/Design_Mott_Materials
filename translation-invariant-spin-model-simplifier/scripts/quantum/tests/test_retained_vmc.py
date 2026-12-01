"""General local matrices in NetKet, with ED and actual sampling checks."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_retained_ed import pair_model, canonical, dense_reference
from test_retained_dmrg import complex_model
from research.examples import request_for
from research.workflow import prepare_research_task, execute_research_action


def test_retained_vmc_compiles_beyond_ed_limit_in_three_dimensions():
    from quantum.vmc_driver import compile_retained_vmc
    model = canonical(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    spec = compile_retained_vmc(model, {"supercell_shape": [3, 2, 2],
        "vmc_sampler": "metropolis", "vmc_n_samples": 32, "vmc_n_chains": 2, "rbm_alpha": 1})
    assert spec["site_count"] == 12  # 3^12 is beyond the default ED cap.
    assert spec["mps_order"] == list(range(12))
    assert "spin" not in spec and spec["conserve_sz"] is False


def test_netket_full_operator_matches_independent_complex_reference(tmp_path):
    from quantum.vmc_driver import compile_retained_vmc, _probe_netket
    executable, available, _ = _probe_netket()
    if not available:
        pytest.skip("NetKet environment unavailable")
    raw, onsite, bonds, shape = complex_model(multisite=True)
    spec = compile_retained_vmc(canonical(raw), {"supercell_shape": shape})
    tiny = 1e-18 * np.array([[0, 1j, 0], [-1j, 0, 0], [0, 0, 0]])
    tiny_spec = compile_retained_vmc(canonical(pair_model(3, [(0, tiny)], [])),
                                    {"supercell_shape": [1, 1, 1]})
    path = tmp_path / "operators.json"
    path.write_text(json.dumps([spec, tiny_spec]))
    script = """import json,sys,netket as nk
from quantum.run_vmc_netket import build_hamiltonian
out=[]
for spec in json.load(open(sys.argv[1])):
 hi,h,_=build_hamiltonian(nk,spec); m=h.to_dense()
 out.append({'real':m.real.tolist(),'imag':m.imag.tolist(),'states':hi.all_states().tolist()})
print(json.dumps(out))
"""
    completed = subprocess.run([executable, "-c", script, str(path)],
                               capture_output=True, text=True, check=True)
    outputs = json.loads(completed.stdout.strip().splitlines()[-1])
    matrix = np.array(outputs[0]["real"]) + 1j * np.array(outputs[0]["imag"])
    expected = dense_reference(3, shape, 2, onsite, bonds)
    assert np.allclose(matrix, expected, atol=1e-12)
    assert outputs[0]["states"][0] == [0, 0] and outputs[0]["states"][-1] == [2, 2]
    assert outputs[1]["imag"][0][1] == 1e-18


def run_vmc(tmp_path, raw, settings):
    request = request_for(raw, "Solve general retained operators variationally.",
                          ["quantum_ground_state_vmc"])
    request["budget"]["max_wall_time_seconds"] = 1200
    run = tmp_path / "vmc"
    assert prepare_research_task(request, run)["status"] == "ready"
    return execute_research_action(run, {"action_id": "vmc", "type": "calculate",
        "task": "quantum_ground_state_vmc", "reason": "Validate the complete variational route.",
        "settings": settings}, wait=True)


def test_real_complex_three_level_vmc_optimization_matches_ed(tmp_path):
    raw, onsite, bonds, shape = complex_model(multisite=True)
    values, vectors = np.linalg.eigh(dense_reference(3, shape, 2, onsite, bonds))
    expected = values[0]
    result = run_vmc(tmp_path, raw, {"supercell_shape": shape, "vmc_sampler": "full_sum",
        "vmc_n_iter": 400, "vmc_learning_rate": .05, "seed": 9,
        "vmc_variance_tol": 1e-6, "observables": ["local_density_matrices"], "crosscheck": True})
    assert result["scientific_status"] == "usable_within_scope", result
    calc = result["calculation"]
    assert calc["energy"] >= expected - 1e-10
    assert calc["energy"] == pytest.approx(expected, abs=2e-6)
    assert "spin" not in calc and calc["local_dimension"] == 3
    assert calc["claim_level"] == "variational_upper_bound"
    assert calc["cross_validation"]["consistent"] is True
    assert calc["sampling"]["method"] == "full_sum"
    state = vectors[:, 0].reshape(3, 3)
    density = calc["observables"]["local_density_matrices"]
    for site, expected_rho in enumerate((state @ state.conj().T, state.T @ state.conj())):
        record = density[site]
        assert record["site"] == site
        rho = np.array(record["matrix"]["real"]) + 1j * np.array(record["matrix"]["imag"])
        assert np.allclose(rho, expected_rho, atol=2e-3)


def test_full_sum_enumeration_limit_is_explicit():
    from quantum.vmc_driver import compile_retained_vmc
    model = canonical(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    with pytest.raises(ValueError, match="enumeration workspace"):
        compile_retained_vmc(model, {"supercell_shape": [12, 1, 1], "vmc_sampler": "full_sum"})


def test_exact_sampler_accounts_for_unbatched_probability_enumeration():
    from quantum.vmc_driver import compile_retained_vmc
    model = canonical(pair_model(3, [(0, np.zeros((3, 3)))], []))
    with pytest.raises(ValueError, match="workspace"):
        compile_retained_vmc(model, {"supercell_shape": [9, 1, 1], "vmc_sampler": "exact",
            "rbm_alpha": 100, "vmc_n_samples": 1, "vmc_final_samples": 1,
            "vmc_n_chains": 1, "max_memory_mb": 128})


def test_frozen_low_variance_chains_are_not_sampling_convergence():
    from quantum.run_vmc_netket import sampling_diagnostics
    diag = sampling_diagnostics("metropolis", 8192, 32, r_hat=1.413, tau_corr=127.5)
    assert diag["verified"] is False
    assert diag["effective_samples"] == pytest.approx(32.)
    assert diag["criteria"]["chain_agreement"] is False
    assert diag["criteria"]["effective_samples"] is False


def test_retained_vmc_runs_actual_metropolis_sampling(tmp_path):
    matrix = -np.ones((3, 3)) / 3
    raw = pair_model(3, [(0, matrix)], [])
    result = run_vmc(tmp_path, raw, {"supercell_shape": [4, 1, 1], "vmc_sampler": "metropolis",
        "vmc_n_iter": 80, "vmc_n_samples": 512, "vmc_final_samples": 2048,
        "vmc_n_chains": 8, "rbm_alpha": 1, "seed": 21,
        "vmc_variance_tol": 1e-3, "observables": False})
    assert result["scientific_status"] == "usable_within_scope", result
    calc = result["calculation"]
    assert calc["sampling"]["method"] == "metropolis"
    assert calc["claim_level"] == "variational_energy_estimate"
    assert calc["sampling"]["convergence"]["verified"] is True
    assert calc["energy_per_site"] == pytest.approx(-1., abs=1e-3)
    assert calc["energy_stderr"] >= 0


def test_retained_vmc_underoptimization_stays_inconclusive(tmp_path):
    raw, _, _, shape = complex_model(multisite=True)
    result = run_vmc(tmp_path, raw, {"supercell_shape": shape, "vmc_sampler": "full_sum",
        "vmc_n_iter": 1, "vmc_variance_tol": 1e-12, "observables": False, "seed": 1})
    assert result["scientific_status"] == "inconclusive", result
    assert result["calculation"]["converged"] is False


@pytest.mark.parametrize("settings,reason", [
    ({"spin": 1}, "representation"),
    ({"sz_total": 0}, "representation"),
    ({"boundary": "open"}, "boundary"),
    ({"vmc_n_iter": 0}, "vmc_n_iter"),
    ({"observables": ["correlations"]}, "operator"),
    ({"ansatz": "jastrow"}, "ansatz"),
    ({"max_memory_mb": 1e-6}, "workspace"),
])
def test_unsupported_vmc_requests_stop_before_worker(tmp_path, settings, reason):
    raw = pair_model(3, [(0, np.diag([0., 1., 2.]))], [])
    result = run_vmc(tmp_path, raw, {"supercell_shape": [2, 1, 1], **settings})
    assert result["scientific_status"] == "unsupported", result
    assert reason in result["blocker"]
    assert not (tmp_path / "vmc/steps/vmc/input.json").exists()
