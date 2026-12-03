#!/usr/bin/env python3
"""Lower a canonical ``cpn_pair_model`` payload into ``lattice-term-contract/v1``.

``dft2model`` exports the canonical model; the classical / spin-wave CLI
(``cli.solve_pseudospin_orbital_pipeline``) consumes the lattice-term
contract form.  This adapter is the downstream-owned handoff: it keeps the
pair matrices exactly as exported, declares only the identity symmetry
operation (no symmetry is claimed that dft2model did not verify), and
carries the record of the dropped scalar onsite shift in provenance.

Physical observables are *not* copied: the canonical model already holds
them and the observable-aware solvers read them from there.
"""

import numpy as np


def _entry(value):
    if isinstance(value, dict):
        if value.get("kind") == "complex":
            return complex(value["re"], value["im"])
        return complex(value.get("real", value.get("re", 0.0)),
                       value.get("imag", value.get("im", 0.0)))
    return complex(value)


def _dense(matrix):
    return np.array([[_entry(v) for v in row] for row in matrix])


def _serialize_pair(matrix):
    """Classical builders expect explicit real/imag components per element."""
    rows = []
    for row in matrix:
        out = []
        for value in row:
            if isinstance(value, dict):
                if value.get("kind") == "complex":
                    out.append({"real": float(value["re"]), "imag": float(value["im"])})
                else:
                    out.append({"real": float(value.get("real", 0.0)),
                                "imag": float(value.get("imag", 0.0))})
            else:
                number = complex(value)
                out.append({"real": number.real, "imag": number.imag})
        rows.append(out)
    return rows


def _canonical_bond_terms(payload, dimension):
    return [{"source": int(term.get("source", 0)),
             "target": int(term.get("target", 0)),
             "translation": [int(x) for x in term["translation"]],
             "matrix_shape": list(term.get("matrix_shape") or [dimension, dimension]),
             "pair_matrix": _serialize_pair(term["pair_matrix"])}
            for term in payload.get("bond_terms") or []]


def lower_cpn_pair_model(payload):
    d = int(payload["local_dimension"])
    structure = payload.get("structure") or {}
    operations = [{"operation_ref": "symop:e",
                   "rotation": np.eye(3, dtype=int).tolist(),
                   "translation": [0, 0, 0]}]
    actions = {"symop:e": {"matrix": np.eye(d * d).tolist()}}
    bond_terms = []
    for index, term in enumerate(payload["bond_terms"]):
        bond_terms.append({
            "term_ref": f"term:bond_{index}",
            "cluster": [
                {"site": int(term.get("source", 0)), "translation": [0, 0, 0]},
                {"site": int(term.get("target", 0)),
                 "translation": [int(x) for x in term["translation"]]},
            ],
            "operator_basis_ref": "operator-basis:retained",
            "operator_channel": "pair_matrix",
            "payload": {"kind": "pair_matrix", "matrix": term["pair_matrix"]},
            "attach_to": {"kind": "explicit_cluster", "orientation": "explicit"},
            "provenance": {"entry_refs": [f"dft2mott-model:bond_{index}"]},
        })
    onsite_shift = 0.0
    for term in payload.get("onsite_terms") or []:
        matrix = _dense(term["payload"]["matrix"])
        mean = np.trace(matrix) / d
        if np.max(abs(matrix - mean * np.eye(d))) > 1e-9:
            raise SystemExit("non-scalar onsite term cannot use this route")
        onsite_shift += float(np.real(mean))
    provenance = dict(payload.get("provenance") or {})
    provenance["dropped_constant_onsite_shift_meV_per_site"] = onsite_shift
    provenance["upstream_schema"] = payload.get("schema_version")
    return {
        "schema_version": "lattice-term-contract/v1",
        "model_bond_label": "cpn_pair_model",
        "classical_bond_label": "cpn",
        "local_dimension": d,
        "local_basis_labels": payload.get("local_basis_labels")
        or [f"state:{i}" for i in range(d)],
        "basis_semantics": {
            "local_space": "pseudospin_orbital",
            "local_space_mode": "generic-multiplet",
        },
        "basis_order": "retained_state_index",
        "pair_basis_order": "site_i_major_site_j_minor",
        "pair_operator_convention": dict(payload.get("pair_operator_convention") or {}),
        "operator_dictionary": {
            "local_basis_kind": "generic_multiplet",
            "local_operator_basis": {
                "matrix_construction": "local_generator_basis",
                "operator_basis_labels": [f"gen_{i}" for i in range(d * d)],
                "generator_basis": "Hermitian orthonormal basis on the retained local multiplet",
            },
        },
        "inferred": {"local_dimension": d, "two_site_dimension": d * d,
                     "site_count_assumption": 2, "multiplet_dimension": d},
        "structure": structure,
        "local_hilbert": {
            "operator_bases": {
                "operator-basis:retained": {
                    "kind": "dense_local_matrix_units",
                    "dimension": d,
                    "symmetry_actions": actions,
                },
            },
            "classical_spaces": {
                "classical-space:retained": {
                    "kind": "complex_projective_space",
                    "dimension": d,
                },
            },
        },
        "lattice_structure": {
            "lattice_vectors": structure.get("lattice_vectors"),
            "basis_sites": [{"site_ref": "site:0",
                             "position": (structure.get("positions")
                                          or [[0, 0, 0]])[0]}],
            "bond_orbits": [],
        },
        "symmetry": {"operations": operations, "unresolved": []},
        "term_attachments": {
            "site_terms": [],
            "bond_terms": bond_terms,
            "higher_body_terms": [],
            "term_sets": [],
        },
        "solver_request": {"task": "classical_ground_state"},
        "parameters": {},
        "provenance": provenance,
        # The classical/local-ray builders realize cpn bond terms verbatim when
        # the payload carries them and the model label says cpn_pair_model.
        "bond_terms": _canonical_bond_terms(payload, d),
    }
