"""Experimental-facing scattering helpers.

Inelastic neutron scattering sees the component of the magnetic moment
transverse to the momentum transfer,

    S_perp(q, w) = sum_{a,b} (delta_ab - qhat_a qhat_b) S^{ab}(q, w),

with qhat = q / |q| (Cartesian; the reciprocal-lattice conversion is handled
here).  Two response paths are supported:

* ``finite_temperature_response`` computes one diagonal component S^{aa} at a
  time; combining those spectra is exact only if the response is diagonal in
  spin space (``transverse_spectrum``, the historical behaviour);
* ``finite_temperature_tensor_response`` returns the full tensor including the
  off-diagonal cross terms S^{ab} (a != b).  ``contract_transverse_tensor``
  performs the exact contraction S_perp = Tr((1 - qhat qhat^T) S^{ab}); this is
  the path used by ``finite_temperature_ins(..., include_cross_terms=True)``.

The diagonal entries are real and non-negative; the off-diagonal entries are
complex conjugates of each other, so their symmetric contraction with the real
projector is real (and non-negative for the exact, unbroadened spectrum).
"""

import csv
import json

import numpy as np

SPIN_AXES = ("x", "y", "z")


def reciprocal_basis(lattice_vectors):
    """Rows of the reciprocal basis for real-space lattice vectors (rows).

    ``b_i`` satisfies ``a_i . b_j = 2 pi delta_ij``.  The momentum arguments of
    the response modules are fractional reciprocal coordinates, so the INS
    polarisation factor must convert them to Cartesian before normalising --
    only for an orthogonal lattice does the naive direction coincide.
    """
    lattice = np.asarray(lattice_vectors, dtype=float)
    if lattice.shape != (3, 3) or not np.isfinite(lattice).all():
        raise ValueError("lattice_vectors must be a finite 3x3 matrix")
    return 2.0 * np.pi * np.linalg.inv(lattice).T


def unit_wavevector(q, reciprocal_lattice=None):
    values = np.asarray(q, dtype=float)
    if reciprocal_lattice is not None:
        reciprocal = np.asarray(reciprocal_lattice, dtype=float)
        if reciprocal.shape != (3, 3) or not np.isfinite(reciprocal).all():
            raise ValueError("reciprocal_lattice must be a finite 3x3 matrix")
        # rows of ``reciprocal`` are the reciprocal basis vectors
        values = reciprocal.T @ values
    norm = float(np.linalg.norm(values))
    if norm == 0.0:
        raise ValueError("the INS polarisation factor is undefined at q = 0")
    return values / norm


def transverse_projector(q, reciprocal_lattice=None):
    """delta_ab - qhat_a qhat_b for the three spin axes (Cartesian qhat)."""
    qhat = unit_wavevector(q, reciprocal_lattice)
    return np.eye(3) - np.outer(qhat, qhat)


def _tensor_keys(spectra):
    """Return the (a, b) index pairs when ``spectra`` is a component tensor."""
    pairs = []
    for key in spectra:
        text = str(key)
        if len(text) == 2 and text[0] in SPIN_AXES and text[1] in SPIN_AXES:
            pairs.append((text[0], text[1]))
        else:
            return None
    return pairs


def contract_transverse_tensor(tensor, q, reciprocal_lattice=None):
    """S_perp(q, w) = Tr((1 - qhat qhat^T) S^{ab}(q, w)) from the full tensor.

    ``tensor`` maps two-letter component pairs ("xx", "xy", ...) to complex or
    real arrays over the frequency grid.  Missing pairs are treated as zero.
    Returns a real array: the imaginary parts of S^{ab} and S^{ba} cancel in the
    symmetric contraction and are dropped after an exactness check.
    """
    projector = transverse_projector(q, reciprocal_lattice)
    pairs = _tensor_keys(tensor)
    if pairs is None:
        raise ValueError("tensor keys must be two-letter spin component pairs")
    first = np.asarray(tensor[pairs[0][0] + pairs[0][1]])
    total = np.zeros(first.shape, dtype=complex)
    for first_component, second_component in pairs:
        values = np.asarray(tensor[first_component + second_component], dtype=complex)
        if values.shape != total.shape:
            raise ValueError("all tensor components must share one frequency grid")
        index_a = SPIN_AXES.index(first_component)
        index_b = SPIN_AXES.index(second_component)
        total = total + projector[index_a, index_b] * values
    residual = float(np.max(np.abs(total.imag))) if total.size else 0.0
    scale = float(np.max(np.abs(total.real))) if total.size else 1.0
    if residual > 1e-8 * max(scale, 1e-30):
        raise ValueError("tensor contraction is not real: S^{ab} and S^{ba} are "
                         "inconsistent (imaginary residual %.3e)" % residual)
    return total.real


def transverse_spectrum(spectra, q, components=SPIN_AXES, reciprocal_lattice=None):
    """S_perp(q, w) from component spectra.

    ``spectra`` either maps a component name ("x"/"y"/"z") to an array over the
    frequency grid (diagonal approximation: ``sum_a (1 - qhat_a^2) S^{aa}``), or
    maps two-letter pairs ("xx"/"xy"/...) to the full tensor, in which case the
    exact contraction ``Tr((1 - qhat qhat^T) S)`` including the off-diagonal
    cross terms is used.
    """
    if _tensor_keys(spectra) is not None:
        return contract_transverse_tensor(spectra, q, reciprocal_lattice)
    projector = transverse_projector(q, reciprocal_lattice)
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


def _observable_components(model, observable_id):
    """Components exposed by the model's physical observable."""
    operators = ((model or {}).get("physical_observables") or {}).get("operators") or []
    for operator in operators:
        if observable_id is None or operator.get("observable_id") == observable_id:
            components = operator.get("components") or []
            return [str(component) for component in components]
    return []


def finite_temperature_ins(model, request, components=None, on_zero_q="raise",
                           reciprocal_lattice=None, include_cross_terms=False):
    """INS transverse structure factor from the finite-temperature Lehmann module.

    With ``include_cross_terms=False`` (default) it runs
    ``finite_temperature_response`` once per spin component and combines the
    diagonal spectra with ``S_perp = sum_a (1 - qhat_a^2) S^{aa}``, which is
    exact only when the response is diagonal in spin space.  With
    ``include_cross_terms=True`` it runs ``finite_temperature_tensor_response``
    once and contracts the full tensor ``S^{ab}`` (off-diagonal cross terms
    included); the payload then also reports the diagonal-only value and the
    cross-term contribution for diagnostics.  At ``q = 0`` the polarisation
    factor is undefined, so the default is to raise; ``on_zero_q="mean"``
    returns the unweighted mean of the diagonal components (diagnostics only).
    """
    from quantum.finite_temperature_response import (finite_temperature_response,
                                                     finite_temperature_tensor_response)

    settings = dict(request)
    observable_id = settings.get("observable_id")
    if reciprocal_lattice is None:
        lattice = ((model or {}).get("lattice_structure") or {}).get("lattice_vectors")
        reciprocal_lattice = reciprocal_basis(lattice) if lattice else None
    available = _observable_components(model, observable_id)
    if components is None:
        chosen = [component for component in available if component in SPIN_AXES]
    else:
        chosen = [component for component in components if component in available]
    if not chosen:
        raise ValueError(
            "the model exposes no matching spin components (available: %s)" % (available,))

    if include_cross_terms:
        tensor_request = dict(settings)
        tensor_request["components"] = chosen
        tensor = finite_temperature_tensor_response(model, tensor_request)
        grid = np.asarray(settings["frequency_grid"], dtype=float)
        q_points = []
        for q_index, q in enumerate(settings["momenta"]):
            rows = []
            for t_index, temperature in enumerate(settings["temperatures"]):
                spectra = {key: np.asarray(values, dtype=complex) for key, values in
                           tensor["q_points"][q_index]["temperatures"][t_index]["tensor"].items()}
                # Diagonal-only approximation keeps the same transverse
                # projector weights but drops the a != b cross terms.
                projector = transverse_projector(q, reciprocal_lattice)
                diagonal_only = sum(
                    projector[SPIN_AXES.index(component), SPIN_AXES.index(component)]
                    * np.asarray(spectra[component + component]).real
                    for component in chosen)
                if float(np.linalg.norm(q)) == 0.0:
                    if on_zero_q == "raise":
                        raise ValueError("the INS polarisation factor is undefined at q = 0")
                    projected = diagonal_only / max(len(chosen), 1)
                    cross = np.zeros_like(projected)
                else:
                    projected = contract_transverse_tensor(spectra, q,
                                                           reciprocal_lattice=reciprocal_lattice)
                    cross = projected - diagonal_only
                rows.append({
                    "temperature": temperature,
                    "components": {component: spectra[component + component].real.tolist()
                                   for component in chosen},
                    "s_perp": projected.tolist(),
                    "s_perp_diagonal_only": diagonal_only.tolist(),
                    "cross_terms": cross.tolist(),
                    "peak_mev": float(grid[int(np.argmax(projected))]),
                    "maximum": float(np.max(projected)),
                    "integrated": float(np.trapezoid(projected, grid)) if hasattr(np, "trapezoid")
                    else float(np.sum(projected) * (grid[1] - grid[0])),
                })
            q_points.append({"q": list(q), "temperatures": rows})
        return {"observable_id": observable_id, "components": chosen,
                "frequency_grid": grid.tolist(), "q_points": q_points,
                "includes_cross_terms": True,
                "reciprocal_lattice": (np.asarray(reciprocal_lattice).tolist()
                                       if reciprocal_lattice is not None else None)}

    per_component = {}
    for component in chosen:
        component_request = dict(settings)
        component_request["component"] = component
        per_component[component] = finite_temperature_response(model, component_request)

    grid = np.asarray(settings["frequency_grid"], dtype=float)
    momenta = settings["momenta"]
    temperatures = settings["temperatures"]
    q_points = []
    for q_index, q in enumerate(momenta):
        rows = []
        for t_index, temperature in enumerate(temperatures):
            spectra = {
                component: np.asarray(
                    per_component[component]["q_points"][q_index]["temperatures"][t_index]["spectrum"],
                    dtype=float)
                for component in chosen
            }
            if float(np.linalg.norm(q)) == 0.0:
                if on_zero_q == "raise":
                    raise ValueError("the INS polarisation factor is undefined at q = 0")
                projected = np.mean(np.stack([spectra[component] for component in chosen]), axis=0)
            else:
                projected = transverse_spectrum(spectra, q,
                                                reciprocal_lattice=reciprocal_lattice)
            rows.append({
                "temperature": temperature,
                "components": {component: spectra[component].tolist() for component in chosen},
                "s_perp": projected.tolist(),
                "peak_mev": float(grid[int(np.argmax(projected))]),
                "maximum": float(np.max(projected)),
                "integrated": float(np.trapezoid(projected, grid)) if hasattr(np, "trapezoid")
                else float(np.sum(projected) * (grid[1] - grid[0])),
            })
        q_points.append({"q": list(q), "temperatures": rows})
    return {"observable_id": observable_id, "components": chosen,
            "frequency_grid": grid.tolist(), "q_points": q_points,
            "reciprocal_lattice": (np.asarray(reciprocal_lattice).tolist()
                                   if reciprocal_lattice is not None else None)}


def write_ins_json(path, payload):
    """Write a finite_temperature_ins payload for later plotting."""
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
    return path
