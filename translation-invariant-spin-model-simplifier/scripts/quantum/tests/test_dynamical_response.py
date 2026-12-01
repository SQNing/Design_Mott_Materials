"""Finite-cluster dynamics compared with independent dense Lehmann oracles."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def test_complex_lanczos_response_matches_full_lehmann_spectrum():
    from quantum.dynamical_response import lanczos_response
    rng = np.random.default_rng(19)
    h = rng.normal(size=(17, 17)) + 1j*rng.normal(size=(17, 17))
    h = (h + h.conj().T) / 2
    energies, states = np.linalg.eigh(h)
    operator = rng.normal(size=(17, 17)) + 1j*rng.normal(size=(17, 17))
    applied = operator @ states[:, 0]
    mean = np.vdot(states[:, 0], applied)
    seed = applied - mean * states[:, 0]
    grid, gamma = np.linspace(-1, 20, 601), .13
    result = lanczos_response(lambda v: h @ v - energies[0]*v, seed, grid, gamma,
                              max_steps=17, tolerance=1e-11, convergence_tolerance=1e-8)
    weights = abs(states.conj().T @ seed)**2
    expected = np.sum(weights[:, None] * gamma / np.pi /
                      ((grid[None, :] - (energies-energies[0])[:, None])**2 + gamma**2), axis=0)
    assert result["converged"]
    assert np.allclose(result["spectral_density"], expected, atol=1e-10)
    assert result["pole_weight_sum"] == pytest.approx(np.vdot(seed, seed).real, abs=1e-10)
    assert result["diagnostics"]["krylov_orthogonality_error"] < 1e-10


def test_lanczos_undersampling_does_not_claim_converged_from_sum_rule_alone():
    from quantum.dynamical_response import lanczos_response
    h = np.diag(np.arange(20.))
    result = lanczos_response(lambda v: h @ v, np.ones(20)/np.sqrt(20), np.linspace(-1, 21, 301), .05,
                              max_steps=3, tolerance=1e-11, convergence_tolerance=1e-8)
    assert not result["converged"]
    assert result["pole_weight_sum"] == pytest.approx(1.)


def test_zero_connected_operator_has_an_analytic_zero_response():
    from quantum.dynamical_response import lanczos_response
    result = lanczos_response(lambda v: v, np.zeros(4), np.linspace(0, 2, 11), .1,
                              max_steps=4, tolerance=1e-11, convergence_tolerance=1e-8)
    assert result["converged"]
    assert result["pole_weight_sum"] == 0.
    assert np.count_nonzero(result["spectral_density"]) == 0


def response_request(**overrides):
    return {"observable_id": "magnetic_moment", "component": "y", "momenta": [[.27, .16, 0.]],
            "frequency_grid": np.linspace(-2, 12, 301).tolist(),
            "broadening": {"kind": "lorentzian", "gamma": .17}, **overrides}


def dense_oracle(raw, onsite, bonds, shape, matrix, q):
    from test_retained_ed import dense_reference
    h = dense_reference(raw["local_dimension"], shape, len(raw["structure"]["positions"]), onsite, bonds)
    energies, states = np.linalg.eigh(h)
    d, n = raw["local_dimension"], int(round(np.log(len(h))/np.log(raw["local_dimension"])))
    positions = np.array([np.array(cell) + position for cell in np.ndindex(tuple(shape))
                          for position in raw["structure"]["positions"]])
    operator = np.zeros_like(h)
    for i in range(n):
        local = np.array([[1.]])
        for j in range(n):
            local = np.kron(local, matrix if i == j else np.eye(d))
        operator += local*np.exp(-2j*np.pi*np.dot(q, positions[i]))/np.sqrt(n)
    seed = operator @ states[:, 0]
    seed -= np.vdot(states[:, 0], seed)*states[:, 0]
    return energies-energies[0], abs(states.conj().T @ seed)**2, energies[0]


def test_public_complex_qutrit_ed_response_matches_independent_dense_oracle(tmp_path):
    from test_physical_observables import attach
    from test_retained_dmrg import complex_model
    from test_retained_ed import run_ed
    raw, onsite, bonds, shape = complex_model(multisite=True)
    raw, matrices = attach(raw)
    setting = response_request()
    poles, weights, _ = dense_oracle(raw, onsite, bonds, shape, matrices[1], setting["momenta"][0])
    result, _ = run_ed(tmp_path, raw, supercell_shape=shape, eigenvalues=1,
                       observables=False, dynamics=setting)
    assert result["scientific_status"] == "usable_within_scope", result
    response = result["calculation"]["observables"]["dynamic"]["response"]
    point = response["q_points"][0]
    grid, gamma = np.array(setting["frequency_grid"]), setting["broadening"]["gamma"]
    expected = np.sum(weights[:, None]*gamma/np.pi/((grid[None, :]-poles[:, None])**2+gamma**2), axis=0)
    assert np.allclose(point["spectral_density"], expected, atol=1e-9)
    assert point["sum_rule"]["equal_time_connected"] == pytest.approx(weights.sum(), abs=1e-10)
    assert point["sum_rule"]["finite_grid_integral"] < weights.sum()


@pytest.mark.parametrize("change", [{"component": "invalid"}, {"momenta": []},
    {"frequency_grid": [0, 1, 1]}, {"broadening": {"kind": "lorentzian", "gamma": 0}},
    {"time_step": .1}, {"lanczos_steps": True}])
def test_ed_dynamic_request_validation_precedes_allocation(change):
    from test_physical_observables import attach
    from test_retained_ed import pair_model, canonical
    from quantum.retained_ed import prepare_retained_ed
    raw, _ = attach(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    with pytest.raises(ValueError):
        prepare_retained_ed(canonical(raw), {"supercell_shape": [1,1,1], "observables": False,
                                            "dynamics": response_request(**change)})


def test_dynamic_memory_budget_includes_krylov_vectors_and_json_grid():
    from test_physical_observables import attach
    from test_retained_ed import pair_model, canonical
    from quantum.retained_ed import prepare_retained_ed
    raw, _ = attach(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    with pytest.raises(ValueError, match="dynamics workspace"):
        prepare_retained_ed(canonical(raw), {"supercell_shape": [1,1,1], "max_memory_mb": .05,
            "observables": False, "dynamics": response_request(frequency_grid=np.linspace(0, 5, 1000).tolist())})


def test_short_time_window_does_not_claim_a_converged_frequency_spectrum():
    from quantum.dynamical_response import summarize_mps_dynamics, prepare_dynamics
    from test_physical_observables import attach
    from test_retained_ed import pair_model, canonical
    raw, _ = attach(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    setting = response_request(time_step=.1, time_steps=2, convergence_tolerance=1e-4)
    plan = prepare_dynamics(canonical(raw), {"supercell_shape": [2,1,1], "dynamics": setting}, backend="mps")
    encode = lambda z: {"real": float(z.real), "imag": float(z.imag)}
    sample = {"equal_time_connected": 1., "expectation": encode(0j),
              "coarse_correlation": [encode(np.exp(-1j*t)) for t in (0, .1, .2)],
              "fine_correlation": [encode(np.exp(-1j*t)) for t in (0, .05, .1, .15, .2)],
              "diagnostics": {"maximum_norm_drift": 0., "maximum_energy_drift": 0.,
                  "maximum_truncation_error": 0., "krylov_converged": True, "seed_sum_rule_error": 0.}}
    result = summarize_mps_dynamics(plan, [sample], 0., True)
    assert result["status"] == "inconclusive"
    assert result["q_points"][0]["time_evolution_converged"]
    assert result["q_points"][0]["diagnostics"]["omitted_time_tail_bound"] > 1.


@pytest.mark.parametrize("length", [2, 4])
def test_real_complex_qutrit_mps_time_response_matches_ed(tmp_path, length):
    from research.adapters import _dmrg_capability
    from research.examples import request_for
    from research.workflow import prepare_research_task, execute_research_action
    from research.contracts import restore_complex
    from test_physical_observables import attach
    from test_retained_dmrg import complex_model
    if _dmrg_capability()["status"] != "supported":
        pytest.skip("ITensor environment unavailable")
    raw, onsite, bonds, _ = complex_model(multisite=False)
    # This fixture is a chain, retaining the supplied x-direction bond only.
    bonds = bonds[:1]
    raw["bond_terms"] = raw["bond_terms"][:1]
    raw, matrices = attach(raw)
    shape = [length, 1, 1]
    setting = response_request(time_step=.04, time_steps=50, maxdim=32, cutoff=1e-13,
        broadening={"kind": "lorentzian", "gamma": 4.}, convergence_tolerance=.003)
    poles, weights, energy = dense_oracle(raw, onsite, bonds, shape, matrices[1], setting["momenta"][0])
    run = tmp_path / "mps"
    request = request_for(raw, "Compute actual MPS real-time correlations.", ["quantum_ground_state_dmrg"])
    request["budget"]["max_wall_time_seconds"] = 1200
    assert prepare_research_task(request, run)["status"] == "ready"
    result = execute_research_action(run, {"action_id": "dynamics", "type": "calculate",
        "task": "quantum_ground_state_dmrg", "reason": "Validate MPS evolution and response against finite ED.",
        "settings": {"supercell_shape": shape, "dmrg_sweeps": 8, "dmrg_maxdim": 32,
                     "observables": False, "seed": 9, "dynamics": setting}}, wait=True)
    assert result["scientific_status"] == "usable_within_scope", result
    calculation = result["calculation"]
    assert calculation["energy"] == pytest.approx(energy, abs=1e-8)
    response = calculation["observables"]["dynamic"]["response"]
    point = response["q_points"][0]
    assert point["time_evolution_converged"] and point["converged"]
    expected = np.sum(weights[:, None]*np.exp(-1j*poles[:, None]*np.asarray(point["times"])), axis=0)
    assert np.allclose(restore_complex(point["correlation"]), expected, atol=.001*weights.sum())
    assert point["sum_rule"]["equal_time_connected"] == pytest.approx(weights.sum(), abs=1e-8)
    assert response["method"] == "second_order_local_gate_mps"


def test_time_step_must_resolve_full_hamiltonian_bandwidth():
    from quantum.dynamical_response import prepare_dynamics
    from test_physical_observables import attach
    from test_retained_ed import pair_model, canonical
    raw, _ = attach(pair_model(2, [(0, np.diag([0., 4*np.pi/.1]))], []))
    with pytest.raises(ValueError, match="bandwidth"):
        prepare_dynamics(canonical(raw), {"supercell_shape": [2,1,1], "dynamics":
            response_request(time_step=.1, time_steps=200, frequency_grid=[-2, 2])}, backend="mps")


def test_raw_and_summarized_time_records_both_count_against_memory():
    from quantum.mpo_compiler import compile_retained_opsum
    from test_physical_observables import attach
    from test_retained_ed import pair_model, canonical
    raw, _ = attach(pair_model(2, [(0, np.diag([0., 1.]))], []))
    with pytest.raises(ValueError, match="dynamics workspace"):
        compile_retained_opsum(canonical(raw), {"supercell_shape": [2,1,1], "dmrg_maxdim": 1,
            "max_memory_mb": .6, "observables": False, "dynamics": response_request(
                maxdim=1, time_steps=1000, time_step=.01, frequency_grid=[-2, 2])})


@pytest.mark.parametrize("maxdim", [8, 1])
def test_real_nonlocal_product_seed_evolves_or_reports_truncation(tmp_path, maxdim):
    from research.adapters import _dmrg_capability
    from research.examples import request_for
    from research.workflow import prepare_research_task, execute_research_action
    from research.contracts import restore_complex
    from test_retained_ed import pair_model, encoded
    if _dmrg_capability()["status"] != "supported":
        pytest.skip("ITensor environment unavailable")
    hopping = np.zeros((4, 4))
    hopping[1, 2] = hopping[2, 1] = .4
    raw = pair_model(2, [(site, np.diag([0., 1.])) for site in range(4)],
                     [(0, 3, [0,0,0], hopping)], positions=[[x/4,0,0] for x in range(4)])
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [{
        "observable_id": "local_probe", "site": 0, "basis_ref": "basis:retained_local",
        "components": ["x"], "units": "arb", "coordinate_frame": "input_basis",
        "matrices": [encoded([[0,1],[1,0]])]}]}
    dynamics = {"observable_id": "local_probe", "component": "x", "momenta": [[0,0,0]],
        "frequency_grid": np.linspace(-2,5,101).tolist(), "broadening": {"kind": "lorentzian", "gamma": 4.},
        "time_step": .05 if maxdim == 8 else .1, "time_steps": 60 if maxdim == 8 else 30,
        "maxdim": maxdim, "convergence_tolerance": .01}
    run = tmp_path / "nonlocal"
    request = request_for(raw, "Evolve a nonlocal one-particle response.", ["quantum_ground_state_dmrg"])
    request["budget"]["max_wall_time_seconds"] = 1200
    assert prepare_research_task(request, run)["status"] == "ready"
    result = execute_research_action(run, {"action_id": "response", "type": "calculate",
        "task": "quantum_ground_state_dmrg", "reason": "A global hopping term must act on a product seed.",
        "settings": {"supercell_shape": [1,1,1], "dmrg_sweeps": 5, "dmrg_maxdim": 8,
                     "observables": False, "seed": 7, "dynamics": dynamics}}, wait=True)
    point = result["calculation"]["observables"]["dynamic"]["response"]["q_points"][0]
    if maxdim == 1:
        assert result["scientific_status"] == "inconclusive", result
        assert not point["time_evolution_converged"]
        assert point["diagnostics"]["maximum_truncation_error"] > 1e-5
    else:
        assert result["scientific_status"] == "usable_within_scope", result
        t = np.array(point["times"])
        assert np.allclose(restore_complex(point["correlation"]), np.exp(-1j*t)*np.cos(.4*t), atol=1e-9)
        assert point["diagnostics"]["maximum_bond_dimension"] >= 2
