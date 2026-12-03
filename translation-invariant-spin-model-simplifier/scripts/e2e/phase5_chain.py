#!/usr/bin/env python3
"""Phase 5 chain driver: consume a dft2model ``cpn_pair_model`` payload.

The payload is the canonical ``effective_model.json`` written by
``dft2model`` (schema 1, meV, ``site_i_major_site_j_minor``).  This driver

1. rebuilds the canonical Hamiltonian through the public normalize/compile
   path (the same one every other solver uses),
2. records the handoff facts that the two repositories must agree on
   (local dimension, bond list, observable components, dressed corrections),
3. runs the finite-temperature Gibbs trace with the supplied physical
   moment operator -- ``bare`` for ``observable_order=0`` and
   ``Schrieffer-Wolff dressed`` for ``observable_order=2`` -- and extracts
   the uniform susceptibility from the q=0 connected structure factor.

Everything here is pure Python and CPU-only; the caller decides where it
runs (Phase 5 runs it on ``studio2`` over ssh).
"""

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _complex(value):
    if isinstance(value, dict) and "real" in value:
        return complex(value["real"], value.get("imag", 0.0))
    return complex(value)


def _number(value):
    if isinstance(value, dict):
        if value.get("kind") == "complex":
            return complex(value["re"], value["im"])
        return complex(value["real"], value.get("imag", 0.0))
    return complex(value)


def matrix_from_payload(value):
    """Decode either matrix-payload shape used by the two repositories.

    ``dft2model`` writes elementwise ``{"kind": "complex", "re": .., "im": ..}``
    objects; the spinforge contract writes dense ``{"real": [[...]], "imag":
    [[...]]}`` blocks.
    """
    if isinstance(value, dict) and "real" in value and isinstance(value["real"], list):
        return np.asarray(value["real"], dtype=float) + 1j * np.asarray(value["imag"], dtype=float)
    return np.asarray([[_number(v) for v in row] for row in value], dtype=complex)


def canonical_model(payload):
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from common.cpn_pair_model import normalize_cpn_pair_model
    return compile_canonical_hamiltonian(normalize_cpn_pair_model(payload))


def handoff_summary(payload, model):
    d = int(payload["local_dimension"])
    bonds = payload["bond_terms"]
    observables = []
    for record in (payload.get("physical_observables") or {}).get("operators", []):
        corrections = record.get("bond_corrections") or []
        components = list(record["components"])
        bare_norms = [float(np.linalg.norm(matrix_from_payload(m))) for m in record["matrices"]]
        correction_norms = []
        for index in range(len(components)):
            correction_norms.append(float(sum(
                np.linalg.norm(matrix_from_payload(c["matrices"][index])) for c in corrections)))
        observables.append({
            "observable_id": record["observable_id"],
            "site": int(record["site"]),
            "components": components,
            "units": record["units"],
            "coordinate_frame": record["coordinate_frame"],
            "bond_corrections": len(corrections),
            "bare_frobenius": bare_norms,
            "correction_frobenius_sum": correction_norms,
            "correction_over_bare": [c / max(b, 1e-300) for c, b in zip(correction_norms, bare_norms)],
            "projection_kind": (record.get("projection") or {}).get("kind"),
        })
    st = model.get("lattice_structure", {})
    hilbert = model.get("local_hilbert", {})
    basis = next(iter(hilbert.get("basis_registry", {}).values()), {})
    return {
        "local_dimension": d,
        "spin": 0.5 * (d - 1),
        "bond_count": len(bonds),
        "bond_translations": [list(b["translation"]) for b in bonds],
        "lattice_vectors": payload.get("structure", {}).get("lattice_vectors"),
        "basis_sites": len(st.get("basis_sites", [])),
        "hilbert_dimension": basis.get("dimension"),
        "canonical_terms": len(model.get("terms", [])),
        "observables": observables,
        "energy_unit": payload.get("energy_unit"),
    }


def _uniform_susceptibility(row, component="z"):
    """chi = beta * S_connected(q=0) for the requested moment component."""
    beta = float(row["beta"])
    for operator in row.get("physical_observables", {}).get("operators", []):
        components = list(operator.get("components") or [])
        if not components:
            continue
        index = components.index(component) if component in components else len(components) - 1
        for factor in operator.get("structure_factors", []):
            if list(factor["q"]) != [0, 0, 0]:
                continue
            matrix = matrix_from_payload(factor["connected_matrix"])
            value = float(np.real(matrix[index, index]))
            return {
                "beta": beta,
                "temperature": 1.0 / beta,
                "component": components[index],
                "chi_uniform": beta * value,
                "S_connected_q0": value,
                "units": factor.get("units"),
            }
    return None


def _structure_factors(row, component="z"):
    out = []
    for operator in row.get("physical_observables", {}).get("operators", []):
        components = list(operator.get("components") or [])
        if not components:
            continue
        index = components.index(component) if component in components else len(components) - 1
        for factor in operator.get("structure_factors", []):
            matrix = matrix_from_payload(factor["connected_matrix"])
            out.append({"q": list(factor["q"]),
                        "connected": float(np.real(matrix[index, index]))})
    return out


def finite_temperature(model, *, supercell, temperatures, method, memory_mb,
                       krylov_steps, samples, seed=0, components=None, momenta=None):
    from quantum.thermal_driver import solve_generic_thermodynamics
    request = {
        "supercell_shape": [int(x) for x in supercell],
        "temperatures": [float(t) for t in temperatures],
        "quantum_method": method,
        "observables": ["physical_observables", "physical_correlations"],
        "observable_momenta": [list(q) for q in (momenta or [[0.0, 0.0, 0.0]])],
        "max_memory_mb": float(memory_mb),
        "krylov_steps": int(krylov_steps),
        "random_samples": int(samples),
        "seed": int(seed),
    }
    if components:
        request["observable_components"] = list(components)
    result = solve_generic_thermodynamics(model, request)
    rows = []
    for row in result.get("grid", []):
        rows.append({
            "temperature": 1.0 / float(row["beta"]),
            "beta": float(row["beta"]),
            "energy_per_site": row.get("energy_per_site"),
            "heat_capacity_per_site": row.get("heat_capacity_per_site"),
            "entropy_per_site": row.get("entropy_per_site"),
            "susceptibility": _uniform_susceptibility(row),
            "structure_factors": _structure_factors(row),
        })
    return {
        "method": result.get("method_selection"),
        "status": result.get("status"),
        "supercell_shape": list(supercell),
        "site_count": result.get("site_count"),
        "observable_components": list(components) if components else None,
        "rows": rows,
        "limitations": result.get("limitations"),
    }


def run_classical_gswt(payload, outdir, *, supercell, starts=4, run_gswt=True, seed=0,
                       promotion="none"):
    """Classical ground state (+ optional python GSWT) through the public CLI."""
    from cli.solve_pseudospin_orbital_pipeline import solve_from_parsed_payload
    from e2e.contract import lower_cpn_pair_model
    contract = lower_cpn_pair_model(payload)
    manifest = solve_from_parsed_payload(
        contract,
        output_dir=outdir / "classical",
        docs_dir=outdir / "classical" / "docs",
        compile_pdf=False,
        classical_method="cpn-local-ray-minimize",
        supercell_shape=tuple(int(x) for x in supercell),
        starts=int(starts),
        seed=int(seed),
        run_gswt=bool(run_gswt),
        gswt_backend="python",
        run_thermodynamics=False,
        supercell_promotion_policy=str(promotion),
    )
    def _read(name):
        path = outdir / "classical" / name
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return {}

    solver = _read("solver_result.json")
    gswt = _read("gswt_result.json") or (manifest.get("gswt") or {})
    state = solver.get("classical_state") or {}
    classical_summary = {
        "energy_total_meV": solver.get("energy"),
        "method": solver.get("method"),
        "supercell_shape": solver.get("supercell_shape"),
        "ordering": state.get("ordering"),
        "manifold": solver.get("manifold"),
    }
    dispersion = gswt.get("dispersion") or []
    bands = dispersion[0] if dispersion and isinstance(dispersion[0], list) else dispersion
    backend = gswt.get("backend")
    gswt_summary = {
        "status": gswt.get("status"),
        "backend": backend.get("name") if isinstance(backend, dict) else backend,
        "payload_kind": gswt.get("payload_kind"),
        "q_points": len(gswt.get("path") or []),
        "dispersion_rows": len(bands),
        "ordering": gswt.get("ordering"),
    }
    return {"status": manifest.get("status"),
            "classical": classical_summary,
            "gswt": gswt_summary}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True, help="dft2model effective_model.json")
    parser.add_argument("--out", required=True)
    parser.add_argument("--temperatures", type=float, nargs="+",
                        default=[4.0, 2.5, 1.6, 1.0, 0.6, 0.4, 0.25])
    parser.add_argument("--supercell", type=int, nargs=3, default=[2, 2, 2])
    parser.add_argument("--quantum-method", default="tpq")
    parser.add_argument("--memory-mb", type=float, default=8192.0)
    parser.add_argument("--krylov-steps", type=int, default=100)
    parser.add_argument("--random-samples", type=int, default=32)
    parser.add_argument("--skip-thermal", action="store_true")
    parser.add_argument("--skip-classical", action="store_true")
    parser.add_argument("--components", nargs="+", default=None,
                        help="measure only these moment components (e.g. z)")
    parser.add_argument("--momenta", type=float, nargs="+", default=None,
                        help="flat list of q points, three numbers each")
    parser.add_argument("--spectral", action="store_true",
                        help="also run the exact ED-Lanczos spectral weights")
    parser.add_argument("--spectral-only", action="store_true")
    parser.add_argument("--spectral-lanczos", type=int, default=80)
    parser.add_argument("--spectral-gamma", type=float, default=0.1)
    parser.add_argument("--skip-gswt", action="store_true")
    parser.add_argument("--classical-starts", type=int, default=4)
    parser.add_argument("--supercell-promotion", choices=["auto", "none"], default="none",
                        help="auto may replace the requested supercell with a metastable branch")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    payload = json.loads(Path(args.model).read_text(encoding="utf-8"))
    model = canonical_model(payload)
    summary = handoff_summary(payload, model)
    result = {"model": str(args.model), "handoff": summary}
    if not args.skip_classical:
        result["classical_gswt"] = run_classical_gswt(
            payload, out,
            supercell=args.supercell,
            starts=args.classical_starts,
            run_gswt=not args.skip_gswt,
            promotion=args.supercell_promotion)
    if not args.skip_thermal:
        result["finite_temperature"] = finite_temperature(
            model,
            supercell=args.supercell,
            temperatures=args.temperatures,
            method=args.quantum_method,
            memory_mb=args.memory_mb,
            krylov_steps=args.krylov_steps,
            samples=args.random_samples,
            components=args.components,
            momenta=([args.momenta[i:i + 3] for i in range(0, len(args.momenta), 3)]
                     if args.momenta else None),
        )
    if args.spectral or args.spectral_only:
        from e2e.spectral_ed import spectral_weights
        import numpy as _np
        q = ([args.momenta[i:i + 3] for i in range(0, len(args.momenta), 3)]
             if args.momenta else [[0.0, 0.0, 0.0], [0.5, 0.0, 0.0],
                                   [0.5, 0.5, 0.0], [0.5, 0.5, 0.5]])
        result["spectral"] = spectral_weights(
            model,
            supercell=args.supercell,
            component=(args.components[0] if args.components else "z"),
            momenta=q,
            grid=_np.linspace(0.0, 4.0, 401),
            gamma=args.spectral_gamma,
            lanczos_steps=args.spectral_lanczos,
            memory_mb=args.memory_mb,
        )
    (out / "spinforge_result.json").write_text(
        json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"handoff": summary, "thermal": bool(not args.skip_thermal)}, default=str)[:2000])


if __name__ == "__main__":
    main()
