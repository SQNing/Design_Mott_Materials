"""Complete retained-local operators reach the actual ITensor backend."""
import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_retained_ed import canonical, pair_model, dense_reference
from research.examples import request_for
from research.workflow import prepare_research_task, execute_research_action


def complex_model(d=3, multisite=False):
    rng = np.random.default_rng(41)
    a = rng.normal(size=(d, d)) + 1j * rng.normal(size=(d, d))
    b = rng.normal(size=(d * d, d * d)) + 1j * rng.normal(size=(d * d, d * d))
    a, b = .13 * (a + a.conj().T), .09 * (b + b.conj().T)
    if multisite:
        onsites = [(0, a), (1, -.7 * a + .11 * np.eye(d))]
        bonds = [(1, 0, [0, 0, 0], b)]
        positions = [[0, 0, 0], [.17, .23, .31]]
        shape = [1, 1, 1]
    else:
        onsites = [(0, a)]
        bonds = [(0, 0, [1, 0, 0], b), (0, 0, [0, 1, 0], .3 * b)]
        positions, shape = [[0, 0, 0]], [2, 2, 1]
    return pair_model(d, onsites, bonds, positions), onsites, bonds, shape


def dense_from_spec(spec):
    """Independent basis-loop embedding of serialized, MPS-ordered operators."""
    d, n = spec["local_dim"], spec["site_count"]
    states = list(__import__("itertools").product(range(d), repeat=n))
    index = {state: i for i, state in enumerate(states)}
    h = np.zeros((d ** n, d ** n), complex)
    for term in spec["terms"]:
        record = spec["operator_matrices"][term["operator_ref"]]
        matrix = np.asarray(record["real"]) + 1j * np.asarray(record["imag"])
        sites = term["sites"]
        for col, state in enumerate(states):
            local_col = sum(state[site] * d ** (len(sites) - k - 1) for k, site in enumerate(sites))
            for digits in __import__("itertools").product(range(d), repeat=len(sites)):
                target = list(state)
                for site, value in zip(sites, digits):
                    target[site] = value
                local_row = sum(value * d ** (len(sites) - k - 1) for k, value in enumerate(digits))
                h[index[tuple(target)], col] += matrix[local_row, local_col]
    return h, states


def test_generic_mpo_input_matches_oriented_complex_hamiltonian_in_snake_order():
    from quantum.mpo_compiler import compile_retained_opsum
    raw, onsite, bonds, shape = complex_model()
    original = copy.deepcopy(raw)
    spec = compile_retained_opsum(canonical(raw), {"supercell_shape": shape})
    assert spec["format"] == "spinforge-local-operators/v1"
    assert "spin" not in spec and spec["conserve_sz"] is False
    assert spec["mps_order"] == [0, 1, 3, 2]
    h, states = dense_from_spec(spec)
    lookup = {state: i for i, state in enumerate(states)}
    source_indices = []
    for state in states:
        source = [0] * spec["site_count"]
        for mps_index, original_site in enumerate(spec["mps_order"]):
            source[original_site] = state[mps_index]
        source_indices.append(lookup[tuple(source)])
    expected = dense_reference(3, shape, 1, onsite, bonds)
    assert np.allclose(h, expected[np.ix_(source_indices, source_indices)], atol=1e-13)
    assert raw == original
    assert sum(term["instances"] for term in spec["term_mapping"]) == 12


def test_mpo_keeps_weak_onsite_terms_and_has_no_exponential_ed_size_gate():
    from quantum.mpo_compiler import compile_retained_opsum
    tiny = np.diag([0., 1e-18, 2e-18])
    model = canonical(pair_model(3, [(0, tiny)], []))
    spec = compile_retained_opsum(model, {"supercell_shape": [100, 1, 1], "dmrg_maxdim": 16})
    assert spec["site_count"] == 100
    matrix = spec["operator_matrices"][spec["terms"][0]["operator_ref"]]
    assert matrix["real"][1][1] == 1e-18
    assert len(spec["terms"]) == 100


@pytest.mark.parametrize("task,backend", [
    ("quantum_low_energy", "dmrg"),
    ("quantum_ground_state_dmrg", "vmc"),
    ("classical_ground_state", "itensor"),
])
def test_backend_and_task_must_describe_the_same_calculation(task, backend):
    from research.adapters import capability_for
    model = canonical(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    result = capability_for(model, task, {"backend": backend, "supercell_shape": [2, 1, 1]})
    assert result["status"] == "unsupported", result
    assert "task/backend mismatch" in result["blocker"]


@pytest.mark.parametrize("settings,reason", [
    ({"boundary": "open"}, "boundary"),
    ({"spin": 1}, "representation"),
    ({"sz_total": 0}, "representation"),
    ({"dmrg_maxdim": 0}, "dmrg_maxdim"),
    ({"supercell_shape": [2, 2, 2]}, "strips"),
    ({"observables": ["correlations"]}, "operator"),
    ({"max_memory_mb": 1e-6}, "workspace"),
])
def test_invalid_general_dmrg_requests_are_blocked_before_a_worker(tmp_path, settings, reason):
    model = pair_model(3, [(0, np.diag([0., 1., 2.]))], [])
    run = tmp_path / "unsupported"
    prepare_research_task(request_for(model, "Validate complete-model DMRG.",
                                      ["quantum_ground_state_dmrg"]), run)
    result = execute_research_action(run, {
        "action_id": "dmrg", "type": "calculate", "task": "quantum_ground_state_dmrg",
        "reason": "Reject unsupported physics before execution.",
        "settings": {"supercell_shape": [2, 1, 1], **settings}}, wait=True)
    assert result["scientific_status"] == "unsupported", result
    assert reason in str(result.get("blocker")), result
    assert not (run / "steps/dmrg/input.json").exists()


@pytest.mark.parametrize("multisite", [True, False])
def test_real_retained_dmrg_matches_ed_through_public_workflow(tmp_path, multisite):
    from research.adapters import _dmrg_capability
    if _dmrg_capability()["status"] != "supported":
        pytest.skip("ITensor environment not available")
    raw, onsite, bonds, shape = complex_model(multisite=multisite)
    basis_count = 2 if multisite else 1
    expected = np.linalg.eigvalsh(dense_reference(3, shape, basis_count, onsite, bonds))[0]
    run = tmp_path / "real-dmrg"
    request = request_for(raw, "Solve full complex retained operators.", ["quantum_ground_state_dmrg"])
    request["budget"]["max_wall_time_seconds"] = 1200
    assert prepare_research_task(request, run)["status"] == "ready"
    result = execute_research_action(run, {
        "action_id": "dmrg", "type": "calculate", "task": "quantum_ground_state_dmrg",
        "reason": "Validate the general model against an independent finite-cluster reference.",
        "settings": {"supercell_shape": shape, "dmrg_sweeps": 8, "dmrg_maxdim": 32,
                     "seed": 9, "observables": ["entanglement", "local_density_matrices"]}}, wait=True)
    assert result["scientific_status"] == "usable_within_scope", result
    calc = result["calculation"]
    assert calc["energy"] == pytest.approx(expected, abs=2e-9)
    assert "spin" not in calc and calc["local_dimension"] == 3
    assert abs(calc["convergence"]["variance_per_site"]) < 1e-8
    assert calc["claim_level"] == "variational_upper_bound"
    rho = calc["observables"]["local_density_matrices"]
    for record in rho:
        matrix = np.asarray(record["matrix"]["real"]) + 1j * np.asarray(record["matrix"]["imag"])
        assert np.trace(matrix) == pytest.approx(1.)
        assert np.linalg.eigvalsh(matrix).min() >= -1e-10


def test_starved_dmrg_reports_the_returned_mps_energy_and_variance(tmp_path):
    from research.adapters import _dmrg_capability
    if _dmrg_capability()["status"] != "supported":
        pytest.skip("ITensor environment not available")
    bell = np.array([1., 0., 0., 1.]) / np.sqrt(2)
    matrix = .5 * np.eye(4) - np.outer(bell, bell)
    raw = pair_model(2, [], [(0, 1, [0, 0, 0], matrix)],
                     positions=[[0, 0, 0], [.17, .23, .31]])
    request = request_for(raw, "Test a severely truncated MPS.", ["quantum_ground_state_dmrg"])
    request["budget"]["max_wall_time_seconds"] = 1200
    run = tmp_path / "starved"
    assert prepare_research_task(request, run)["status"] == "ready"
    result = execute_research_action(run, {
        "action_id": "dmrg", "type": "calculate", "task": "quantum_ground_state_dmrg",
        "reason": "A product state cannot be the entangled ground state.",
        "settings": {"supercell_shape": [1, 1, 1], "dmrg_sweeps": 3,
                     "dmrg_maxdim": 1, "observables": False, "seed": 3}}, wait=True)
    calc = result["calculation"]
    # <H> = 0 and Var(H) = 1/4 for the best product state, whereas the
    # untruncated local two-site eigensolver has E=-1/2 and Var(H)=0.
    assert result["scientific_status"] == "inconclusive", result
    assert calc["energy"] == pytest.approx(0., abs=1e-9)
    assert calc["convergence"]["variance"] == pytest.approx(.25, abs=1e-9)
    assert calc["convergence"]["truncation_discard"] == pytest.approx(.5, abs=1e-9)
