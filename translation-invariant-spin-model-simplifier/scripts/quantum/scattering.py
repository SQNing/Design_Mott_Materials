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
import json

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


def _observable_components(model, observable_id):
    """Components exposed by the model's physical observable."""
    operators = ((model or {}).get("physical_observables") or {}).get("operators") or []
    for operator in operators:
        if observable_id is None or operator.get("observable_id") == observable_id:
            components = operator.get("components") or []
            return [str(component) for component in components]
    return []


def finite_temperature_ins(model, request, components=None, on_zero_q="raise"):
    """INS transverse structure factor from the finite-temperature Lehmann module.

    Runs ``finite_temperature_response`` once per spin component and combines the
    diagonal spectra with ``S_perp = sum_a (1 - qhat_a^2) S^{aa}``.  The
    off-diagonal response is assumed to vanish (the module only computes diagonal
    components); a model without x/y/z components raises instead of silently
    returning a sum over the wrong axes.  At ``q = 0`` the polarisation factor is
    undefined, so the default is to raise; ``on_zero_q="mean"`` returns the
    unweighted mean of the available components for diagnostics only.
    """
    from quantum.finite_temperature_response import finite_temperature_response

    settings = dict(request)
    observable_id = settings.get("observable_id")
    available = _observable_components(model, observable_id)
    if components is None:
        chosen = [component for component in available if component in SPIN_AXES]
    else:
        chosen = [component for component in components if component in available]
    if not chosen:
        raise ValueError(
            "the model exposes no matching spin components (available: %s)" % (available,))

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
                projected = transverse_spectrum(spectra, q)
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
            "frequency_grid": grid.tolist(), "q_points": q_points}


def write_ins_json(path, payload):
    """Write a finite_temperature_ins payload for later plotting."""
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
    return path
