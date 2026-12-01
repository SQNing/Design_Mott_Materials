"""State labels require operator evidence, not rounded expectation values."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import chain_model, kitaev_chain_model, spin_bond_model
from test_retained_ed import pair_model, canonical, encoded, run_ed
from three_dimensional.workflow import run_three_dimensional_workflow
from quantum.retained_ed import solve_retained_low_energy


def spin_ed(**settings):
    result = run_three_dimensional_workflow(chain_model(.5), {
        "task": "quantum_low_energy", "spin": .5, "supercell_shape": [2, 1, 1],
        "eigenvalues": 4, "eigenstate_analysis": True, **settings})
    assert result["status"] == "ok", result
    return result["calculation"]


def charge_model(h):
    raw = pair_model(2, [(0, h)], [])
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [{
        "observable_id": "spin", "site": 0, "basis_ref": "basis:retained_local",
        "components": ["x", "z"], "units": "hbar", "coordinate_frame": "global_cartesian",
        "matrices": [encoded(np.array([[0, .5], [.5, 0]])), encoded(np.diag([-.5, .5]))]}]}
    return raw


CHARGE = {"name": "Mz", "observable_id": "spin", "component": "z"}


def test_singlet_triplet_labels_and_per_state_entanglement():
    calc = spin_ed(observables=["entanglement", "correlations"])
    analysis = calc["eigenstate_analysis"]
    assert analysis["schema_version"] == "eigenstate-analysis/v1"
    states = analysis["states"]
    assert len(states) == 4
    assert [r["quantum_numbers"]["total_spin_squared"]["spin"] for r in states] == pytest.approx([0, 1, 1, 1])
    assert sorted(r["quantum_numbers"]["total_sz"]["value"] for r in states[1:]) == pytest.approx([-1, 0, 1])
    assert states[0]["properties"]["entanglement"]["von_neumann_entropy"] == pytest.approx(1.)
    assert all(r["quantum_numbers"]["total_spin_squared"]["good_quantum_number"] for r in states)
    assert all(r["energy_residual_norm"] < 1e-9 for r in states)
    assert states[0]["quantum_numbers"]["translation_x"]["momentum_index"] == 1
    assert all(r["quantum_numbers"]["translation_x"]["momentum_index"] == 0 for r in states[1:])


def test_retained_explicit_charge_and_no_inferred_spin():
    calc = solve_retained_low_energy(canonical(charge_model(np.zeros((2, 2)))), {
        "supercell_shape": [1, 1, 1], "eigenvalues": 2,
        "eigenstate_analysis": {"charges": [CHARGE]}})
    records = calc["eigenstate_analysis"]["states"]
    assert sorted(r["quantum_numbers"]["Mz"]["value"] for r in records) == pytest.approx([-.5, .5])
    assert all(r["quantum_numbers"]["Mz"]["good_quantum_number"] for r in records)
    assert all("total_spin_squared" not in r["quantum_numbers"] for r in records)


def test_nonconserved_zero_mean_is_not_quantum_number():
    calc = solve_retained_low_energy(canonical(charge_model(np.array([[0., 1.], [1., 0.]]))), {
        "supercell_shape": [1, 1, 1], "eigenvalues": 2,
        "eigenstate_analysis": {"charges": [CHARGE]}})
    analysis = calc["eigenstate_analysis"]
    assert analysis["operators"]["Mz"]["conservation"]["status"] == "not_conserved"
    for record in analysis["states"]:
        number = record["quantum_numbers"]["Mz"]
        assert number["expectation"] == pytest.approx(0., abs=1e-12)
        assert number["variance"] == pytest.approx(.25)
        assert not number["good_quantum_number"]
        assert number["value"] is None


def test_degenerate_mixed_basis_is_resolved_and_rotation_can_be_disabled():
    from quantum.eigenstate_analysis import StateOperator, analyze_eigenstates, analysis_options, unverified
    h = np.zeros((2, 2))
    z = np.diag([-.5, .5])
    mixed = np.array([[1., 1.], [1., -1.]]) / np.sqrt(2)
    for resolve in (False, True):
        options = analysis_options({"eigenstate_analysis": {"resolve_degeneracies": resolve}}, retained=True)
        operator = StateOperator("Mz", "hermitian", lambda x: z @ x, .5, unverified("test"), {})
        vectors, report = analyze_eigenstates(h, np.zeros(2), mixed, [operator], options,
                                              scope="full_cluster", complete_ordered_spectrum=True)
        assert np.allclose(vectors.conj().T @ vectors, np.eye(2))
        assert all(r["quantum_numbers"]["Mz"]["good_quantum_number"] == resolve for r in report["states"])
        if resolve:
            assert [r["quantum_numbers"]["Mz"]["value"] for r in report["states"]] == pytest.approx([-.5, .5])
        else:
            assert all(r["quantum_numbers"]["Mz"]["variance"] == pytest.approx(.25) for r in report["states"])


def test_incomplete_degenerate_subspace_is_not_completed_by_assumption():
    calc = spin_ed(eigenvalues=3)
    groups = calc["eigenstate_analysis"]["degeneracy_groups"]
    assert groups[0]["complete"]
    assert not groups[-1]["complete"]
    assert groups[-1]["returned_multiplicity"] == 2
    assert groups[-1]["touches_upper_spectrum_boundary"]


def test_subspace_leakage_blocks_false_resolution():
    from quantum.eigenstate_analysis import StateOperator, analyze_eigenstates, analysis_options, unverified
    h = np.zeros((3, 3))
    q = np.array([[0., 0., 1.], [0., 0., 0.], [1., 0., 0.]])
    operator = StateOperator("Q", "hermitian", lambda x: q @ x, 1., unverified("test"), {})
    _, report = analyze_eigenstates(h, np.zeros(2), np.eye(3)[:, :2], [operator],
        analysis_options({"eigenstate_analysis": True}, retained=True), scope="full_cluster")
    assert report["resolution_attempts"][0]["status"] == "unresolved_subspace_not_closed"
    assert not report["states"][0]["quantum_numbers"]["Q"]["good_quantum_number"]
    assert not report["degeneracy_groups"][0]["complete"]


def test_noncommuting_conserved_charges_do_not_get_simultaneous_labels():
    calc = solve_retained_low_energy(canonical(charge_model(np.zeros((2, 2)))), {
        "supercell_shape": [1, 1, 1], "eigenvalues": 2,
        "eigenstate_analysis": {"charges": [CHARGE, {"name": "Mx", "observable_id": "spin", "component": "x"}]}})
    report = calc["eigenstate_analysis"]
    assert all(op["conservation"]["status"] == "conserved" for op in report["operators"].values())
    for state in report["states"]:
        assert state["quantum_numbers"]["Mz"]["good_quantum_number"]
        assert not state["quantum_numbers"]["Mx"]["good_quantum_number"]
        assert state["quantum_numbers"]["Mx"]["variance"] == pytest.approx(.25)


def test_complex_momentum_and_sector_convention_agree():
    full = spin_ed(supercell_shape=[3, 1, 1], eigenvalues=8)
    records = full["eigenstate_analysis"]["states"]
    assert {r["quantum_numbers"]["translation_x"]["momentum_index"] for r in records} == {0, 1, 2}
    for k in range(3):
        reduced = spin_ed(supercell_shape=[3, 1, 1], eigenvalues=2, sz_total=.5, momentum=[k, 0, 0])
        for record in reduced["eigenstate_analysis"]["states"]:
            assert record["quantum_numbers"]["translation_x"]["momentum_index"] == k
            assert record["quantum_numbers"]["total_sz"]["value"] == pytest.approx(.5)
            matches = [r for r in records if r["quantum_numbers"]["translation_x"]["momentum_index"] == k
                       and abs(r["quantum_numbers"]["total_sz"]["value"] - .5) < 1e-9]
            assert any(abs(r["energy"] - record["energy"]) < 1e-9 for r in matches)


def test_large_polarized_sector_does_not_expand_full_hilbert_space():
    calc = spin_ed(supercell_shape=[24, 1, 1], sz_total=12, eigenvalues=1, max_memory_mb=64)
    report = calc["eigenstate_analysis"]
    assert report["scope"] == "selected_invariant_sector"
    assert calc["sector"]["sector_dimension"] == 1
    numbers = report["states"][0]["quantum_numbers"]
    assert numbers["total_spin_squared"]["spin"] == 12
    assert numbers["total_sz"]["value"] == pytest.approx(12)


@pytest.mark.parametrize("scale", [1., 1e-12, 1e-16])
def test_noninvariant_sz_sector_is_rejected_independently_of_energy_units(scale):
    result = run_three_dimensional_workflow(kitaev_chain_model(scale), {
        "task": "quantum_low_energy", "spin": .5, "supercell_shape": [2, 1, 1],
        "sz_total": 1, "eigenvalues": 1, "eigenstate_analysis": True})
    assert result["status"] != "ok"
    assert "does not conserve" in str(result)


def test_small_nonzero_ladder_coefficients_are_retained_for_full_space_analysis():
    result = run_three_dimensional_workflow(kitaev_chain_model(1e-16), {
        "task": "quantum_low_energy", "spin": .5, "supercell_shape": [2, 1, 1],
        "eigenvalues": 4, "eigenstate_analysis": True})
    calc = result["calculation"]
    np.testing.assert_allclose(np.asarray(calc["eigenvalues"]) / 1e-16, [-.5, -.5, .5, .5], atol=1e-12)
    assert calc["eigenstate_analysis"]["operators"]["total_sz"]["conservation"]["status"] == "not_conserved"


def test_compare_sector_states_also_receive_requested_properties():
    calc = spin_ed(sz_total=0, compare_sectors=[{"sz_total": 1}], observables=["correlations", "entanglement"])
    extra = calc["compare_sectors"][0]["eigenstate_analysis"]["states"][0]
    assert extra["properties"]["entanglement"]["von_neumann_entropy"] == pytest.approx(0.)
    np.testing.assert_allclose(extra["properties"]["correlations"]["matrix"], [[.75, .25], [.25, .75]])


def test_qutrit_charge_does_not_infer_spin_even_if_named_like_spin():
    raw = pair_model(3, [(0, np.diag([0., 1., 1.]))], [])
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [{
        "observable_id": "occupation", "site": 0, "basis_ref": "basis:retained_local",
        "components": ["n"], "units": "1", "coordinate_frame": "local",
        "matrices": [encoded(np.diag([0., 1., 2.]))]}]}
    calc = solve_retained_low_energy(canonical(raw), {"supercell_shape": [2, 1, 1], "eigenvalues": 9,
        "observables": ["local_density_matrices", "physical_observables"],
        "eigenstate_analysis": {"charges": [{"name": "total_spin_squared", "observable_id": "occupation", "component": "n"}]}})
    for state in calc["eigenstate_analysis"]["states"]:
        assert "spin" not in state["quantum_numbers"]["total_spin_squared"]
        assert state["quantum_numbers"]["total_spin_squared"]["good_quantum_number"]
        assert len(state["properties"]["local_density_matrices"]["sites"]) == 2
        assert state["physical_observables"]["state"] == "eigenvector at state index " + str(state["index"])


def test_permutation_parity_and_invalid_symmetry_are_distinguished():
    raw = pair_model(2, [(0, np.diag([0., 1.])), (1, np.diag([0., 2.]))], [],
                     positions=[[0., 0., 0.], [.4, 0., 0.]])
    calc = solve_retained_low_energy(canonical(raw), {"supercell_shape": [1, 1, 1], "eigenvalues": 4,
        "eigenstate_analysis": {"permutations": [{"name": "swap", "sites": [1, 0]}]}})
    report = calc["eigenstate_analysis"]
    assert report["operators"]["swap"]["conservation"]["status"] == "not_conserved"
    # |00> is sharp for swap even though swap is not a symmetry of this H.
    assert report["states"][0]["quantum_numbers"]["swap"]["sharp"]
    assert not report["states"][0]["quantum_numbers"]["swap"]["good_quantum_number"]


@pytest.mark.parametrize("second_gap,expected", [(1., "conserved"), (2., "not_conserved")])
def test_permutation_conservation_ignores_distributed_energy_offsets(second_gap, expected):
    raw = pair_model(2, [(0, 1e10 * np.eye(2) + np.diag([0., 1.])),
                         (1, 2e10 * np.eye(2) + np.diag([0., second_gap]))], [],
                     positions=[[0., 0., 0.], [.4, 0., 0.]])
    result = solve_retained_low_energy(canonical(raw), {"supercell_shape": [1, 1, 1], "eigenvalues": 4,
        "eigenstate_analysis": {"permutations": [{"name": "swap", "sites": [1, 0]}]}})
    assert result["eigenstate_analysis"]["operators"]["swap"]["conservation"]["status"] == expected
    assert result["eigenstate_analysis"]["states"][0]["quantum_numbers"]["swap"]["good_quantum_number"] == (expected == "conserved")


def test_redundant_onsite_pair_cancellation_cannot_hide_broken_swap():
    z = np.diag([-1., 1.]); eye = np.eye(2)
    raw = pair_model(2, [(0, 1e10 * z + np.diag([0., 1.])), (1, 1e10 * z + np.diag([0., 2.]))],
        [(0, 1, [0, 0, 0], -1e10 * (np.kron(z, eye) + np.kron(eye, z)))],
        positions=[[0., 0., 0.], [.4, 0., 0.]])
    report = solve_retained_low_energy(canonical(raw), {"supercell_shape": [1, 1, 1], "eigenvalues": 4,
        "eigenstate_analysis": {"permutations": [{"name": "swap", "sites": [1, 0]}]}})["eigenstate_analysis"]
    assert report["operators"]["swap"]["conservation"]["status"] == "not_conserved"
    assert not report["states"][0]["quantum_numbers"]["swap"]["good_quantum_number"]


@pytest.mark.parametrize("length", [2, 9])
def test_redundant_onsite_pair_cancellation_cannot_hide_broken_charge(length):
    z, x, eye = np.diag([-1., 1.]), np.array([[0., 1.], [1., 0.]]), np.eye(2)
    raw = charge_model(2e10 * z + x)
    raw["bond_terms"] = pair_model(2, [], [(0, 0, [1, 0, 0], -1e10 * (np.kron(z, eye) + np.kron(eye, z)))])["bond_terms"]
    report = solve_retained_low_energy(canonical(raw), {"supercell_shape": [length, 1, 1], "eigenvalues": 2,
        "eigenstate_analysis": {"charges": [CHARGE]}})["eigenstate_analysis"]
    assert report["operators"]["Mz"]["conservation"]["status"] != "conserved"
    assert all(not s["quantum_numbers"]["Mz"]["good_quantum_number"] for s in report["states"])


def test_canonical_support_norm_matches_independent_global_matrix():
    from quantum.eigenstate_analysis import canonical_local_supports, normalized_support_norm
    rng = np.random.default_rng(81)
    a = rng.normal(size=(3, 3)) + 1j * rng.normal(size=(3, 3)); a += a.conj().T
    b = rng.normal(size=(9, 9)) + 1j * rng.normal(size=(9, 9)); b += b.conj().T
    h = np.kron(a, np.eye(3)) + b
    centered = h - np.trace(h) / 9 * np.eye(9)
    terms = canonical_local_supports([((0,), a), ((0, 1), b)], 3)
    actual = np.zeros((9, 9), complex)
    for sites, matrix in terms:
        actual += matrix if len(sites) == 2 else (np.kron(matrix, np.eye(3)) if sites == (0,) else np.kron(np.eye(3), matrix))
    np.testing.assert_allclose(actual, centered, atol=1e-12)
    assert normalized_support_norm(terms, 3) == pytest.approx(np.linalg.norm(centered) / 3)


@pytest.mark.parametrize("offset,scale", [(0., 1e-12), (1e6, 1.)])
def test_energy_units_and_origin_do_not_hide_nonconservation(offset, scale):
    calc = solve_retained_low_energy(canonical(charge_model(offset * np.eye(2) + scale * np.array([[0., 1.], [1., 0.]]))), {
        "supercell_shape": [1, 1, 1], "eigenvalues": 2, "eigenstate_analysis": {"charges": [CHARGE]}})
    assert calc["eigenstate_analysis"]["operators"]["Mz"]["conservation"]["status"] == "not_conserved"


def test_charge_identity_offset_does_not_hide_nonconservation_or_variance():
    raw = charge_model(np.array([[0., 1.], [1., 0.]]))
    raw["physical_observables"]["operators"][0]["matrices"][1] = encoded(1e12 * np.eye(2) + np.diag([-.5, .5]))
    result = solve_retained_low_energy(canonical(raw), {"supercell_shape": [1, 1, 1], "eigenvalues": 2,
        "eigenstate_analysis": {"charges": [CHARGE]}})["eigenstate_analysis"]
    assert result["operators"]["Mz"]["conservation"]["status"] == "not_conserved"
    for state in result["states"]:
        value = state["quantum_numbers"]["Mz"]
        assert not value["sharp"]
        assert not value["good_quantum_number"]
        assert value["variance"] == pytest.approx(.25)


def test_per_state_physical_tensor_outputs_are_preflighted():
    from test_physical_observables import attach
    from quantum.retained_ed import prepare_retained_ed
    raw, _ = attach(pair_model(2, [(0, np.diag([0., 1.]))], []))
    with pytest.raises(ValueError, match="workspace"):
        prepare_retained_ed(canonical(raw), {"supercell_shape": [6, 1, 1], "eigenvalues": 64,
            "eigenstate_analysis": True, "observables": ["physical_correlations"], "max_memory_mb": 4})


def test_large_sector_entanglement_output_does_not_evade_memory_preflight():
    result = run_three_dimensional_workflow(chain_model(.5), {
        "task": "quantum_low_energy", "spin": .5, "supercell_shape": [24, 1, 1],
        "sz_total": 12, "eigenvalues": 1, "eigenstate_analysis": True,
        "observables": ["entanglement"], "max_memory_mb": 64})
    assert result["status"] != "ok"
    assert "workspace" in str(result)


def test_exact_sector_operator_check_budgets_lifted_identity_columns():
    model = spin_bond_model(np.eye(3), [[0, 0, 0]], [(0, 0, (1, 0, 0), np.diag([1., 1., 2.]))])
    result = run_three_dimensional_workflow(model, {"task": "quantum_low_energy", "spin": .5,
        "supercell_shape": [16, 1, 1], "sz_total": 4, "momentum": [0, 0, 0],
        "eigenvalues": 2, "eigenstate_analysis": True, "max_memory_mb": 6})
    assert result["status"] == "invalid_request"
    assert "workspace" in result["blocker"]


def test_comparison_outputs_share_one_memory_budget():
    result = run_three_dimensional_workflow(chain_model(.5), {"task": "quantum_low_energy", "spin": .5,
        "supercell_shape": [2, 1, 1], "sz_total": 0, "compare_sectors": [{"sz_total": 1}] * 100,
        "eigenvalues": 2, "eigenstate_analysis": True, "observables": ["correlations"], "max_memory_mb": .2})
    assert result["status"] == "invalid_request"
    assert "workspace" in result["blocker"]


def test_dense_sector_lapack_workspace_is_budgeted():
    result = run_three_dimensional_workflow(chain_model(.5), {"task": "quantum_low_energy", "spin": .5,
        "supercell_shape": [9, 1, 1], "eigenvalues": 2, "eigenstate_analysis": True, "max_memory_mb": 6})
    assert result["status"] == "invalid_request"
    assert "workspace" in result["blocker"]


def test_explicit_charge_labels_and_operator_storage_are_budgeted():
    from quantum.retained_ed import prepare_retained_ed
    model = canonical(charge_model(np.diag([0., 1.])))
    prepare_retained_ed(model, {"supercell_shape": [1, 1, 1], "eigenvalues": 2,
                               "eigenstate_analysis": True, "max_memory_mb": .5})
    with pytest.raises(ValueError, match="workspace"):
        prepare_retained_ed(model, {"supercell_shape": [1, 1, 1], "eigenvalues": 2,
            "eigenstate_analysis": {"charges": [{**CHARGE, "name": "Q" + str(i)} for i in range(32)]},
            "max_memory_mb": .5})


@pytest.mark.parametrize("analysis,match", [
    ({"charges": [CHARGE]}, "physical operator"),
    ({"permutations": [{"name": "bad", "sites": [0, 0]}]}, "bijectively"),
    ({"resolve_degeneracies": "yes"}, "boolean"),
    ({"tolerance": float("nan")}, "finite"),
    ({"unknown": True}, "unknown"),
])
def test_retained_analysis_rejects_unsupported_or_ambiguous_requests(analysis, match):
    with pytest.raises(ValueError, match=match):
        solve_retained_low_energy(canonical(pair_model(2, [(0, np.diag([0., 1.]))], [])), {
            "supercell_shape": [2, 1, 1], "eigenvalues": 2, "eigenstate_analysis": analysis})


def test_analysis_is_persisted_in_public_result_and_report(tmp_path):
    from research.report import render_research_report
    import json
    raw = charge_model(np.diag([0., 1.]))
    result, run = run_ed(tmp_path, raw, supercell_shape=[2, 1, 1], eigenvalues=4,
        eigenstate_analysis={"charges": [CHARGE]}, observables=["entanglement", "physical_observables"])
    assert result["scientific_status"] == "usable_within_scope", result
    report = result["calculation"]["eigenstate_analysis"]
    assert len(report["states"]) == 4
    assert all(r["quantum_numbers"]["Mz"]["good_quantum_number"] for r in report["states"])
    rendered = render_research_report(run, tmp_path / "report")
    assert rendered["calculations_started"] == 0
    saved = json.loads((run / "steps" / "ed" / "result.json").read_text())
    assert saved["calculation"]["eigenstate_analysis"]["schema_version"] == "eigenstate-analysis/v1"
    assert any("eigenstate-analysis/v1" in p.read_text() for p in (tmp_path / "report").rglob("*.md"))
    assert any("ed_eigenstate_analysis" == d["kind"] for d in result["diagnostics"])
