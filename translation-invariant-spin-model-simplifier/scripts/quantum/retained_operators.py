"""Complete finite-cluster local operators, independent of the solver method.

No exponential Hilbert allocation or ED dimension limit is used here. Operator
matrices retain the supplied tensor-factor order, including reversed bonds.
"""
from dataclasses import dataclass
import itertools
import math

import numpy as np

from common.canonical_hamiltonian import pair_coefficient_representation
from common.accurate_sums import matrix_fsum
from research.contracts import restore_complex


def integer(value, name, minimum=0):
    try:
        parsed = int(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("%s must be an integer >= %d" % (name, minimum)) from exc
    if isinstance(value, bool) or parsed != value or parsed < minimum:
        raise ValueError("%s must be an integer >= %d" % (name, minimum))
    return parsed


def positive(value, name):
    if isinstance(value, bool):
        raise ValueError("%s must be positive and finite" % name)
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("%s must be positive and finite" % name)
    return value


def retained_layout(model, shape):
    if model.get("schema_version") != "canonical-hamiltonian/v1":
        raise ValueError("retained-local solvers require a validated canonical Hamiltonian")
    spaces = model.get("local_hilbert", {}).get("classical_spaces", {})
    if not spaces or any(s.get("kind") != "complex_projective_space" for s in spaces.values()):
        raise ValueError("retained-local solvers require retained local Hilbert spaces")
    dimensions = {integer(s.get("dimension"), "local dimension", 2) for s in spaces.values()}
    if len(dimensions) != 1:
        raise ValueError("retained-local solvers require one common local dimension")
    if not isinstance(shape, (list, tuple)) or len(shape) != 3:
        raise ValueError("quantum_cluster: supply supercell_shape as three positive integers")
    shape = tuple(integer(n, "supercell_shape entry", 1) for n in shape)
    basis_count = len(model.get("lattice_structure", {}).get("basis_sites", []))
    if not basis_count:
        raise ValueError("retained-local solvers require explicit basis sites")
    return dimensions.pop(), shape, basis_count, math.prod(shape) * basis_count


@dataclass
class RetainedOperators:
    local_dimension: int
    shape: tuple
    basis_count: int
    site_count: int
    terms: list
    term_mapping: list
    onsite_term_count: int
    pair_term_count: int
    estimated_operator_bytes: int


def compile_retained_operators(model, shape, *, boundary="periodic", max_memory_mb=512):
    d, shape, basis_count, site_count = retained_layout(model, shape)
    if boundary not in {"periodic", "open"}:
        raise ValueError("retained-local boundary unsupported: must be periodic or open")
    memory = positive(max_memory_mb, "max_memory_mb") * 1024 ** 2
    cell_count = math.prod(shape)
    estimated = 512 * site_count + 256 * cell_count * len(model.get("terms", []))
    if estimated > memory:
        raise ValueError("retained-local operator workspace exceeds max_memory_mb before allocation")
    local_terms, mapping = {}, []
    onsite_count = pair_count = 0
    for term in model.get("terms", []):
        family, cluster = term.get("operator_family"), term.get("cluster", [])
        ref = term.get("term_ref", "unnamed term")
        arity = {"local_operator_matrix": 1, "pair_matrix": 2}.get(family)
        if arity is None or len(cluster) != arity or term.get("arity") != arity:
            raise ValueError("solver-capability-mismatch: unsupported complete-model term " + ref)
        if family == "pair_matrix" and pair_coefficient_representation(term, model) != "full_pair_operator":
            raise ValueError("retained-local solvers require full pair operators, not operator-coefficient tensors")
        estimated += 16 * (d ** arity) ** 2
        if estimated > memory:
            raise ValueError("retained-local operator workspace exceeds max_memory_mb before allocation")
        matrix = np.asarray(restore_complex(term["coefficient"]), dtype=complex)
        if matrix.shape != (d ** arity, d ** arity) or not np.all(np.isfinite(matrix)):
            raise ValueError("invalid full operator matrix: " + ref)
        if np.max(np.abs(matrix - matrix.conj().T)) > 1e-10:
            raise ValueError("non-Hermitian full operator matrix: " + ref)
        members = []
        for member in cluster:
            site = integer(member.get("site"), "operator site")
            translation = member.get("translation")
            if site >= basis_count or not isinstance(translation, (list, tuple)) or len(translation) != 3:
                raise ValueError("operator site/translation outside declared structure: " + ref)
            shifts = []
            for x in translation:
                if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or int(x) != x:
                    raise ValueError("operator translation must contain integers: " + ref)
                shifts.append(int(x))
            members.append((site, tuple(shifts)))
        if boundary == "periodic" and arity == 2 and members[0][0] == members[1][0] and all(
                (a - b) % length == 0 for a, b, length in zip(members[0][1], members[1][1], shape)):
            raise ValueError("quantum periodic images collapse onto one site; enlarge the supercell")
        support = tuple(members)
        if support in local_terms:
            estimated += matrix.nbytes
            if estimated > memory:
                raise ValueError("retained-local operator workspace exceeds max_memory_mb before allocation")
            local_terms[support].append(matrix)
        else:
            local_terms[support] = [matrix]
        mapping.append({"term_ref": ref, "operator_family": family, "instances": cell_count})
        onsite_count += arity == 1
        pair_count += arity == 2
    # Preserve weak represented terms behind cancelling strong terms. Charge
    # certification downstream must see the complete supplied Hamiltonian.
    local_terms={support:(matrices[0] if len(matrices)==1 else matrix_fsum(matrices))
                 for support,matrices in local_terms.items()}
    expanded = []
    for cell in itertools.product(*(range(n) for n in shape)):
        for members, matrix in local_terms.items():
            sites = []
            outside = False
            for site, shift in members:
                raw_coords = tuple(c + t for c, t in zip(cell, shift))
                if boundary == "open":
                    if any(v < 0 or v >= length for v, length in zip(raw_coords, shape)):
                        outside = True
                        break
                    x, y, z = raw_coords
                else:
                    x, y, z = (v % length for v, length in zip(raw_coords, shape))
                sites.append(((x * shape[1] + y) * shape[2] + z) * basis_count + site)
            if not outside:
                expanded.append((tuple(sites), matrix))
    return RetainedOperators(d, shape, basis_count, site_count, expanded, mapping,
                             onsite_count, pair_count, estimated)


def pack_matrix(matrix):
    matrix = np.asarray(matrix, dtype=complex)
    return {"real": matrix.real.tolist(), "imag": matrix.imag.tolist()}


def unpack_matrix(record):
    return np.asarray(record["real"]) + 1j * np.asarray(record["imag"])
