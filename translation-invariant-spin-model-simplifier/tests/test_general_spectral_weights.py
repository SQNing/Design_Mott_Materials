"""Harmonic weights from explicit operators, independent of benchmark routing."""
import sys
import copy
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


def test_complex_squeezed_oscillator_weight_and_independent_covariance():
    from lswt.general_spectral_weights import bosonic_modes, vacuum_creation_covariance
    a, b = 2., .4 + .2j
    h = np.array([[a, b], [b.conjugate(), a]])
    frequencies, modes, diagnostic = bosonic_modes(h)
    omega = np.sqrt(a * a - abs(b) ** 2)
    assert frequencies == pytest.approx([omega])
    assert np.allclose(modes.conj().T @ np.diag([1., -1.]) @ modes, np.eye(1), atol=1e-12)
    negative = np.array([[0., 1.], [1., 0.]]) @ modes.conj()
    c = np.array([1., 1.]) / np.sqrt(2)
    expected = (a - b.real) / (2 * omega)
    assert abs(c @ negative[:, 0]) ** 2 == pytest.approx(expected, abs=1e-12)
    covariance = vacuum_creation_covariance(h)
    assert c @ covariance @ c.conj() == pytest.approx(expected, abs=1e-12)
    assert diagnostic["maximum_residual"] < 1e-12


def test_degenerate_complex_bosons_match_truncated_fock_oracle():
    from lswt.general_spectral_weights import bosonic_modes, vacuum_creation_covariance
    ncut = 9
    annihilator = np.diag(np.sqrt(np.arange(1, ncut)), 1)
    operators = [np.kron(annihilator, np.eye(ncut)), np.kron(np.eye(ncut), annihilator)]
    u, _ = np.linalg.qr(np.array([[1. + .2j, .3 - .7j], [.6 + .4j, 2. - .1j]]))
    a = 2 * np.eye(2)
    b = .2 * u @ u.T
    h = np.block([[a, b], [b.conj().T, a]])
    frequencies, modes, _ = bosonic_modes(h)
    assert np.allclose(frequencies, np.sqrt(4 - .04), atol=1e-12)
    dense = sum(a[i, j] * operators[i].conj().T @ operators[j] +
                .5 * b[i, j] * operators[i].conj().T @ operators[j].conj().T +
                .5 * b[i, j].conjugate() * operators[j] @ operators[i]
                for i in range(2) for j in range(2))
    energies, vectors = np.linalg.eigh(dense)
    physical = (operators[0] + operators[0].conj().T) / np.sqrt(2)
    expected = np.vdot(vectors[:, 0], physical @ physical @ vectors[:, 0]).real
    c = np.array([1., 0., 1., 0.]) / np.sqrt(2)
    swap = np.block([[np.zeros((2, 2)), np.eye(2)], [np.eye(2), np.zeros((2, 2))]])
    negative = swap @ modes.conj()
    assert np.linalg.norm(c @ negative) ** 2 == pytest.approx(expected, abs=1e-10)
    assert c @ vacuum_creation_covariance(h) @ c.conj() == pytest.approx(expected, abs=1e-10)
    assert np.linalg.norm(c @ negative @ u) ** 2 == pytest.approx(expected, abs=1e-10)


def test_number_conserving_zero_modes_have_a_finite_reference_vacuum():
    from lswt.general_spectral_weights import bosonic_modes, vacuum_creation_covariance
    h = np.diag([0., 1., 0., 1.])
    energies, modes, _ = bosonic_modes(h)
    assert energies == pytest.approx([0., 1.])
    assert np.allclose(modes[2:], 0)
    assert np.array_equal(vacuum_creation_covariance(h), np.diag([0., 0., 1., 1.]))


def test_singular_paired_mode_is_not_given_an_arbitrary_normalization():
    from lswt.general_spectral_weights import bosonic_modes
    with pytest.raises(ValueError, match="gapless|positive"):
        bosonic_modes(np.ones((2, 2)))


def test_semidefinite_paired_hamiltonian_keeps_finite_norm_zero_sector():
    from lswt.general_spectral_weights import bosonic_modes, vacuum_creation_covariance
    u, _ = np.linalg.qr(np.array([[1+.2j, .3-.7j], [.6+.4j, 2-.1j]]))
    a = u @ np.diag([0., 2.]) @ u.conj().T
    b = u @ np.diag([0., .3+.2j]) @ u.T
    h = np.block([[a, b], [b.conj().T, a.conj()]])
    frequencies, modes, diagnostic = bosonic_modes(h)
    assert frequencies == pytest.approx([0., np.sqrt(4-.13)], abs=1e-12)
    negative = np.vstack([modes[2:].conj(), modes[:2].conj()])
    assert np.allclose(vacuum_creation_covariance(h), negative @ negative.conj().T, atol=1e-12)
    assert diagnostic["zero_mode_count"] == 1


def chain_payload(length=1, *, hopping=.31+.17j, pairing=.13+.07j):
    pair = np.zeros((4, 4), complex)
    pair[2, 1], pair[1, 2] = hopping, hopping.conjugate()
    pair[3, 0], pair[0, 3] = pairing, pairing.conjugate()
    from common.model_analysis import _complex_payload
    return {"payload_kind": "python_glswt_local_rays", "local_dimension": 2,
        "supercell_shape": [length, 1, 1], "positions": [[.21, .13, 0]],
        "initial_local_rays": [{"cell": [i, 0, 0], "site": 0, "vector": [1, 0]} for i in range(length)],
        "onsite_terms": [{"site": 0, "matrix": [[0, 0], [0, 3]]}],
        "pair_couplings": [{"source": 0, "target": 0, "R": [1, 0, 0], "pair_matrix": _complex_payload(pair)}]}


def spin_block():
    return {"schema_version": "local-observables/v1", "operators": [{
        "observable_id": "moment", "site": 0, "components": ["x", "y", "z"],
        "units": "mu_B", "coordinate_frame": "global_cartesian",
        "matrices": [np.array([[0, 1], [1, 0]]) / 2,
                     np.array([[0, -1j], [1j, 0]]) / 2, np.diag([.5, -.5])]}]}


def weights(payload, block=None, q=None, **settings):
    from lswt.general_spectral_weights import general_spectral_weights
    return general_spectral_weights(payload, block or spin_block(), q or [[.173, 0, 0]],
                                    {"spectral_weights": {"component": "x"}, **settings})


def test_nonreciprocal_frequency_matches_exact_one_particle_fourier_state():
    # The independent finite Hamiltonian acts on O(q)|vac>, fixing the sign
    # without calling the quadratic assembler or any bosonic diagonalization.
    n, q, hopping = 9, 2 / 9, .31 + .17j
    matrix = 3 * np.eye(n, dtype=complex)
    for site in range(n):
        matrix[site, (site+1) % n] += hopping
        matrix[(site+1) % n, site] += hopping.conjugate()
    excitation = np.exp(-2j*np.pi*q*np.arange(n)) / np.sqrt(n)
    expected = np.vdot(excitation, matrix @ excitation).real
    result = weights(chain_payload(hopping=hopping, pairing=0j), q=[[q, 0, 0]])
    assert result["status"] == "ok"
    assert result["q_points"][0]["bands"][0]["omega"] == pytest.approx(expected, abs=1e-12)
    assert result["q_points"][0]["bands"][0]["weight"] == pytest.approx(.25, abs=1e-12)


def test_magnetic_cell_folding_preserves_bright_mode_and_total_weight():
    for q in (.173, .337, -.12, .25):
        primitive = weights(chain_payload(), q=[[q, 0, 0]])
        folded = weights(chain_payload(4), q=[[q, 0, 0]])
        assert primitive["status"] == folded["status"] == "ok"
        assert folded["sum_rule"]["values"] == pytest.approx(primitive["sum_rule"]["values"], abs=1e-10)
        bright = [band for band in folded["q_points"][0]["bands"] if band["weight"] > 1e-9]
        assert len(bright) == 1
        assert bright[0]["omega"] == pytest.approx(primitive["q_points"][0]["bands"][0]["omega"], abs=1e-10)


def test_complex_local_basis_change_preserves_full_spectral_tensor():
    from research.contracts import restore_complex
    from common.model_analysis import _complex_payload
    payload, operators = chain_payload(2), spin_block()
    before = weights(payload, operators)
    u, _ = np.linalg.qr(np.array([[1+.2j, .3-.7j], [.6+.4j, 2-.1j]]))
    for ray in payload["initial_local_rays"]:
        ray["vector"] = _complex_payload(u.conj().T @ np.array([1, 0]))
    payload["onsite_terms"][0]["matrix"] = _complex_payload(u.conj().T @ np.diag([0., 3.]) @ u)
    from lswt.python_glswt_solver import _deserialize_pair_matrix
    pair = _deserialize_pair_matrix(payload["pair_couplings"][0]["pair_matrix"])
    uu = np.kron(u, u)
    payload["pair_couplings"][0]["pair_matrix"] = _complex_payload(uu.conj().T @ pair @ uu)
    operators["operators"][0]["matrices"] = [u.conj().T @ matrix @ u for matrix in operators["operators"][0]["matrices"]]
    after = weights(payload, operators)
    assert before["status"] == after["status"] == "ok"
    assert np.allclose(restore_complex(before["sum_rule"]["tensors"]), restore_complex(after["sum_rule"]["tensors"]), atol=1e-10)
    for left, right in zip(before["q_points"][0]["bands"], after["q_points"][0]["bands"]):
        assert left["omega"] == pytest.approx(right["omega"], abs=1e-10)
        assert np.allclose(restore_complex(left["tensor"]), restore_complex(right["tensor"]), atol=1e-10)


def test_onsite_only_qutrit_complete_operator_and_harmonic_sum_rule():
    payload = {"payload_kind": "python_glswt_local_rays", "local_dimension": 3,
        "supercell_shape": [1, 1, 1], "positions": [[0, 0, 0]], "pair_couplings": [],
        "initial_local_rays": [{"cell": [0, 0, 0], "site": 0, "vector": [1, 0, 0]}],
        "onsite_terms": [{"site": 0, "matrix": np.diag([0., 1.7, 3.2]).tolist()}]}
    operator = np.array([[.7, .3+.2j, .4-.5j], [.3-.2j, 0, .1j], [.4+.5j, -.1j, 2.]])
    block = spin_block()
    block["operators"][0].update(components=["x"], matrices=[operator])
    result = weights(payload, block)
    assert result["status"] == "ok"
    assert [b["omega"] for b in result["q_points"][0]["bands"]] == pytest.approx([1.7, 3.2])
    assert [b["weight"] for b in result["q_points"][0]["bands"]] == pytest.approx([.13, .41])
    exact_connected = (operator @ operator)[0, 0] - operator[0, 0]**2
    assert result["sum_rule"]["values"] == pytest.approx([exact_connected.real])


def test_harmonic_memory_and_missing_operator_gates():
    with pytest.raises(ValueError, match="max_memory_mb"):
        weights(chain_payload(4), max_memory_mb=.001)
    block = spin_block()
    block["operators"].append({**block["operators"][0], "observable_id": "another"})
    with pytest.raises(ValueError, match="unambiguous"):
        weights(chain_payload(), block)
    with pytest.raises(ValueError, match="component"):
        weights(chain_payload(), spectral_weights={"component": "missing"})


def test_many_translation_kernels_count_toward_harmonic_memory_budget():
    p = chain_payload(hopping=1e-5+0j, pairing=0j)
    bond = p["pair_couplings"][0]
    p["pair_couplings"] = [{**bond, "R": [r, 0, 0]} for r in range(1, 1001)]
    with pytest.raises(ValueError, match="max_memory_mb"):
        weights(p, max_memory_mb=.02)


def test_spectral_tensor_output_storage_counts_toward_memory_budget():
    with pytest.raises(ValueError, match="max_memory_mb"):
        weights(chain_payload(pairing=0j), q=[[float(q), 0, 0] for q in np.linspace(.01, .49, 200)],
                max_memory_mb=.5)


def test_actual_afm_chain_modes_have_uniform_and_staggered_form_factors():
    from three_dimensional.quantum_operators import spin_operators, pair_operator
    from common.model_analysis import _complex_payload
    p = chain_payload(2)
    p["positions"] = [[0, 0, 0]]
    p["onsite_terms"] = []
    p["initial_local_rays"][1]["vector"] = [0, 1]
    for exchange in (.37, 2.1):
        p["pair_couplings"][0]["pair_matrix"] = _complex_payload(pair_operator(exchange*np.eye(3), spin_operators(.5)))
        for q in (.037, .173, .43):
            result = weights(p, q=[[q, 0, 0]])
            assert result["status"] == "ok"
            k = 2*np.pi*q
            expected = .25*(1-np.cos(k))/abs(np.sin(k))
            assert result["sum_rule"]["values"] == pytest.approx([expected], abs=1e-10)
            bands = result["q_points"][0]["bands"]
            assert [b["omega"] for b in bands] == pytest.approx([exchange*abs(np.sin(k))]*2, abs=1e-10)
            assert result["q_points"][0]["degenerate_groups"][0]["bands"] == [0, 1]


def test_explicit_phase_dressing_and_ray_gauge_preserve_physical_weights():
    from research.contracts import restore_complex
    p = chain_payload(2)
    before = weights(p)
    p["rotating_frame_realization"] = {"kind": "site_phase_gauge", "supercell_shape": [2, 1, 1],
        "supercell_site_phases": [{"cell": [i, 0, 0], "site": 0, "phase": phase}
                                 for i, phase in enumerate((.31, -.72))]}
    gauge = weights(p)
    p["quadratic_phase_dressing_mode"] = "explicit_block_dressing"
    explicit = weights(p)
    for result in (gauge, explicit):
        assert result["status"] == "ok"
        assert np.allclose(restore_complex(result["sum_rule"]["tensors"]),
                           restore_complex(before["sum_rule"]["tensors"]), atol=1e-10)


def test_multiple_basis_positions_and_selectively_declared_operator():
    from lswt.general_spectral_weights import general_spectral_weights
    from common.model_analysis import _complex_payload
    p = chain_payload()
    p["positions"] = [[0, 0, 0], [.37, .11, .03]]
    p["initial_local_rays"].append({"cell": [0, 0, 0], "site": 1, "vector": [1, 0]})
    p["onsite_terms"].append({"site": 1, "matrix": [[0, 0], [0, 2.3]]})
    pair = np.zeros((4, 4), complex)
    pair[2, 1], pair[1, 2] = .4+.23j, .4-.23j
    p["pair_couplings"] = [{"source": 0, "target": 1, "R": [0, 0, 0], "pair_matrix": _complex_payload(pair)}]
    block = spin_block()
    block["operators"].append({**copy.deepcopy(block["operators"][0]), "site": 1})
    q = np.array([.21, .17, 0.])
    h = np.array([[3., .4+.23j], [.4-.23j, 2.3]])
    energies, states = np.linalg.eigh(h)
    phase = np.exp(-2j*np.pi*np.asarray(p["positions"]) @ q)
    expected = abs(states.conj().T @ phase / np.sqrt(2) / 2)**2
    result = weights(p, block, q=[q.tolist()])
    bands = result["q_points"][0]["bands"]
    assert [b["omega"] for b in bands] == pytest.approx(energies)
    assert [b["weight"] for b in bands] == pytest.approx(expected)
    block["operators"] = block["operators"][1:]
    partial = weights(p, block, q=[q.tolist()])
    assert partial["measured_sites_per_magnetic_cell"] == 1
    assert [b["weight"] for b in partial["q_points"][0]["bands"]] == pytest.approx(abs(states[1])**2/4)


def test_public_retained_onsite_qutrit_reference_to_spectral_weights(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "quantum" / "tests"))
    from test_retained_ed import pair_model, encoded
    from research.examples import request_for
    from research.workflow import prepare_research_task, execute_research_action
    from research.contracts import validate_observables_block
    raw = pair_model(3, [(0, np.diag([0., 1.7, 3.2]))], [])
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [{
        "observable_id": "electric_dipole", "site": 0, "basis_ref": "basis:retained_local",
        "components": ["x"], "units": "e_Angstrom", "coordinate_frame": "global_cartesian",
        "matrices": [encoded([[.7, .3+.2j, .4-.5j], [.3-.2j, 0, .1j], [.4+.5j, -.1j, 2.]])]}]}
    run = tmp_path / "research"
    assert prepare_research_task(request_for(raw, "Compute supplied dipole response.",
        ["classical_ground_state", "harmonic_spectrum"]), run)["status"] == "ready"
    ground = execute_research_action(run, {"action_id": "ground", "type": "calculate",
        "task": "classical_ground_state", "reason": "Find a local multiplet reference.",
        "settings": {"max_linear_size": 1, "starts": 2, "max_sweeps": 20}}, wait=True)
    assert ground["scientific_status"] == "usable_within_scope", ground
    action = {"action_id": "response", "type": "calculate", "task": "harmonic_spectrum",
        "reason": "Measure the supplied dipole operator.", "reference_result": "ground",
        "settings": {"reduced_momenta": [[.13, 0, 0]], "spectral_weights": True}}
    result = execute_research_action(run, action, wait=True)
    assert result["scientific_status"] == "usable_within_scope", result
    block = validate_observables_block(result["calculation"]["observables"])
    got = block["dynamic"]["spectral_weights"]
    assert got["observable_id"] == "electric_dipole"
    assert got["units"] == "e_Angstrom^2"
    assert [b["omega"] for b in got["q_points"][0]["bands"]] == pytest.approx([1.7, 3.2])
    assert got["sum_rule"]["values"] == pytest.approx([.54], abs=1e-9)
    bad = copy.deepcopy(action)
    bad["action_id"] = "missing"
    bad["settings"]["spectral_weights"] = {"observable_id": "inferred_spin"}
    rejected = execute_research_action(run, bad, wait=True)
    assert rejected["scientific_status"] == "unsupported", rejected
    assert not (run / "steps/missing/input.json").exists()


def test_public_spin_reference_to_physical_transverse_weights(tmp_path):
    from three_dimensional.examples import cubic_input
    from research.workflow import prepare_research_task, execute_research_action
    run = tmp_path / "spin"
    request = {"model": cubic_input(-1.37, {})["model"], "question": "Measure harmonic transverse spin response.",
               "requested_tasks": ["classical_ground_state", "harmonic_spectrum"]}
    assert prepare_research_task(request, run)["status"] == "ready"
    ground = execute_research_action(run, {"action_id": "ground", "type": "calculate",
        "task": "classical_ground_state", "reason": "Find a ferromagnetic reference.",
        "settings": {"supercell_shape": [2, 2, 2], "spin_length": .5, "starts": 1, "seed": 31,
                     "initial_spins": [[0, 0, .5]] * 8}}, wait=True)
    assert ground["scientific_status"] == "usable_within_scope", ground
    result = execute_research_action(run, {"action_id": "response", "type": "calculate",
        "task": "harmonic_spectrum", "reason": "Evaluate transverse weights with magnetic folding.",
        "reference_result": "ground", "settings": {"spin": .5,
            "reduced_momenta": [[0, 0, 0], [.23, .19, .11]],
            "spectral_weights": {"observable_id": "spin", "component": "x"}}}, wait=True)
    assert result["scientific_status"] == "usable_within_scope", result
    got = result["calculation"]["observables"]["dynamic"]["spectral_weights"]
    assert got["sum_rule"]["values"] == pytest.approx([.25, .25], abs=1e-10)
    assert len(got["q_points"][0]["bands"]) == 8


@pytest.mark.parametrize("spin,length", [(.5, 1), (.5, 2), (1., 2)])
def test_arbitrary_rotated_ferromagnetic_zero_modes_have_finite_weights(spin, length):
    from three_dimensional.quantum_operators import spin_operators, pair_operator
    from common.model_analysis import _complex_payload
    operators = spin_operators(spin)
    direction = np.array([.17, .41, .7])
    direction /= np.linalg.norm(direction)
    ray = np.linalg.eigh(np.einsum("a,aij->ij", direction, operators))[1][:, -1]
    p = chain_payload(length)
    p["local_dimension"] = len(ray)
    p["onsite_terms"] = []
    for record in p["initial_local_rays"]:
        record["vector"] = _complex_payload(ray)
    p["pair_couplings"][0]["pair_matrix"] = _complex_payload(pair_operator(-1.37*np.eye(3), operators))
    block = spin_block()
    block["operators"][0]["matrices"] = operators.tolist()
    result = weights(p, block, q=[[0, 0, 0], [.17, 0, 0]], spectral_weights=True)
    assert result["status"] == "ok", result
    assert result["sum_rule"]["values"] == pytest.approx([spin, spin], abs=1e-10)
    assert result["diagnostics"][0]["zero_mode_count"] == 1


@pytest.mark.parametrize("field,value", [("omega", float("nan")), ("weight", float("inf")), ("omega", -1.)])
def test_contract_rejects_nonphysical_numeric_spectral_records(field, value):
    from research.contracts import validate_spectral_weights_block
    result = weights(chain_payload())
    result["q_points"][0]["bands"][0][field] = value
    with pytest.raises(ValueError, match="finite"):
        validate_spectral_weights_block(result)
