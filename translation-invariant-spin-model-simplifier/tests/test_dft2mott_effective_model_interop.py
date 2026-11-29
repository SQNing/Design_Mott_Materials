"""The real dft2mott handoff: what it certifies, and what it must still declare.

dft2mott exports `effective_model.json` in the `cpn_pair_model` shape itself, so
the two chains already meet on a machine contract. This test records one real
export -- the square-lattice Hubbard example, J = 4 t^2 / U = 250 meV, a Kramers
doublet with d = 2 -- and pins what the consumer can do with it.

The recorded numbers are the ones dft2mott wrote, with the 1e-14 round-off in
the y-bond removed. `shell` is the string "?" because the strong-coupling
expansion does not know which shell a bond belongs to, and the consumer must
not invent it.
"""
import copy
import sys
from pathlib import Path

import numpy as np
import pytest

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from common.canonical_hamiltonian import compile_canonical_hamiltonian
from common.cpn_pair_model import normalize_cpn_pair_model, validate_cpn_pair_model
from common.hamiltonian_symmetry_gate import (
    SymmetryGateRequest,
    run_hamiltonian_symmetry_gate,
)

PROVENANCE = {
    "source": "inputs/wannier90_hr.dat (synthetic NN square lattice)",
    "U_eV": 4.0,
    "t_eV": 0.5,
}
EXCHANGE = [
    [0.0, 0.0, 0.0, 0.0],
    [0.0, -125.0, 125.0, 0.0],
    [0.0, 125.0, -125.0, 0.0],
    [0.0, 0.0, 0.0, 0.0],
]
EXPORT = {
    "schema_version": 1,
    "model_bond_label": "cpn_pair_model",
    "classical_bond_label": "cpn",
    "local_dimension": 2,
    "energy_unit": "meV",
    "structure": {
        "lattice_vectors": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 10.0]],
        "positions": [[0.0, 0.0, 0.0]],
    },
    "pair_operator_convention": {
        "representation": "pair_matrix",
        "pair_basis_order": "site_i_major_site_j_minor",
        "tensor_view": {
            "kind": "K_ab_cd",
            "index_order": ["left_bra", "right_bra", "left_ket", "right_ket"],
        },
    },
    "onsite_terms": [{
        "kind": "local_operator_matrix",
        "site": 0,
        "payload": {"matrix": [[0.0, 0.0], [0.0, 0.0]]},
    }],
    "bond_terms": [
        {"source": 0, "target": 0, "translation": [0, 1, 0], "matrix_shape": [4, 4],
         "shell": "?", "pair_matrix": EXCHANGE},
        {"source": 0, "target": 0, "translation": [1, 0, 0], "matrix_shape": [4, 4],
         "shell": "?", "pair_matrix": EXCHANGE},
    ],
    "pair_identity_provider": "dft2mott-model:strong_coupling_expansion",
    "provenance": PROVENANCE,
}


def _declared(payload):
    """Add the one field dft2mott does not emit: how the retained space rotates."""
    payload = copy.deepcopy(payload)
    payload["retained_local_space"] = {
        "factorization": {"kind": "generic_multiplet", "local_dimension": 2, "spin": 0.5},
    }
    return payload


def _full_star(payload):
    """Export the mirror bonds too; the example keeps only +x and +y."""
    payload = copy.deepcopy(payload)
    terms = payload["bond_terms"]
    known = {tuple(term["translation"]) for term in terms}
    for term in list(terms):
        mirrored = tuple(-int(value) for value in term["translation"])
        if mirrored in known:
            continue
        mirror = copy.deepcopy(term)
        mirror["translation"] = list(mirrored)
        terms.append(mirror)
        known.add(mirrored)
    return payload


def _gate(payload):
    canonical = compile_canonical_hamiltonian(normalize_cpn_pair_model(payload))
    return run_hamiltonian_symmetry_gate(canonical, SymmetryGateRequest())


def test_recorded_export_validates_and_keeps_its_provenance():
    validate_cpn_pair_model(EXPORT)

    normalised = normalize_cpn_pair_model(EXPORT)

    assert normalised["schema_version"] == "lattice-term-contract/v1"
    assert normalised["provenance"] == PROVENANCE
    assert normalised["energy_unit"] == "meV"
    assert normalised["pair_identity_provider"] == "dft2mott-model:strong_coupling_expansion"


def test_recorded_export_certifies_only_the_identity():
    """No representation and half the star: the sound answer is the floor."""
    normalised = normalize_cpn_pair_model(EXPORT)

    assert normalised["symmetry_synthesis"]["mode"] == "identity-only"
    assert len(normalised["symmetry"]["operations"]) == 1
    assert _gate(EXPORT)["status"] == "ok"


def test_star_alone_still_certifies_nothing_without_a_representation():
    normalised = normalize_cpn_pair_model(_full_star(EXPORT))

    assert normalised["symmetry_synthesis"]["mode"] == "identity-only"


def test_declaring_the_multiplet_certifies_the_operations_that_respect_the_two_bonds():
    normalised = normalize_cpn_pair_model(_declared(EXPORT))
    operations = normalised["symmetry"]["operations"]

    assert normalised["symmetry_synthesis"]["mode"] == "derived-from-lattice"
    assert len(operations) == 4
    rotations = {tuple(tuple(row) for row in operation["rotation"]) for operation in operations}
    # Identity, the z mirror, the x<->y mirror and their product; inversion maps
    # (1, 0, 0) to (-1, 0, 0), which this export never declared.
    assert rotations == {
        ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
        ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
    }


def test_full_star_and_declaration_certify_the_square_lattice_group():
    gate = _gate(_declared(_full_star(EXPORT)))
    validation = gate["symmetry_validation"]

    assert gate["status"] == "ok"
    assert validation["target_group"]["operation_count"] == 16
    assert validation["max_absolute_residual"] < 1e-9


def test_complex_entries_in_the_dft2mott_encoding_survive_the_compiler():
    """dft2mott writes {"kind": "complex", "re", "im"}; the compiler must read it."""
    payload = _declared(_full_star(EXPORT))
    payload["bond_terms"][0]["pair_matrix"][0][0] = {"kind": "complex", "re": 1.0, "im": 0.5}

    canonical = compile_canonical_hamiltonian(normalize_cpn_pair_model(payload))
    coefficient = canonical["terms"][0]["coefficient"]

    assert complex(coefficient[0][0]) == 1.0 + 0.5j
