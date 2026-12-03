"""Phase 5 handoff: dft2model cpn payload -> spinforge canonical model + contract."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from e2e.contract import lower_cpn_pair_model  # noqa: E402


def _encoded(matrix):
    """Real matrices are serialized as plain nested lists by dft2model."""
    matrix = np.asarray(matrix, dtype=complex)
    return [[float(value.real) if abs(value.imag) < 1e-15 else
             complex(float(value.real), float(value.imag))
             for value in row] for row in matrix]


def _cpn_payload():
    """Minimal but structurally complete two-level cpn_pair_model payload."""
    sz = np.diag([0.5, -0.5])
    sx = np.array([[0.0, 0.5], [0.5, 0.0]])
    pair = np.real(np.kron(sz, sz) + 0.25 * (np.kron(sx, sx)))
    return {
        "schema_version": 1,
        "energy_unit": "meV",
        "local_dimension": 2,
        "local_basis_labels": ["up", "down"],
        "onsite_terms": [{"kind": "local_operator_matrix", "site": 0,
                          "payload": {"matrix": _encoded(np.zeros((2, 2)))}}],
        "bond_terms": [{"source": 0, "target": 0, "translation": [1, 0, 0],
                        "pair_matrix": _encoded(pair)}],
        "structure": {"lattice_vectors": [[3.81, 0, 0], [0, 3.81, 0], [0, 0, 3.81]],
                      "positions": [[0.5, 0.5, 0.5]]},
        "physical_observables": {
            "schema_version": "local-observables/v1",
            "operators": [{
                "observable_id": "magnetic_moment", "site": 0,
                "basis_ref": "basis:retained_local", "components": ["x", "y", "z"],
                "units": "mu_B", "coordinate_frame": "global_cartesian",
                "matrices": [_encoded(sx), _encoded(sx), _encoded(sz)],
                "bond_corrections": [{
                    "source": 0, "target": 0, "translation": [1, 0, 0],
                    "anchor": "source", "order": 2,
                    "matrices": [_encoded(0.01 * np.kron(sx, sz)),
                                 _encoded(0.01 * np.kron(sx, sz)),
                                 _encoded(0.02 * np.kron(sz, sz))],
                }],
            }],
        },
        "provenance": {"source": "unit-test"},
    }


def test_handoff_compiles_both_orders_with_observables():
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from common.cpn_pair_model import normalize_cpn_pair_model

    payload = _cpn_payload()
    model = compile_canonical_hamiltonian(normalize_cpn_pair_model(payload))
    registry = model["local_hilbert"]["basis_registry"]
    basis = next(iter(registry.values()))
    assert basis["dimension"] == 2
    assert model["physical_observables"]["operators"][0]["bond_corrections"][0]["order"] == 2


def test_contract_lowering_keeps_bonds_and_reports_onsite_shift():
    payload = _cpn_payload()
    contract = lower_cpn_pair_model(payload)
    assert contract["schema_version"] == "lattice-term-contract/v1"
    assert contract["local_dimension"] == 2
    assert len(contract["term_attachments"]["bond_terms"]) == 1
    bond = contract["term_attachments"]["bond_terms"][0]
    assert bond["cluster"][1]["translation"] == [1, 0, 0]
    assert contract["provenance"]["dropped_constant_onsite_shift_meV_per_site"] == 0.0
    json.dumps(contract)  # must be JSON serializable


def test_contract_lowering_refuses_non_scalar_onsite():
    payload = _cpn_payload()
    payload["onsite_terms"][0]["payload"]["matrix"] = _encoded(np.diag([1.0, -1.0]))
    with pytest.raises(SystemExit):
        lower_cpn_pair_model(payload)


def test_observable_component_selection_shrinks_the_measurement_plan():
    """Dressed 4-site correlations are only affordable when components are selected."""
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from common.cpn_pair_model import normalize_cpn_pair_model
    from common.physical_observables import prepare_physical_measurement

    model = compile_canonical_hamiltonian(normalize_cpn_pair_model(_cpn_payload()))
    request = {
        "observables": ["physical_observables", "physical_correlations"],
        "supercell_shape": [2, 1, 1],
        "max_memory_mb": 1e6,
        "observable_components": ["z"],
    }
    plan = prepare_physical_measurement(model, request)
    assert plan is not None
    assert plan["groups"]
    assert all(group["components"] == ["z"] for group in plan["groups"])
    with pytest.raises(ValueError, match="observable_components"):
        prepare_physical_measurement(model, {**request, "observable_components": ["w"]})
