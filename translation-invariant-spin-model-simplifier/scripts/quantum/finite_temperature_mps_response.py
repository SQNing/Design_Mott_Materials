"""Finite-temperature response from a purification MPS (real-time evolution).

Pipeline: compile the retained-local model into purification form
(physical-major d^2 sites), build the response MPO for O(q) with the same
Fourier machinery as the zero-temperature path, cool the Bell product to
|psi(beta)> with imaginary-time gates, evolve O_q|psi> with the doubled
Hamiltonian e^{-i(H_phys - H_anc)t} (the ancilla is NOT a spectator: its
backward evolution is what turns the weights into the finite-temperature
correlation), and Fourier-transform C_q(t) onto a frequency grid.

The exact reference for small clusters is
``quantum.finite_temperature_response.finite_temperature_response``.
"""

import json
import os
import shlex
import math
import subprocess
import tempfile
import sys
from pathlib import Path

import numpy as np

SCRIPTS = Path(__file__).resolve().parents[1]


def _pack(matrix):
    matrix = np.asarray(matrix, dtype=complex)
    return {"real": matrix.real.tolist(), "imag": matrix.imag.tolist()}


def _folded_order(n):
    """Site order that turns the periodic wrap-around bond into a short one.

    Mirrors the thermal-MPS benchmark ordering: the last bond of a periodic
    chain is moved from the ``long`` gate layer (distance >= 3) into the
    near/next-nearest layers, where the product formula's coefficients are
    validated against exact evolution.
    """
    out = []
    low, high = 0, n - 1
    while low <= high:
        out.append(low)
        if low != high:
            out.append(high)
        low += 1
        high -= 1
    return out


def _remap(sites, permutation):
    return [int(permutation[int(site)]) for site in sites]


def build_payload(model, request, script_dir=None):
    from quantum.dynamical_response import fourier_identity, fourier_terms, prepare_dynamics
    from quantum.retained_operators import compile_retained_operators

    shape = [int(x) for x in request["supercell_shape"]]
    memory = float(request.get("max_memory_mb", 2048))
    operators = compile_retained_operators(model, shape, max_memory_mb=memory)
    n_sites = int(operators.site_count)
    order = _folded_order(n_sites)
    permutation = {old: new for new, old in enumerate(order)}
    terms = [{"sites": _remap(sites, permutation), "matrix": _pack(matrix)}
             for sites, matrix in operators.terms]

    settings = request.get("dynamics") or {}
    dynamics = prepare_dynamics(
        model, {"supercell_shape": shape, "max_memory_mb": memory,
                "dynamics": dict(settings)},
        backend="mps", remaining_memory_mb=memory)
    if dynamics is None:
        raise ValueError("MPS response requires a dynamics request")
    momenta = [list(map(float, q)) for q in dynamics["momenta"]]
    fourier = [{"terms": [{"sites": _remap(sites, permutation), "matrix": _pack(matrix)}
                          for sites, matrix in fourier_terms(dynamics, q)],
                "identity_offset": complex(fourier_identity(dynamics, q))}
               for q in momenta]
    for record in fourier:
        record["identity_offset"] = {"real": record["identity_offset"].real,
                                     "imag": record["identity_offset"].imag}

    beta = 1.0 / float(request["temperature"])
    payload = {
        "local_dimensions": [int(operators.local_dimension)] * int(operators.site_count),
        "terms": terms,
        "parameters": {
            "beta": beta,
            "beta_step": float(request.get("mps_beta_step", 0.05)),
            "time_step": float(settings["time_step"]),
            "time_steps": int(settings["time_steps"]),
            "maxdim": int(request.get("mps_maxdim", 64)),
            "cutoff": float(request.get("mps_cutoff", 1e-12)),
        },
        "q_points": momenta,
        "fourier_operators": fourier,
    }
    return payload, dynamics


def run_julia(payload, *, script=None, julia_cmd=None, timeout=3600):
    script = Path(script or SCRIPTS / "quantum" / "run_thermal_mps_dynamics.jl")
    if julia_cmd:
        julia = shlex.split(julia_cmd)
        environment = None
    else:
        # Respect SPINFORGE_JULIA_CMD (wrapper scripts verbatim, bare
        # interpreters with the DMRG project) instead of assuming a bare
        # ``julia`` on PATH.
        from quantum.dmrg_driver import _julia_command
        prefix, extra, available, _detail = _julia_command()
        julia = prefix if available else ["julia"]
        environment = dict(os.environ)
        environment.update(extra)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "payload.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        proc = subprocess.run([*julia, str(script), str(path)],
                              capture_output=True, text=True, timeout=timeout,
                              env=environment)
    if proc.returncode:
        raise RuntimeError(f"purification dynamics failed ({proc.returncode}):\n{proc.stderr[-4000:]}")
    return json.loads(proc.stdout)


def response_from_correlation(correlation, dt, grid, gamma, window="hann"):
    """S(q, w) = Re sum_t e^{i w t} C(t) with an optional Hann window."""
    correlation = np.asarray([complex(c["real"], c["imag"]) for c in correlation])
    times = np.arange(len(correlation)) * dt
    if window == "hann" and len(correlation) > 1:
        taper = 0.5 * (1 - np.cos(2 * np.pi * np.arange(len(correlation)) / (len(correlation) - 1)))
    else:
        taper = np.ones(len(correlation))
    grid = np.asarray(grid, float)
    spectrum = np.zeros(len(grid))
    for offset in range(len(correlation)):
        spectrum += taper[offset] * np.real(correlation[offset] * np.exp(1j * grid * times[offset]))
    # Zero-time/normalization factor: the discrete sum is dt per term.
    spectrum *= dt
    if gamma:
        from quantum.finite_temperature_response import _lorentzian
        kernel = _lorentzian(grid[:, None], grid[None, :], gamma)
        spectrum = kernel @ spectrum * (grid[1] - grid[0])
    return {"frequencies": grid.tolist(), "spectrum": spectrum.tolist(),
            "time_step": dt, "time_steps": len(correlation) - 1, "window": window}


def _anchor_phase_per_step(points, dt):
    """Estimate the constant gate-anchor phase from the q=0 uniform mode.

    The gate exponentials are anchored at their local minimum eigenvalue, which
    multiplies the correlation by a constant phase exp(-i a t).  For a conserved
    uniform mode (total M_z for an SU(2)-symmetric Hamiltonian) the exact
    correlation is time independent, so its measured phase slope *is* the
    anchor offset.  Derotating every q by the same slope removes it exactly.
    Returns (slope, reference_q).
    """
    candidates = [point for point in points
                  if max(abs(q) for q in point["q"]) == 0.0]
    reference = candidates[0] if candidates else points[0]
    correlation = np.asarray([complex(c["real"], c["imag"])
                              for c in reference["correlation"]])
    magnitude = np.abs(correlation)
    if magnitude[0] == 0.0:
        return 0.0, reference["q"]
    keep = magnitude > 0.2 * magnitude[0]
    times = np.arange(len(correlation)) * dt
    if keep.sum() < 3:
        return 0.0, reference["q"]
    phase = np.unwrap(np.angle(correlation[keep]))
    slope = float(np.polyfit(times[keep], phase, 1)[0])
    return slope, reference["q"]


def _phase_from_steps(source):
    steps = source.get("phase_steps") or []
    return np.asarray(steps, float)


def _derotate(correlation, phase_per_step):
    cumulative = np.concatenate(([0.0], np.cumsum(phase_per_step)))
    return np.asarray(correlation) * np.exp(-1j * cumulative[:len(correlation)])


def mps_finite_temperature_response(model, request, *, script=None, julia_cmd=None):
    payload, dynamics = build_payload(model, request)
    raw = run_julia(payload, script=script, julia_cmd=julia_cmd)
    settings = request.get("dynamics") or {}
    dt = float(settings["time_step"])
    grid = np.asarray(settings["frequency_grid"], float)
    gamma = float((settings.get("broadening") or {}).get("gamma", 0.1))
    sources = raw.get("q_points", [])
    # The worker evolves the doubled Hamiltonian H_phys - H_anc with gates built
    # directly from exp(-i coeff (h_phys - h_anc)), so no eigenvalue anchor is
    # subtracted and no global phase accumulates.  When the worker does report
    # per-step phases (older payloads), the correlation is derotated by them.
    slope, reference_q = _anchor_phase_per_step(sources, dt)  # diagnostic only
    points = []
    for source, q in zip(sources, payload["q_points"]):
        correlation = np.asarray([complex(c["real"], c["imag"])
                                  for c in source["correlation"]])
        steps = _phase_from_steps(source)
        if steps.size and np.any(np.abs(steps) > 1e-12):
            derotated = _derotate(correlation, steps)
        else:
            derotated = correlation
        transformed = response_from_correlation(
            [{"real": float(z.real), "imag": float(z.imag)} for z in derotated],
            dt, grid, gamma)
        points.append({"q": q, "weight": source["weight"],
                       "correlation": source["correlation"],
                       "phase_steps": source.get("phase_steps"),
                       "anchor_phase_per_step": slope,
                       "anchor_reference_q": reference_q,
                       "derotated": [{"real": float(z.real), "imag": float(z.imag)}
                                     for z in derotated],
                       "response": transformed})
    return {"status": raw.get("status"), "beta": raw.get("beta"),
            "energy": raw.get("energy"),
            "time_step": dt, "time_steps": payload["parameters"]["time_steps"],
            "q_points": points}
