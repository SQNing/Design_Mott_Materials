"""Standalone AFM-chain validation helper (not product model dispatch).

q is the two-site magnetic-cell phase in radians; physical primitive momentum
is q/2. Weights are per site for one transverse spin component. The uniform
and staggered momenta share a dispersion but have different form factors.
"""
import math

import numpy

_SIGMA3_SECTOR = numpy.diag([1.0, 1.0, -1.0, -1.0]).astype(complex)
_SIGMA3_COMBINED = numpy.diag([1.0, 1.0, -1.0, -1.0] * 2).astype(complex)
_SIGMA1 = numpy.array(
    [[0, 0, 1, 0], [0, 0, 0, 1], [1, 0, 0, 0], [0, 1, 0, 0]], dtype=complex
)
_DEGENERACY_TOLERANCE = 1e-7
_NORM_TOLERANCE = 1e-8
_EIGENVALUE_TOLERANCE = 1e-9


def _bdg_block(q, exchange, spin):
    """BdG Hamiltonian for one sector, basis ``(a_q, b_-q, a^+_-q, b^+_q)``.

    ``H = A (a^+ a + b^+ b) + B (a b + a^+ b^+)`` with ``A = 2 J S`` and
    ``B = 2 J S gamma_q``, ``gamma_q = (1 + e^{-iq}) / 2`` for the chain.
    """
    gamma = 0.5 * (1.0 + numpy.exp(-1j * float(q)))
    amplitude = 2.0 * float(exchange) * float(spin)
    normal = numpy.array(
        [[amplitude, 0.0], [0.0, amplitude]], dtype=complex
    )
    pair = numpy.array(
        [[0.0, amplitude * gamma], [amplitude * gamma.conjugate(), 0.0]], dtype=complex
    )
    hamiltonian = numpy.block(
        [[normal, pair], [pair.conjugate().T, normal.T]]
    )
    return 0.5 * (hamiltonian + hamiltonian.conjugate().T)


def _dynamical_matrix(q, exchange, spin):
    return _SIGMA3_SECTOR @ _bdg_block(q, exchange, spin)


def _positive_modes(matrix, metric):
    """Return a sigma3-orthonormal basis of the positive-norm eigenspace.

    ``numpy.linalg.eig`` returns an arbitrary, unnormalised basis inside a
    degenerate eigenspace, and the antiferromagnet has a two-fold degenerate
    ``+omega`` space at every q (the two transverse polarisations). Grouping by
    eigenvalue and diagonalising the Gram matrix ``V^+ sigma3 V`` inside each
    group turns that into a basis whose vectors have norm exactly one. Without
    it the weights are not even reproducible.
    """
    values, vectors = numpy.linalg.eig(matrix)
    groups = []
    for index in range(len(values)):
        for group in groups:
            if abs(values[index] - values[group[0]]) < _DEGENERACY_TOLERANCE:
                group.append(index)
                break
        else:
            groups.append([index])
    modes = []
    for group in groups:
        if values[group[0]].real <= _EIGENVALUE_TOLERANCE:
            continue
        basis = vectors[:, group]
        gram = basis.conjugate().T @ metric @ basis
        norms, rotation = numpy.linalg.eigh(gram)
        basis = basis @ rotation
        for column, norm in enumerate(norms):
            if norm > _NORM_TOLERANCE:
                modes.append(basis[:, column] / math.sqrt(float(norm)))
    return modes


def dispersion(q, exchange, spin):
    """Return the magnon energies at ``q``, ascending."""
    values = numpy.linalg.eigvals(_dynamical_matrix(q, exchange, spin))
    energies = sorted(
        float(value.real)
        for value in values
        if abs(float(value.imag)) <= _EIGENVALUE_TOLERANCE
        and float(value.real) > _EIGENVALUE_TOLERANCE
    )
    return energies


def _vertex(q, spin):
    return numpy.tile([1., numpy.exp(-.5j * float(q))], 2) * math.sqrt(float(spin) / 4.)


def transverse_weight(q, exchange, spin):
    """Sum normalized one-boson amplitudes at physical momentum q/2."""
    from lswt.general_spectral_weights import bosonic_modes
    _, modes, _ = bosonic_modes(_bdg_block(-q, exchange, spin))
    negative = _SIGMA1 @ modes.conjugate()
    return float(numpy.linalg.norm(_vertex(q, spin) @ negative) ** 2)


def transverse_static(q, exchange, spin):
    """Independent matrix-function evaluation of the linear-channel vacuum."""
    from lswt.general_spectral_weights import vacuum_creation_covariance
    c = _vertex(q, spin)
    return float((c @ vacuum_creation_covariance(_bdg_block(q, exchange, spin)) @ c.conjugate()).real)


def antiferromagnetic_chain_spectral_weights(
    spin, exchange, q_grid, polarization="x", tolerance=1e-9
):
    """Finite normalized vacuum away from paired singular Goldstone points."""
    spin = float(spin)
    exchange = float(exchange)
    if not math.isfinite(spin) or not math.isfinite(exchange) or spin <= 0.0 or exchange <= 0.0:
        raise ValueError("the antiferromagnetic chain needs spin > 0 and exchange > 0")
    if polarization not in {"x", "y"}:
        raise ValueError("AFM helper supports transverse x/y components only")
    q_values = [float(q) for q in q_grid]
    energies = [dispersion(q, exchange, spin) for q in q_values]
    for q, values in zip(q_values, energies):
        if not values or min(values) <= tolerance:
            return {
                "status": "unsupported",
                "reason": (
                    "the paired harmonic vacuum is singular at the Goldstone point "
                    "(q = %.6f, omega = 0); use a nonsingular q" % q
                ),
                "polarization": str(polarization),
                "broadening": {"kind": "none"},
                "normalization": "per_site_total_over_degenerate_branch",
            }
    q_points = []
    static_values = []
    for q, values in zip(q_values, energies):
        omega = min(values)
        q_points.append(
            {
                "q": [q, 0.0, 0.0],
                "bands": [
                    {"omega": float(omega), "weight": transverse_weight(q, exchange, spin)}
                ],
            }
        )
        static_values.append(transverse_static(q, exchange, spin))
    return {
        "status": "ok",
        "definition": (
            "S^{xx}(q, omega) = (S/2)*(1-cos(q/2))/abs(sin(q/2))*delta(omega-omega_q), "
            "omega_q = 2 J S |sin(q/2)|, two-sublattice antiferromagnetic chain"
        ),
        "polarization": str(polarization),
        "broadening": {"kind": "none"},
        "normalization": "per_site_total_over_degenerate_branch",
        "q_points": q_points,
        "sum_rule": {
            "kind": "static_structure_factor",
            "values": static_values,
        },
    }
