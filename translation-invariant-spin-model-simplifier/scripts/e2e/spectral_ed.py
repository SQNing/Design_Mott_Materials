#!/usr/bin/env python3
"""Zero-temperature ED-Lanczos spectral weights for a real-material payload.

The harmonic (GSWT) spectral-weight path refuses gapless references, which is
exactly the Goldstone-broken Heisenberg antiferromagnet: the SrMnO3 model has
two gapless transverse modes at q=0.  The finite 2x2x2 cluster has a discrete
spectrum, so the same information is obtained exactly from a sparse-retained
ED followed by a Lanczos continued-fraction response of the supplied physical
moment operator.

Outputs, per q point: pole energies and weights, the equal-time sum rule and
the broadened spectral density on the requested grid.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _canonical(payload):
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from common.cpn_pair_model import normalize_cpn_pair_model
    return compile_canonical_hamiltonian(normalize_cpn_pair_model(payload))


def spectral_weights(model, *, supercell, component="z", momenta, grid, gamma,
                     lanczos_steps, memory_mb):
    from quantum.retained_ed import solve_retained_low_energy
    request = {
        "supercell_shape": [int(x) for x in supercell],
        "eigenvalues": 1,
        "max_memory_mb": float(memory_mb),
        "observables": ["physical_observables"],
        "observable_components": [component],
        "dynamics": {
            "observable_id": "magnetic_moment",
            "component": component,
            "momenta": [list(q) for q in momenta],
            "frequency_grid": [float(x) for x in grid],
            "broadening": {"kind": "lorentzian", "gamma": float(gamma)},
            "lanczos_steps": int(lanczos_steps),
        },
    }
    result = solve_retained_low_energy(model, request)
    response = ((result.get("observables") or {}).get("dynamic") or {}).get("response") or {}
    points = []
    for point in response.get("q_points", []):
        poles = np.asarray(point.get("poles", []), float)
        weights = np.asarray(point.get("pole_weights", []), complex)
        weights = weights.real
        order = np.argsort(poles)
        points.append({
            "q": list(point["q"]),
            "pole_energies_meV": poles[order].tolist(),
            "pole_weights": weights[order].tolist(),
            "pole_weight_sum": float(np.sum(weights)),
            "sum_rule": point.get("sum_rule"),
            "spectral_density": point.get("spectral_density"),
            "converged": point.get("converged"),
        })
    return {
        "status": result.get("status"),
        "energy_per_site_meV": result.get("energy_per_site"),
        "hilbert_dimension": result.get("hilbert_dimension"),
        "site_count": result.get("site_count"),
        "component": component,
        "broadening": {"kind": "lorentzian", "gamma": float(gamma)},
        "frequency_grid": [float(x) for x in grid],
        "q_points": points,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--supercell", type=int, nargs=3, default=[2, 2, 2])
    parser.add_argument("--component", default="z")
    parser.add_argument("--momenta", type=float, nargs="+",
                        default=[0, 0, 0, 0.5, 0, 0, 0.5, 0.5, 0, 0.5, 0.5, 0.5])
    parser.add_argument("--grid", type=float, nargs=3, default=[0.0, 4.0, 401],
                        help="start stop count of the frequency grid")
    parser.add_argument("--gamma", type=float, default=0.1)
    parser.add_argument("--lanczos-steps", type=int, default=80)
    parser.add_argument("--memory-mb", type=float, default=32768.0)
    args = parser.parse_args()

    payload = json.loads(Path(args.model).read_text(encoding="utf-8"))
    momenta = [args.momenta[i:i + 3] for i in range(0, len(args.momenta), 3)]
    grid = np.linspace(args.grid[0], args.grid[1], int(args.grid[2]))
    result = spectral_weights(
        _canonical(payload),
        supercell=args.supercell,
        component=args.component,
        momenta=momenta,
        grid=grid,
        gamma=args.gamma,
        lanczos_steps=args.lanczos_steps,
        memory_mb=args.memory_mb,
    )
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "spectral.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps({str(point["q"]): point["pole_weight_sum"]
                      for point in result["q_points"]}))


if __name__ == "__main__":
    main()
