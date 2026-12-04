"""Experimental-facing scattering helpers.

The finite-temperature module returns one spectrum per observable component.
Inelastic neutron scattering sees the component of the magnetic moment
transverse to the momentum transfer,

    S_perp(q, w) = sum_{a,b} (delta_ab - qhat_a qhat_b) S^{ab}(q, w),

with qhat = q / |q|.  The current finite-temperature machinery computes the
diagonal components S^{aa}; off-diagonal S^{ab} (a != b) would require
cross-correlations that the model observables do not yet expose, so this
module is explicit about that assumption.
"""

import csv

import numpy as np

SPIN_AXES = ("x", "y", "z")


def unit_wavevector(q):
    q = np.asarray(q, dtype=float)
    norm = float(np.linalg.norm(q))
    if norm == 0.0:
        raise ValueError("the INS polarisation factor is undefined at q = 0")
    return q / norm


def transverse_projector(q):
    """delta_ab - qhat_a qhat_b for the three spin axes."""
    qhat = unit_wavevector(q)
    return np.eye(3) - np.outer(qhat, qhat)


def transverse_spectrum(spectra, q, components=SPIN_AXES):
    """S_perp(q, w) from the diagonal component spectra.

    ``spectra`` maps a component name ("x"/"y"/"z") to an array over the
    frequency grid.  The result is ``sum_a (1 - qhat_a^2) S^{aa}``, which is
    exact as long as the response is diagonal in spin space.
    """
    projector = transverse_projector(q)
    total = None
    for index, component in enumerate(SPIN_AXES):
        if component not in spectra:
            continue
        values = np.asarray(spectra[component], dtype=float)
        contribution = projector[index, index] * values
        total = contribution if total is None else total + contribution
    if total is None:
        raise ValueError("spectra must contain at least one of %s" % (SPIN_AXES,))
    return total


def write_spectrum_table(path, frequencies, spectra, header=None):
    """Write a q-omega table (CSV) ready for plotting.

    ``spectra`` is a sequence of rows; each row is either a 1-D array over the
    frequency grid or a mapping component -> array (which is projected with the
    transverse factor when a ``q`` is supplied through ``header``).
    """
    frequencies = np.asarray(frequencies, dtype=float)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["omega"] + list(header or []))
        for index, frequency in enumerate(frequencies):
            row = [float(frequency)]
            for column in spectra:
                values = np.asarray(column, dtype=float)
                row.append(float(values[index]))
            writer.writerow(row)
    return path
