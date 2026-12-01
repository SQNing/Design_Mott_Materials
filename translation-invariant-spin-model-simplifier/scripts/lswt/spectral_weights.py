"""Stage G5a: harmonic spectral weights for the one-dimensional ferromagnet.

The ferromagnetic chain is the one case where the single-magnon weight is known
in closed form: S_q^x acting on the fully polarised ground state creates one
magnon and exhausts the weight, so

    S^{xx}(q, omega) = (S/2) * delta(omega - omega_q),
    omega_q = 2 |J| S (1 - cos q).

That makes it the honest acceptance test for the contract: the band weights
have to reproduce the static structure factor exactly, with no free parameter
to hide behind.
"""
import math


def harmonic_fm_spectral_weights(spin, exchange, q_grid, polarization="x"):
    """Return an observables.dynamic.spectral_weights block for the FM chain."""
    spin = float(spin)
    exchange = float(exchange)
    if not math.isfinite(spin) or spin <= 0 or not math.isfinite(exchange) or exchange == 0:
        raise ValueError("FM helper requires positive spin and finite nonzero exchange")
    if polarization not in {"x", "y"}:
        raise ValueError("FM helper supports transverse x/y components only")
    q_points = []
    for q in q_grid:
        omega = max(0.0, 2.0 * abs(exchange) * spin * (1.0 - math.cos(float(q))))
        q_points.append({
            "q": [float(q), 0.0, 0.0],
            "bands": [{"omega": float(omega), "weight": float(spin / 2)}],
        })
    return {
        "status": "ok",
        "definition": (
            "S^{xx}(q, omega) = (S/2) * delta(omega - omega_q), "
            "omega_q = 2 |J| S (1 - cos q), ferromagnetic chain"
        ),
        "polarization": str(polarization),
        "broadening": {"kind": "none"},
        "normalization": "per_site_single_transverse_component",
        "q_points": q_points,
        "sum_rule": {
            "kind": "static_structure_factor",
            "values": [float(spin / 2) for _ in q_points],
        },
    }
