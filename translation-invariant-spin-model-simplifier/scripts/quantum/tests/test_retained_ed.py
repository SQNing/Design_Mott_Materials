"""Quantum solving of the complete local matrices supplied by an upstream model.

References embed the original matrices by explicit occupation-basis loops,
independently of the production tensor contractions and canonical compiler.
"""
import copy
import itertools
import importlib.util
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from research.contracts import restore_complex, validate_observables_block
from research.examples import request_for
from research.report import render_research_report
from research.workflow import execute_research_action, prepare_research_task


def encoded(matrix):
    return [[{"kind": "complex", "re": float(z.real), "im": float(z.imag)}
             for z in row] for row in np.asarray(matrix, dtype=complex)]


def pair_model(d, onsites, bonds, positions=None):
    """The same machine contract as dft2model's effective_model.json."""
    return {
        "schema_version": 1,
        "model_bond_label": "cpn_pair_model",
        "classical_bond_label": "cpn",
        "local_dimension": d,
        "energy_unit": "meV",
        "structure": {
            "lattice_vectors": [[1.1, 0, 0], [.17, 1.23, 0], [.09, .21, 1.37]],
            "positions": positions or [[0., 0., 0.]],
        },
        "pair_operator_convention": {
            "representation": "pair_matrix", "pair_basis_order": "site_i_major_site_j_minor",
            "tensor_view": {"kind": "K_ab_cd",
                            "index_order": ["left_bra", "right_bra", "left_ket", "right_ket"]}},
        "onsite_terms": [{"kind": "local_operator_matrix", "site": site,
                          "payload": {"matrix": encoded(matrix)}} for site, matrix in onsites],
        "bond_terms": [{"source": i, "target": j, "translation": list(shift),
                        "matrix_shape": [d * d, d * d], "pair_matrix": encoded(matrix)}
                       for i, j, shift, matrix in bonds],
        "pair_identity_provider": "explicit-test-model",
        "provenance": {"source": "unnamed retained local model"},
    }


def dense_reference(d, shape, basis_count, onsites, bonds):
    cells = list(itertools.product(*(range(n) for n in shape)))
    site_count = len(cells) * basis_count
    states = list(itertools.product(range(d), repeat=site_count))
    index = {state: i for i, state in enumerate(states)}
    result = np.zeros((len(states), len(states)), complex)
    for cell_index, cell in enumerate(cells):
        terms = [([cell_index * basis_count + site], matrix) for site, matrix in onsites]
        for i, j, shift, matrix in bonds:
            target_cell = tuple((c + t) % length for c, t, length in zip(cell, shift, shape))
            sites = [cell_index * basis_count + i, cells.index(target_cell) * basis_count + j]
            assert sites[0] != sites[1]
            terms.append((sites, matrix))
        for sites, matrix in terms:
            for col, state in enumerate(states):
                local_col = sum(state[site] * d ** (len(sites) - 1 - n)
                                for n, site in enumerate(sites))
                for digits in itertools.product(range(d), repeat=len(sites)):
                    output = list(state)
                    for site, digit in zip(sites, digits):
                        output[site] = digit
                    local_row = sum(digit * d ** (len(sites) - 1 - n)
                                    for n, digit in enumerate(digits))
                    result[index[tuple(output)], col] += matrix[local_row, local_col]
    return result


def run_ed(tmp_path, model, **settings):
    run = tmp_path / "run"
    view = prepare_research_task(request_for(model, "Solve the full retained model.",
                                             ["quantum_low_energy"]), run)
    assert view["status"] == "ready", view
    result = execute_research_action(run, {
        "action_id": "ed", "type": "calculate", "task": "quantum_low_energy",
        "reason": "Finite-cluster spectrum without a spin representation assumption.",
        "settings": settings}, wait=True)
    return result, run


def test_complex_three_level_export_runs_through_public_workflow(tmp_path):
    rng = np.random.default_rng(79)
    a = rng.normal(size=(3, 3)) + 1j * rng.normal(size=(3, 3))
    b = rng.normal(size=(9, 9)) + 1j * rng.normal(size=(9, 9))
    onsite, pair = .2 * (a + a.conj().T), .1 * (b + b.conj().T)
    onsites, bonds = [(0, onsite)], [(0, 0, [1, 0, 0], pair)]
    payload = pair_model(3, onsites, bonds)
    original = copy.deepcopy(payload)
    reference = np.linalg.eigvalsh(dense_reference(3, [3, 1, 1], 1, onsites, bonds))

    result, run = run_ed(tmp_path, payload, supercell_shape=[3, 1, 1], eigenvalues=6,
                         observables=["gaps", "local_density_matrices"])

    assert result["scientific_status"] == "usable_within_scope", result
    calc = result["calculation"]
    assert np.allclose(calc["eigenvalues"], reference[:6], atol=1e-10)
    assert calc["energy_per_site"] == pytest.approx(reference[0] / 3)
    assert calc["local_dimension"] == 3 and calc["hilbert_dimension"] == 27
    assert calc["onsite_term_count"] == calc["pair_term_count"] == 1
    assert max(calc["residual_norms"]) < 1e-9
    assert "spin" not in calc
    assert payload == original
    view = json.loads((run / "models/model-0001/interpretation.json").read_text())
    assert view["source_term_count"] == view["term_count"] == 2
    assert view["units"]["energy"] == "meV"
    block = validate_observables_block(calc["observables"], backend="ed-retained-local")
    assert block["static"]["gaps"]["excitation_gaps"] == pytest.approx(reference[1:6] - reference[0])
    report = render_research_report(run, tmp_path / "report")
    assert report["calculations_started"] == 0


def test_qutrit_entanglement_and_inequivalent_site_onsites(tmp_path):
    phi = np.eye(3).ravel() / np.sqrt(3)
    pair = -np.outer(phi, phi)
    # Distinct scalar onsite shifts must each be counted once.
    onsites = [(0, .2 * np.eye(3)), (1, -.3 * np.eye(3))]
    payload = pair_model(3, onsites, [(0, 1, [0, 0, 0], pair)],
                         positions=[[0, 0, 0], [.17, .23, .31]])
    result, _ = run_ed(tmp_path, payload, supercell_shape=[1, 1, 1], eigenvalues=3,
                       observables=["gaps", "entanglement", "local_density_matrices"])
    assert result["scientific_status"] == "usable_within_scope", result
    calc = result["calculation"]
    assert calc["eigenvalues"] == pytest.approx([-1.1, -.1, -.1])
    static = calc["observables"]["static"]
    assert static["entanglement"]["von_neumann_entropy"] == pytest.approx(np.log2(3))
    for entry in static["local_density_matrices"]["sites"]:
        assert np.allclose(restore_complex(entry["matrix"]), np.eye(3) / 3, atol=1e-10)


@pytest.mark.parametrize("settings,reason", [
    ({"supercell_shape": [20, 1, 1]}, "dimension-exceeded"),
    ({"supercell_shape": [1, 1, 1]}, "collapse"),
    ({"supercell_shape": [2, 1, 1], "sz_total": 0}, "sector"),
    ({"supercell_shape": [2, 1, 1], "observables": ["correlations"]}, "operator"),
])
def test_unsupported_retained_requests_stop_before_worker(tmp_path, settings, reason):
    payload = pair_model(3, [(0, np.diag([0., 1., 2.]))],
                         [(0, 0, [1, 0, 0], np.eye(9))])
    result, run = run_ed(tmp_path, payload, **settings)
    assert result["scientific_status"] == "unsupported", result
    assert reason in str(result.get("blocker")), result
    assert not (run / "steps" / "ed" / "computation.json").exists()


def canonical(payload):
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from common.cpn_pair_model import normalize_cpn_pair_model
    return compile_canonical_hamiltonian(normalize_cpn_pair_model(payload))


def test_matrix_free_action_preserves_oriented_multisublattice_bonds():
    from quantum.retained_ed import LocalHamiltonian, prepare_retained_ed
    rng = np.random.default_rng(63)
    matrices = [rng.normal(size=(n, n)) + 1j * rng.normal(size=(n, n)) for n in (2, 2, 4, 4)]
    a, b, p, q = [(m + m.conj().T) / 2 for m in matrices]
    onsites = [(0, a), (1, b)]
    bonds = [(1, 0, [-1, 1, 0], p), (0, 1, [0, 0, 0], q)]
    payload = pair_model(2, onsites, bonds, positions=[[0, 0, 0], [.17, .23, .31]])
    shape = [2, 2, 1]
    ref = dense_reference(2, shape, 2, onsites, bonds)
    h = LocalHamiltonian(prepare_retained_ed(canonical(payload), {"supercell_shape": shape}))
    vector = rng.normal(size=256) + 1j * rng.normal(size=256)
    assert np.allclose(h @ vector, ref @ vector, atol=1e-11)
    assert np.allclose(h.toarray(), ref, atol=1e-12)


def test_retained_spectrum_is_covariant_under_complex_local_basis_change():
    from quantum.retained_ed import solve_retained_low_energy
    rng = np.random.default_rng(8)
    a = rng.normal(size=(3, 3)) + 1j * rng.normal(size=(3, 3))
    p = rng.normal(size=(9, 9)) + 1j * rng.normal(size=(9, 9))
    a, p = a + a.conj().T, p + p.conj().T
    u, _ = np.linalg.qr(rng.normal(size=(3, 3)) + 1j * rng.normal(size=(3, 3)))
    uu = np.kron(u, u)
    request = {"supercell_shape": [3, 1, 1], "eigenvalues": 10}
    raw = pair_model(3, [(0, a)], [(0, 0, [1, 0, 0], p)])
    rotated = pair_model(3, [(0, u @ a @ u.conj().T)],
                         [(0, 0, [1, 0, 0], uu @ p @ uu.conj().T)])
    left = solve_retained_low_energy(canonical(raw), request)
    right = solve_retained_low_energy(canonical(rotated), request)
    assert left["status"] == right["status"] == "ok"
    assert left["eigenvalues"] == pytest.approx(right["eigenvalues"], abs=1e-10)


def test_iterative_retained_ed_keeps_the_full_basis_matrix_free():
    from quantum.retained_ed import solve_retained_low_energy
    payload = pair_model(3, [(0, np.diag([1., 2.3, 4.2]))], [])
    result = solve_retained_low_energy(canonical(payload), {
        "supercell_shape": [7, 1, 1], "eigenvalues": 3, "seed": 19, "observables": ["gaps"]})
    assert result["status"] == "ok", result
    assert result["hilbert_dimension"] == 2187
    assert result["dense_hamiltonian_allocated"] is False
    assert result["matrix_vector_products"] > 0
    assert result["eigenvalues"] == pytest.approx([7., 8.3, 8.3], abs=1e-8)
    assert max(result["residual_norms"]) < 1e-8
    assert result["eigenvector_orthogonality_error"] < 1e-10


@pytest.mark.parametrize("offset", [0.0, 1.25])
def test_scalar_hamiltonians_have_orthonormal_states_without_an_arpack_breakdown(offset):
    from quantum.retained_ed import solve_retained_low_energy
    payload = pair_model(2, [(0, offset * np.eye(2))], [])
    result = solve_retained_low_energy(canonical(payload), {
        "supercell_shape": [11, 1, 1], "eigenvalues": 3})
    assert result["status"] == "ok", result
    assert result["eigenvalues"] == pytest.approx([11 * offset] * 3, abs=1e-10)
    assert result["eigenvector_orthogonality_error"] < 1e-10
    assert result["dense_hamiltonian_allocated"] is False


def test_cancelling_onsite_terms_are_solved_as_the_complete_zero_operator():
    from quantum.retained_ed import solve_retained_low_energy
    z = np.diag([1., -1.])
    payload = pair_model(2, [(0, z), (0, -z)], [])
    result = solve_retained_low_energy(canonical(payload), {
        "supercell_shape": [11, 1, 1], "eigenvalues": 3})
    assert result["status"] == "ok", result
    assert result["eigenvalues"] == pytest.approx([0., 0., 0.])
    assert result["onsite_term_count"] == 2
    assert sum(t["instances"] for t in result["term_mapping"]) == 22


def test_iterative_breakdown_is_an_explicit_inconclusive_result(monkeypatch):
    from scipy.sparse.linalg import ArpackError
    from quantum import retained_ed

    def breakdown(*args, **kwargs):
        raise ArpackError(-9)

    monkeypatch.setattr(retained_ed, "_lowest_eigenpairs", breakdown)
    payload = pair_model(2, [(0, np.diag([1., -1.]))], [])
    result = retained_ed.solve_retained_low_energy(canonical(payload), {
        "supercell_shape": [11, 1, 1], "eigenvalues": 3})
    assert result["status"] == "inconclusive"
    assert result["eigenvalues"] == []
    assert "ARPACK" in result["numerical_issue"]


def test_invalid_onsite_site_is_rejected_before_symmetry_derivation(tmp_path):
    payload = pair_model(2, [(1, np.diag([1., -1.]))], [])
    payload["structure"]["lattice_vectors"] = np.eye(3).tolist()
    payload["retained_local_space"] = {"dimension": 2, "factorization": {"kind": "generic_multiplet"}}
    result = prepare_research_task(request_for(payload, "Validate onsite support.",
                                               ["quantum_low_energy"]), tmp_path / "invalid-site")
    assert result["status"] == "unsupported"
    assert "onsite-term-site-outside" in result["model"]["blocker"]


@pytest.mark.parametrize("settings,reason", [
    ({"supercell_shape": [2.5, 1, 1]}, "integer"),
    ({"supercell_shape": [0, 1, 1]}, "integer"),
    ({"supercell_shape": [2, 1, 1], "max_memory_mb": .0001}, "workspace"),
    ({"supercell_shape": [2, 1, 1], "eigenvalues": 0}, "eigenvalues"),
    ({"supercell_shape": [2, 1, 1], "tolerance": float("nan")}, "finite"),
    ({"supercell_shape": [2, 1, 1], "momentum": [0, 0, 0]}, "sector"),
    ({"supercell_shape": [2, 1, 1], "boundary": "open"}, "boundary"),
    ({"supercell_shape": [2, 1, 1], "q_points": [[0, 0, 0]]}, "unsupported.*settings"),
    ({"supercell_shape": [2, 1, 1], "observables": ["entanglement"], "entanglement_cut": [0, 0]}, "subset"),
])
def test_invalid_retained_requests_are_rejected(settings, reason):
    from quantum.retained_ed import solve_retained_low_energy
    payload = pair_model(3, [(0, np.diag([0., 1., 2.]))], [])
    with pytest.raises(ValueError, match=reason):
        solve_retained_low_energy(canonical(payload), settings)


def test_unknown_onsite_terms_cannot_disappear_in_normalization():
    payload = pair_model(3, [(0, np.eye(3))], [])
    payload["onsite_terms"][0]["kind"] = "unknown-operator"
    with pytest.raises(ValueError, match="unsupported-onsite"):
        canonical(payload)


def test_operator_coefficient_tensor_is_not_treated_as_a_pair_operator():
    from quantum.retained_ed import prepare_retained_ed
    model = canonical(pair_model(3, [], [(0, 0, [1, 0, 0], np.eye(9))]))
    model["terms"][0]["coefficient_representation"] = "operator_coefficient_tensor"
    with pytest.raises(ValueError, match="full pair operators"):
        prepare_retained_ed(model, {"supercell_shape": [2, 1, 1]})


@pytest.mark.parametrize("settings", [
    {"supercell_shape": [18, 1, 1], "eigenvalues": 20},
    {"supercell_shape": [2, 1, 1], "wall_time_seconds": 10},
])
def test_preflight_uses_the_same_resource_controls_as_the_worker(tmp_path, monkeypatch, settings):
    payload = pair_model(2, [(0, np.diag([-1., 1.]))], [])
    run = tmp_path / "resource-controls"
    request = request_for(payload, "Validate the requested resource budget.", ["quantum_low_energy"])
    request["budget"]["max_memory_mb"] = 2048
    assert prepare_research_task(request, run)["status"] == "ready"
    launches = []

    def intercept_worker(*args, **kwargs):
        launches.append(args)
        raise OSError("Test stops before allocating Hilbert vectors")

    monkeypatch.setattr("research.workflow.subprocess.Popen", intercept_worker)
    execute_research_action(run, {
        "action_id": "ed", "type": "calculate", "task": "quantum_low_energy",
        "reason": "Check that validation receives the configured budget.", "settings": settings})
    assert launches, "valid settings were incorrectly blocked before worker launch"
    saved = json.loads((run / "steps/ed/input.json").read_text())
    assert saved["settings"]["max_memory_mb"] == 2048
    assert "wall_time_seconds" not in saved["settings"]
    if "wall_time_seconds" in settings:
        assert saved["timeout"] == settings["wall_time_seconds"]


def test_comparison_preflight_uses_its_effective_memory_budget(tmp_path):
    from research.experiments import make_job
    model = {"model_id": "test-retained", "model": canonical(
        pair_model(2, [(0, np.diag([-1., 1.]))], []))}
    settings = {"supercell_shape": [18, 1, 1], "eigenvalues": 20}
    job, missing = make_job(tmp_path, "levels", "full", model, "quantum_low_energy",
                            settings, {}, 2048)
    assert missing and job["inputs"]["settings"]["max_memory_mb"] == 2048
    with pytest.raises(ValueError, match="workspace"):
        make_job(tmp_path, "levels", "full", model, "quantum_low_energy",
                 {**settings, "max_memory_mb": 2048}, {}, 64)


def test_real_dft2model_export_file_reaches_quantum_ed(tmp_path, monkeypatch):
    """Optional adjacent-project integration; no upstream output is overwritten."""
    repo = Path(__file__).resolve().parents[4]
    upstream = Path(os.environ.get("DFT2MODEL_ROOT", repo.parent / "dft2model"))
    example_path = upstream / "examples/square_hubbard/run.py"
    if not example_path.is_file():
        pytest.skip("Set DFT2MODEL_ROOT for the live dft2model exporter integration")
    monkeypatch.syspath_prepend(str(upstream / "src"))
    monkeypatch.setenv("DESIGN_MOTT_MATERIALS_ROOT", str(repo))
    from dft2mott_model import pipeline
    from dft2mott_model.wannier import build_problem_from_wannier
    spec = importlib.util.spec_from_file_location("upstream_square_example", example_path)
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)
    config = json.loads((example_path.parent / "config.json").read_text())
    problem, bonds = build_problem_from_wannier(example_path.parent / "inputs/wannier90_hr.dat", config)
    computed = pipeline.run(problem, bonds)
    path, _ = example.export_effective_model(computed, bonds, config, tmp_path / "export")
    run = tmp_path / "handoff"
    request = request_for({}, "Quantum ground state of the actual upstream export.", ["quantum_low_energy"])
    request.pop("model")
    request["source"] = {"kind": "model_file", "path": str(path)}
    assert prepare_research_task(request, run)["status"] == "ready"
    result = execute_research_action(run, {
        "action_id": "ed", "type": "calculate", "task": "quantum_low_energy",
        "reason": "Consume the exported matrices without a manual spin-model rewrite.",
        "settings": {"supercell_shape": [2, 2, 1], "eigenvalues": 4, "observables": ["gaps"]}}, wait=True)
    assert result["scientific_status"] == "usable_within_scope", result
    # Four periodic sites: eight J=250 bonds, each with constant -J/4.
    assert result["calculation"]["energy_per_site"] == pytest.approx(-375., abs=1e-8)
    assert result["calculation"]["onsite_term_count"] == 1
    assert result["calculation"]["pair_term_count"] == 2
