"""Explicit physical operators survive handoff, reduction and solver measurement."""
import copy
import json
import importlib.util
import os
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_retained_ed import pair_model, canonical, run_ed, encoded, dense_reference
from test_retained_dmrg import complex_model
from research.contracts import restore_complex
from research.examples import request_for
from research.workflow import prepare_research_task, execute_research_action


def attach(raw, seed=81):
    rng = np.random.default_rng(seed)
    d = raw["local_dimension"]
    matrices = rng.normal(size=(3, d, d)) + 1j * rng.normal(size=(3, d, d))
    matrices += matrices.conj().transpose(0, 2, 1)
    raw = copy.deepcopy(raw)
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [
        {"observable_id": "magnetic_moment", "site": site, "basis_ref": "basis:retained_local",
         "components": ["x", "y", "z"], "units": "mu_B", "coordinate_frame": "global_cartesian",
         "matrices": [encoded(m) for m in matrices]} for site in range(len(raw["structure"]["positions"]))]}
    return raw, matrices


def test_canonicalization_and_identity_preserve_physical_operators(tmp_path):
    raw, matrices = attach(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    model = canonical(raw)
    assert np.allclose(restore_complex(model["physical_observables"]["operators"][0]["matrices"]), matrices)
    ids = []
    for i, scale in enumerate((1, 2)):
        variant = copy.deepcopy(raw)
        variant["physical_observables"]["operators"][0]["matrices"] = [encoded(scale * m) for m in matrices]
        run = tmp_path / str(i)
        assert prepare_research_task(request_for(variant, "Compute supplied moments.", ["quantum_low_energy"]), run)["status"] == "ready"
        ids.append(json.loads((run / "models/model-0001/interpretation.json").read_text())["model_id"])
    assert ids[0] != ids[1]


def test_reduction_projects_physical_operators_in_the_same_basis():
    from research.reductions import transform_model
    raw, matrices = attach(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    p = np.array([[1., 0.], [0., 1 / np.sqrt(2)], [0., 1j / np.sqrt(2)]])
    reduced, _ = transform_model(canonical(raw), {"kind": "project_local_space", "isometry": p.tolist()})
    got = reduced["physical_observables"]["operators"][0]
    assert np.allclose(got["matrices"], [p.conj().T @ m @ p for m in matrices])
    assert reduced["local_hilbert"]["basis_registry"]["basis:retained_local"]["dimension"] == 2


def test_ed_physical_moments_correlations_and_structure_factor(tmp_path):
    raw, onsite, bonds, shape = complex_model(multisite=True)
    raw, matrices = attach(raw)
    _, states = np.linalg.eigh(dense_reference(3, shape, 2, onsite, bonds))
    psi = states[:, 0]
    result, _ = run_ed(tmp_path, raw, supercell_shape=shape, eigenvalues=1,
        observables=["physical_observables", "physical_correlations"], observable_momenta=[[.27, .16, 0.]])
    assert result["scientific_status"] == "usable_within_scope", result
    measured = result["calculation"]["physical_observables"]["operators"][0]
    operators = [[np.kron(m, np.eye(3)) for m in matrices], [np.kron(np.eye(3), m) for m in matrices]]
    means = np.array([[np.vdot(psi, op @ psi).real for op in row] for row in operators])
    corr = np.array([[[[np.vdot(psi, operators[i][a] @ operators[j][b] @ psi)
                        for b in range(3)] for j in range(2)] for a in range(3)] for i in range(2)])
    assert np.allclose(measured["expectations"], means, atol=1e-10)
    assert np.allclose(restore_complex(measured["correlations"]["tensor"]), corr, atol=1e-10)
    positions = np.array(raw["structure"]["positions"])
    phase = np.exp(-2j * np.pi * positions @ np.array([.27, .16, 0.]))
    s = np.einsum("i,j,iajb->ab", phase.conj(), phase, corr) / 2
    assert np.allclose(restore_complex(measured["structure_factors"][0]["matrix"]), s, atol=1e-10)
    assert measured["units"] == "mu_B"


def test_unitary_basis_change_preserves_spectrum_and_physical_correlations(tmp_path):
    from research.reductions import transform_model
    raw, _, _, shape = complex_model(multisite=True)
    raw, _ = attach(raw)
    rng = np.random.default_rng(71)
    u, _ = np.linalg.qr(rng.normal(size=(3, 3)) + 1j * rng.normal(size=(3, 3)))
    changed, report = transform_model(canonical(raw), {"kind": "change_local_basis", "unitary": u.tolist()})
    assert report["assessment"] == "exact_basis_change"
    results = []
    for i, model in enumerate((raw, changed)):
        result, _ = run_ed(tmp_path / str(i), model, supercell_shape=shape, eigenvalues=2,
            observables=["physical_observables", "physical_correlations"])
        assert result["scientific_status"] == "usable_within_scope", result
        results.append(result["calculation"])
    assert np.allclose(results[0]["eigenvalues"], results[1]["eigenvalues"], atol=1e-10)
    left, right = [r["physical_observables"]["operators"][0] for r in results]
    assert np.allclose(left["expectations"], right["expectations"], atol=1e-10)
    assert np.allclose(restore_complex(left["correlations"]["tensor"]),
                       restore_complex(right["correlations"]["tensor"]), atol=1e-10)


def test_classical_local_rays_use_the_supplied_physical_operators(tmp_path):
    raw, matrices = attach(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    run = tmp_path / "classical"
    assert prepare_research_task(request_for(raw, "Measure product-state moments.", ["classical_ground_state"]), run)["status"] == "ready"
    result = execute_research_action(run, {"action_id": "classical", "type": "calculate",
        "task": "classical_ground_state", "reason": "Measure the physical input matrices on the saved local rays.",
        "settings": {"max_linear_size": 1, "starts": 2, "max_sweeps": 20,
                     "observables": ["physical_observables", "physical_correlations"]}}, wait=True)
    assert result["scientific_status"] == "usable_within_scope", result
    op = result["calculation"]["physical_observables"]["operators"][0]
    assert np.allclose(op["expectations"][0], matrices[:, 0, 0].real, atol=1e-9)
    corr = np.asarray(restore_complex(op["correlations"]["tensor"]))[0, :, 0, :]
    assert np.allclose(corr, [[(a @ b)[0, 0] for b in matrices] for a in matrices], atol=1e-9)


@pytest.mark.parametrize("observables", [["susceptibility"], ["physical_correlations", "susceptibility"], "physical_correlations"])
def test_classical_rejects_unsupported_observables_before_worker(tmp_path, observables):
    raw, _ = attach(pair_model(3, [(0, np.diag([0., 1., 2.]))], []))
    run = tmp_path / "reject"
    prepare_research_task(request_for(raw, "Validate observables.", ["classical_ground_state"]), run)
    result = execute_research_action(run, {"action_id": "bad", "type": "calculate", "task": "classical_ground_state",
        "reason": "Reject unimplemented measurements.", "settings": {"max_linear_size": 1, "observables": observables}}, wait=True)
    assert result["scientific_status"] == "unsupported", result
    assert not (run / "steps/bad/input.json").exists()


def test_physical_estimators_gate_vmc_sampling_independently_of_energy():
    from quantum.run_vmc_netket import physical_measurements
    from common.physical_observables import prepare_physical_measurement
    from types import SimpleNamespace
    raw, _ = attach(pair_model(2, [(0, np.zeros((2, 2)))], []))
    plan = prepare_physical_measurement(canonical(raw), {"supercell_shape": [2, 1, 1],
        "observables": ["physical_observables"]})
    class State:
        n_samples = 8192
        sampler = SimpleNamespace(n_chains=32)
        def expect(self, operator):
            return SimpleNamespace(mean=1., error_of_mean=0., variance=1e-6, R_hat=1.5, tau_corr=1000.)
    nk = SimpleNamespace(vqs=SimpleNamespace(FullSumState=type("FullSumState", (), {})),
                         operator=SimpleNamespace(LocalOperator=lambda *a, **k: None))
    _, _, checks = physical_measurements(nk, State(), None, plan, "metropolis")
    assert checks
    # Scalar offsets may now be separate exact queries. Every logical random
    # operator must still fail its sampling certificate in this bad-chain case.
    assert all(not all(checks[i]['verified'] for i in indices)
               for indices in plan['linear_combinations'])


def test_vmc_measurement_connectivity_is_included_in_the_resource_budget():
    from quantum.vmc_driver import compile_retained_vmc
    raw = pair_model(32, [(0, np.zeros((32, 32)))], [])
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [
        {"observable_id": "Q", "site": 0, "basis_ref": "basis:retained_local", "components": ["scalar"],
         "units": "input", "coordinate_frame": "scalar", "matrices": [encoded(np.ones((32, 32)))]}]}
    with pytest.raises(ValueError, match="workspace"):
        compile_retained_vmc(canonical(raw), {"supercell_shape": [2, 1, 1], "vmc_sampler": "metropolis",
            "vmc_n_samples": 65536, "vmc_final_samples": 65536, "observables": ["physical_correlations"],
            "max_memory_mb": 1000})


def test_real_metropolis_physical_moment_reports_estimator_uncertainty(tmp_path):
    from test_retained_vmc import run_vmc
    raw = pair_model(3, [(0, -np.ones((3, 3)) / 3)], [])
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [
        {"observable_id": "magnetic_moment", "site": 0, "basis_ref": "basis:retained_local",
         "components": ["z"], "units": "mu_B", "coordinate_frame": "global_cartesian",
         "matrices": [encoded(np.diag([-1., 0., 1.]))]}]}
    result = run_vmc(tmp_path, raw, {"supercell_shape": [4, 1, 1], "vmc_sampler": "metropolis",
        "vmc_n_iter": 80, "vmc_n_samples": 512, "vmc_final_samples": 4096, "vmc_n_chains": 8,
        "rbm_alpha": 1, "seed": 21, "vmc_variance_tol": 1e-3,
        "observables": ["physical_observables", "physical_correlations"]})
    assert result["scientific_status"] == "usable_within_scope", result
    physical = result["calculation"]["physical_observables"]
    assert physical["sampling"]["verified"] is True
    record = physical["operators"][0]
    mean, errors = np.array(record["expectations"]), np.array(record["expectation_standard_errors"])
    assert np.all(np.abs(mean) < 5 * errors) and np.all(errors > 0)


@pytest.mark.parametrize('observable_order', [0, 2])
def test_actual_hr_export_physical_moment_reaches_ed(tmp_path, monkeypatch, observable_order):
    repo = Path(__file__).resolve().parents[4]
    upstream = Path(os.environ.get("DFT2MODEL_ROOT", repo.parent / "dft2model"))
    example_path = upstream / "examples/square_hubbard/run.py"
    if not example_path.is_file():
        pytest.skip("adjacent dft2model is unavailable")
    monkeypatch.syspath_prepend(str(upstream / "src"))
    monkeypatch.setenv("DESIGN_MOTT_MATERIALS_ROOT", str(repo))
    from dft2mott_model import pipeline
    from dft2mott_model.wannier import build_problem_from_wannier
    config = json.loads((example_path.parent / "config.json").read_text())
    matrices = [np.array([[0., -1.], [-1., 0.]]), np.array([[0., 1j], [-1j, 0.]]), np.diag([-1., 1.])]
    config["moment_onebody"] = [{"real": m.real.tolist(), "imag": m.imag.tolist()} for m in matrices]
    config['observable_order'] = observable_order
    problem, bonds = build_problem_from_wannier(example_path.parent / "inputs/wannier90_hr.dat", config)
    computed = pipeline.run(problem, bonds)
    spec = importlib.util.spec_from_file_location("physical_upstream_export", example_path)
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)
    path, _ = example.export_effective_model(computed, bonds, config, tmp_path / "export")
    request = request_for({}, "Physical moments from the actual hr export.", ["quantum_low_energy"])
    request.pop("model")
    request["source"] = {"kind": "model_file", "path": str(path)}
    run = tmp_path / "handoff"
    assert prepare_research_task(request, run)["status"] == "ready"
    result = execute_research_action(run, {"action_id": "physical", "type": "calculate",
        "task": "quantum_low_energy", "reason": "Check magnetic moment normalization from the producer.",
        "settings": {"supercell_shape": [2, 2, 1], "eigenvalues": 1,
                     "observables": ["physical_observables", "physical_correlations"],
                     "observable_momenta": [[0, 0, 0]]}}, wait=True)
    assert result["scientific_status"] == "usable_within_scope", result
    op = result["calculation"]["physical_observables"]["operators"][0]
    assert np.allclose(op["expectations"], 0, atol=1e-9)  # finite AFM singlet
    assert np.allclose(restore_complex(op["structure_factors"][0]["matrix"]), 0, atol=1e-9)
    corr = np.asarray(restore_complex(op["correlations"]["tensor"]))
    local_sum = np.einsum("iaia->i", corr).real
    if observable_order == 0:
        assert np.allclose(local_sum, 3, atol=1e-9)  # mu = -sigma, not S= sigma/2
    else:
        assert np.all(local_sum < 3-1e-5)  # charge fluctuations reduce low-energy local weight
        exported=json.loads(path.read_text())['physical_observables']['operators'][0]
        assert len(exported['bond_corrections']) == 4  # two retained positive bonds, both anchors


@pytest.mark.parametrize("field,value", [("basis_ref", "wrong"), ("units", ""), ("site", 8),
    ("components", ["x"]), ("matrices", [encoded(np.array([[0., 1], [0., 0]]))] * 3)])
def test_invalid_physical_operators_fail_at_model_preparation(tmp_path, field, value):
    raw, _ = attach(pair_model(2, [(0, np.diag([0., 1.]))], []))
    raw["physical_observables"]["operators"][0][field] = value
    view = prepare_research_task(request_for(raw, "Check operators.", ["quantum_low_energy"]), tmp_path / "bad")
    assert view["status"] == "unsupported", view


@pytest.mark.parametrize("backend", ["dmrg", "vmc"])
def test_real_backend_physical_measurements_match_independent_dense_state(tmp_path, backend):
    raw, onsite, bonds, shape = complex_model(multisite=backend == "vmc")
    raw, matrices = attach(raw)
    basis_count = len(raw["structure"]["positions"])
    n = int(np.prod(shape)) * basis_count
    _, states = np.linalg.eigh(dense_reference(3, shape, basis_count, onsite, bonds))
    psi = states[:, 0]
    full_ops = []
    for site in range(n):
        for matrix in matrices:
            op = np.ones((1, 1))
            for i in range(n):
                op = np.kron(op, matrix if i == site else np.eye(3))
            full_ops.append(op)
    expected = np.array([np.vdot(psi, op @ psi).real for op in full_ops]).reshape(n, 3)
    vectors = np.array([op @ psi for op in full_ops]).T
    expected_corr = vectors.conj().T @ vectors
    task = "quantum_ground_state_" + backend
    settings = {"supercell_shape": shape, "seed": 9,
                "observables": ["physical_observables", "physical_correlations"],
                "observable_momenta": [[.27, .16, 0.]]}
    settings.update({"dmrg_sweeps": 8, "dmrg_maxdim": 32} if backend == "dmrg" else
                    {"vmc_sampler": "full_sum", "vmc_n_iter": 400, "vmc_learning_rate": .05, "vmc_variance_tol": 1e-6})
    request = request_for(raw, "Measure supplied physical operators.", [task])
    request["budget"]["max_wall_time_seconds"] = 1200
    run = tmp_path / backend
    assert prepare_research_task(request, run)["status"] == "ready"
    result = execute_research_action(run, {"action_id": "physical", "type": "calculate", "task": task,
        "reason": "Compare backend expectations and input-basis correlations with a dense oracle.",
        "settings": settings}, wait=True)
    assert result["scientific_status"] == "usable_within_scope", result
    measured = result["calculation"]["physical_observables"]["operators"][0]
    tolerance = 1e-7 if backend == "dmrg" else .005
    assert np.allclose(measured["expectations"], expected, atol=tolerance)
    corr = np.asarray(restore_complex(measured["correlations"]["tensor"])).reshape(n * 3, n * 3)
    assert np.allclose(corr, expected_corr, atol=tolerance)
