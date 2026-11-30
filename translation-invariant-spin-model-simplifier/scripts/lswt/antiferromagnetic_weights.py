"""Stage G5a-AFM: transverse spectral weights for the two-sublattice antiferromagnet.

The antiferromagnetic chain has one magnon branch with two degenerate
polarisations, and the transverse channel is the only one that carries a
single-magnon pole at this order: the ordered moment is saturated to leading
order, so ``S^{zz}`` keeps only the elastic peak and the two-magnon continuum.

Two things make this the right second acceptance case after the ferromagnet.

First, the weight is not a free parameter either. Summed over the degenerate
branch it has to reproduce the equal-time structure factor

    S^{xx}(q) = S [1 + <n_A(q)> + <n_B(q)> + 2 Re<P(q)> cos(q/2)],

which is computed here from the same Bogoliubov vacuum but through a different
contraction, so the comparison tests the normalisation rather than restating it.

Second, the answer is a clean law: the weight goes as ``S / omega_q``. That is
the known infrared behaviour of the transverse channel in the ordered phase --
the Goldstone mode's Bogoliubov coefficients grow as ``1/sqrt(omega)`` -- and it
is why the *q-summed* rule cannot converge in one dimension even though the
per-q rule holds exactly. The per-q rule is what this module certifies.

The weights are reported per q as the total over the degenerate branch, because
the split between the two polarisations is a gauge choice: any unitary rotation
inside the degenerate eigenspace leaves the total invariant and changes the
individual weights. ``normalization`` says so.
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
        [[0.0, amplitude * gamma], [amplitude * gamma, 0.0]], dtype=complex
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


def transverse_weight(q, exchange, spin):
    """Total ``S^{xx}`` weight over the degenerate branch at ``q``.

    The operator is ``S^x_q = sqrt(S/2) [(a_-q + a^+_q) + e^{iq/2}(b_-q + b^+_q)]``
    in the combined ``q (+) -q`` space, whose metric is ``sigma3 (+) sigma3``.
    ``b_-q`` and ``b^+_q`` belong to the ``q`` sector, so they sit at components
    1 and 3, not next to the ``a`` operators.
    """
    left = _bdg_block(q, exchange, spin)
    right = _bdg_block(-q, exchange, spin)
    zero = numpy.zeros_like(left)
    combined = numpy.block([[left, zero], [zero, right]])
    coefficients = numpy.zeros(8, dtype=complex)
    coefficients[4] = 1.0
    coefficients[6] = 1.0
    coefficients[1] = numpy.exp(1j * float(q) / 2.0)
    coefficients[3] = numpy.exp(1j * float(q) / 2.0)
    coefficients *= math.sqrt(float(spin) / 2.0)
    total = 0.0
    for mode in _positive_modes(_SIGMA3_COMBINED @ combined, _SIGMA3_COMBINED):
        total += abs(coefficients.conjugate() @ mode) ** 2
    return float(total)


def transverse_static(q, exchange, spin):
    """Equal-time ``S^{xx}(q)`` from real-space contractions.

    Assembled from ``<a^+ a>``, ``<b^+ b>`` and ``<a b>`` in the sector basis and
    Fourier transformed, which is a different contraction from the spectral sum
    and therefore a real check of the normalisation. The anomalous ``<a a>`` and
    ``<b b>`` terms vanish because the pairing is between different sublattices.
    """
    occupation_a = occupation_b = 0.0
    pairing = 0.0
    for mode in _positive_modes(_dynamical_matrix(q, exchange, spin), _SIGMA3_SECTOR):
        conjugate = _SIGMA1 @ mode.conjugate()
        occupation_a += abs(mode[2]) ** 2
        occupation_b += abs(mode[3]) ** 2
        pairing += conjugate[0] * numpy.conjugate(conjugate[1])
    return float(
        float(spin)
        * (
            1.0
            + occupation_a
            + occupation_b
            + 2.0 * pairing.real * math.cos(float(q) / 2.0)
        )
    )


def antiferromagnetic_chain_spectral_weights(
    spin, exchange, q_grid, polarization="x", tolerance=1e-9
):
    """Return an ``observables.dynamic.spectral_weights`` block for the AFM chain.

    ``q_grid`` must avoid the Goldstone point: at ``q = 0`` the transverse weight
    diverges as ``S / omega_q`` and no finite number is the right answer, so the
    block reports ``unsupported`` and names the offending ``q`` instead of
    truncating it.
    """
    spin = float(spin)
    exchange = float(exchange)
    if spin <= 0.0 or exchange == 0.0:
        raise ValueError("the antiferromagnetic chain needs spin > 0 and exchange != 0")
    q_values = [float(q) for q in q_grid]
    energies = [dispersion(q, exchange, spin) for q in q_values]
    for q, values in zip(q_values, energies):
        if not values or min(values) <= tolerance:
            return {
                "status": "unsupported",
                "reason": (
                    "the transverse weight diverges at the Goldstone point "
                    "(q = %.6f, omega = 0); LSWT has no finite value there" % q
                ),
                "polarization": str(polarization),
                "broadening": {"kind": "none"},
                "normalization": "total_over_degenerate_branch",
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
            "S^{xx}(q, omega) = (S / omega_q) delta(omega - omega_q), "
            "omega_q = 2 J S |sin(q/2)|, two-sublattice antiferromagnetic chain"
        ),
        "polarization": str(polarization),
        "broadening": {"kind": "none"},
        "normalization": "total_over_degenerate_branch",
        "q_points": q_points,
        "sum_rule": {
            "kind": "static_structure_factor",
            "values": static_values,
        },
    }
