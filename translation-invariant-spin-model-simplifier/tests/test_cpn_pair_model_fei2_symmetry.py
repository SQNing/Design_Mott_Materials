"""The official Sunny FeI2 model through the derived-symmetry path.

FeI2 in the Sunny.jl ``03_LSWT_SU3_FeI2`` example: a hexagonal cell with
a = b = 4.05012, c = 6.75214, one Fe per cell, S = 1, and six exchange bonds
with anisotropic 3x3 matrices. The official workflow reshapes the cell by
``[[1, 0, 0], [0, 1, -2], [0, 1, 2]]`` to hold the single-q order, so the
reshaped model has four Fe sublattices and 88 bonds.

The star is emitted with one reading per bond, which is what the contract asks
for: ``(i, j, R)`` and ``(j, i, -R)`` are the same bond, the derivation closes
the declared set under that reversal itself, and declaring both would count the
exchange twice.

These are the checks the toy cubic models cannot make: a real lattice, a real
anisotropic exchange, and a supercell whose symmetry group is smaller than the
chemical one.
"""
import sys
from pathlib import Path

import numpy as np
import pytest

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from common.canonical_hamiltonian import compile_canonical_hamiltonian
from common.cpn_magnetic_supercell import reshape_cpn_model_to_magnetic_supercell
from common.cpn_pair_model import normalize_cpn_pair_model
from common.hamiltonian_symmetry_action import axial_spin_rotation
from common.hamiltonian_symmetry_gate import (
    SymmetryGateRequest,
    run_hamiltonian_symmetry_gate,
)

A = 4.05012
C = 6.75214
LATTICE = [
    [A, 0.0, 0.0],
    [-A / 2.0, A * np.sqrt(3.0) / 2.0, 0.0],
    [0.0, 0.0, C],
]
RESHAPE = [[1, 0, 0], [0, 1, -2], [0, 1, 2]]

J1_PM, J1_PMPM, J1_ZPM = -0.236, -0.161, -0.261
# The published J1: Jxx != Jyy and a non-zero yz term.
J1 = [[J1_PM + J1_PMPM, 0.0, 0.0],
      [0.0, J1_PM - J1_PMPM, J1_ZPM],
      [0.0, J1_ZPM, -0.236]]
# The same exchange with the term that is odd under the 2-fold axis removed.
J1_SYMMETRISED = [[-0.236, 0.0, 0.0], [0.0, -0.236, 0.0], [0.0, 0.0, -0.236]]
J2 = [[0.026, 0.0, 0.0], [0.0, 0.026, 0.0], [0.0, 0.0, 0.113]]
J3 = [[0.166, 0.0, 0.0], [0.0, 0.166, 0.0], [0.0, 0.0, 0.211]]
J_P0 = [[0.037, 0.0, 0.0], [0.0, 0.037, 0.0], [0.0, 0.0, -0.036]]
J_P1 = [[0.013, 0.0, 0.0], [0.0, 0.013, 0.0], [0.0, 0.0, 0.051]]
J_P2A = [[0.068, 0.0, 0.0], [0.0, 0.068, 0.0], [0.0, 0.0, 0.073]]

REPRESENTATIVES = [
    ("J1", [1, 0, 0], J1),
    ("J2", [1, 2, 0], J2),
    ("J3", [2, 0, 0], J3),
    ("J'0", [0, 0, 1], J_P0),
    ("J'1", [1, 0, 1], J_P1),
    ("J'2a", [1, 2, 1], J_P2A),
]


def _spin_one():
    sz = np.diag([1.0, 0.0, -1.0]).astype(complex)
    raising = np.zeros((3, 3), dtype=complex)
    raising[0, 1] = np.sqrt(2.0)
    raising[1, 2] = np.sqrt(2.0)
    return [0.5 * (raising + raising.conj().T), -0.5j * (raising - raising.conj().T), sz]


SPIN = _spin_one()


def _pair_matrix(exchange):
    """Sum_ab J_ab S^a (x) S^b in the |S, m> basis, site i major."""
    total = np.zeros((9, 9), dtype=complex)
    for a in range(3):
        for b in range(3):
            if float(exchange[a][b]) == 0.0:
                continue
            total += float(exchange[a][b]) * np.kron(SPIN[a], SPIN[b])
    return total


def _serialised(matrix):
    return [[{"real": float(value.real), "imag": float(value.imag)} for value in row]
            for row in matrix]


def _space_group():
    import spglib

    dataset = spglib.get_symmetry((LATTICE, [[0.0, 0.0, 0.0]], [26]), symprec=1e-5)
    return dataset["rotations"]


def _star(representatives=None):
    """Propagate the representatives over the space group, one reading per bond.

    The first operation to reach an image fixes its matrix, which is the same
    convention an upstream sidecar needs when it stores one bond per type. Any
    image that two operations disagree on is reported, because it means the
    declared exchange itself breaks the symmetry that generated the star.

    Only one of ``(i, j, R)`` and ``(j, i, -R)`` is kept: they are one physical
    bond, and the derivation closes the declared set under the reversal.
    """
    representatives = REPRESENTATIVES if representatives is None else representatives
    star, conflicts = {}, []
    for name, displacement, exchange in representatives:
        for rotation in _space_group():
            image = np.asarray(rotation, dtype=int) @ np.asarray(displacement, dtype=int)
            key = tuple(int(value) for value in image)
            cartesian = np.asarray(axial_spin_rotation(LATTICE, rotation), dtype=float)
            matrix = cartesian @ np.asarray(exchange, dtype=float) @ cartesian.T
            if key in star:
                if not np.allclose(star[key][2], matrix, atol=1e-9):
                    conflicts.append((name, key))
                continue
            star[key] = (name, key, matrix)
    star = {key: entry for key, entry in star.items()
            if key >= tuple(-value for value in key)}
    return star, conflicts


def _payload(terms, positions, lattice_vectors):
    return {
        "schema_version": 1,
        "model_bond_label": "cpn_pair_model",
        "classical_bond_label": "cpn",
        "local_dimension": 3,
        "structure": {"lattice_vectors": lattice_vectors, "positions": positions},
        "retained_local_space": {
            "factorization": {"kind": "generic_multiplet", "local_dimension": 3, "spin": 1.0},
        },
        "bond_terms": terms,
        "onsite_terms": [],
    }


def _terms(entries):
    return [
        {
            "source": 0,
            "target": 0,
            "translation": [int(value) for value in displacement],
            "matrix_shape": [9, 9],
            "pair_matrix": _serialised(_pair_matrix(matrix)),
        }
        for _name, displacement, matrix in entries
    ]


def _normalised(entries, positions=None):
    return normalize_cpn_pair_model(
        _payload(_terms(entries), positions or [[0.0, 0.0, 0.0]], LATTICE))


def _gate(normalised_payload):
    canonical = compile_canonical_hamiltonian(normalised_payload)
    return run_hamiltonian_symmetry_gate(canonical, SymmetryGateRequest())


def _rotations(normalised_payload):
    return {tuple(tuple(int(value) for value in row)
                  for row in operation["rotation"])
            for operation in normalised_payload["symmetry"]["operations"]}


IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
INVERSION = ((-1, 0, 0), (0, -1, 0), (0, 0, -1))


def test_representative_only_payload_certifies_inversion_alone():
    """One bond per type keeps the operations that permute those types.

    Inversion is one of them, and that is not a formality: it maps a bond onto
    its own reversed reading, so it is certified exactly when the exchange is
    symmetric under exchanging the two sites. Every rotation needs the star.
    """
    normalised = _normalised(REPRESENTATIVES)

    assert normalised["symmetry_synthesis"]["mode"] == "derived-from-lattice"
    assert _rotations(normalised) == {IDENTITY, INVERSION}


def test_antisymmetric_exchange_is_not_certified_as_inversion_symmetry():
    """A Dzyaloshinskii-Moriya part breaks the site exchange inversion relies on."""
    exchange = np.array(J1, dtype=float).copy()
    exchange[0, 1] += 0.05
    exchange[1, 0] -= 0.05

    symmetric = _normalised([("J1", [1, 0, 0], J1)])
    antisymmetric = _normalised([("J1", [1, 0, 0], exchange)])

    assert INVERSION in _rotations(symmetric)
    assert INVERSION not in _rotations(antisymmetric)


def test_published_exchange_keeps_only_the_operations_that_preserve_the_z_pm_term():
    """The published J1 is odd under the 2-fold axis, and the derivation says so."""
    star, conflicts = _star()

    assert len(star) == 22
    # C2z and the vertical mirror each flip the sign of the yz term, so two of
    # the four operations that fix the bond disagree on its image.
    assert conflicts

    normalised = _normalised(star.values())
    operations = normalised["symmetry"]["operations"]

    assert normalised["symmetry_synthesis"]["mode"] == "derived-from-lattice"
    assert len(operations) == 4
    assert _gate(normalised)["status"] == "ok"


def test_symmetrised_exchange_certifies_the_full_space_group():
    """Remove the odd term and the same lattice certifies all 24 operations."""
    star, conflicts = _star([("J1", [1, 0, 0], J1_SYMMETRISED)] + list(REPRESENTATIVES[1:]))

    assert conflicts == []

    normalised = _normalised(star.values())

    assert normalised["symmetry_synthesis"]["mode"] == "derived-from-lattice"
    assert len(normalised["symmetry"]["operations"]) == 24
    gate = _gate(normalised)
    assert gate["status"] == "ok"
    assert gate["symmetry_validation"]["target_group"]["operation_count"] == 24


def test_one_perturbed_bond_drops_the_group_to_inversion_alone():
    """Scaling one bond keeps inversion, which maps it onto itself, and nothing else."""
    star, _conflicts = _star()
    entries = []
    for name, displacement, matrix in star.values():
        scaled = np.asarray(matrix, dtype=float)
        if tuple(displacement) == (1, 0, 0):
            scaled = 1.05 * scaled
        entries.append((name, displacement, scaled))

    normalised = _normalised(entries)

    assert normalised["symmetry_synthesis"]["mode"] == "derived-from-lattice"
    assert _rotations(normalised) == {IDENTITY, INVERSION}


def test_four_sublattice_reshaped_cell_certifies_translations_and_inversion():
    """The magnetic cell keeps the chemical translations plus inversion."""
    star, _conflicts = _star()
    structural = {
        "lattice_vectors": LATTICE,
        "positions": [[0.0, 0.0, 0.0]],
        "bond_tensors": [
            {"source": 0, "target": 0, "R": list(displacement),
             "exchange_matrix": np.asarray(matrix, dtype=float).tolist()}
            for _name, displacement, matrix in star.values()
        ],
        "onsite_terms": [],
    }
    reshaped = reshape_cpn_model_to_magnetic_supercell(structural, RESHAPE)

    assert len(reshaped["positions"]) == 4
    assert len(reshaped["bond_tensors"]) == 88

    terms = [
        {
            "source": int(bond["source"]),
            "target": int(bond["target"]),
            "translation": [int(value) for value in bond["R"]],
            "matrix_shape": [9, 9],
            "pair_matrix": _serialised(_pair_matrix(bond["exchange_matrix"])),
        }
        for bond in reshaped["bond_tensors"]
    ]
    normalised = normalize_cpn_pair_model(
        _payload(terms, reshaped["positions"], reshaped["lattice_vectors"]))
    operations = normalised["symmetry"]["operations"]

    assert normalised["symmetry_synthesis"]["mode"] == "derived-from-lattice"
    assert len(operations) == 8
    # Four coset translations of the chemical lattice, each with and without
    # inversion; the anisotropic exchange leaves no rotation behind.
    for operation in operations:
        rotation = np.asarray(operation["rotation"], dtype=int)
        assert np.allclose(np.abs(rotation), np.eye(3, dtype=int))
    translations = {tuple(round(float(value), 6) for value in operation["translation"])
                    for operation in operations}
    assert translations == {(0.0, 0.0, 0.0), (0.0, 0.25, 0.75),
                            (0.0, 0.5, 0.5), (0.0, 0.75, 0.25)}
    assert _gate(normalised)["status"] == "ok"
