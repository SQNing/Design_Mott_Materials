"""Two-dimensional strip benchmarks for the gate (validated) evolution backend.

Builds a 2-leg ladder and a 4-leg open ladder, cools them to beta=1 with the
purification MPS gate backend and records wall time, energy per site, truncation
and bond dimension.  The 2x4 ladder is the exact-ED anchor (0.0037% agreement,
see the Phase 5/7 records); the 2x8 / 4x8 strips are the Phase 10 scale-up.

Usage:

    PYTHONPATH=. python e2e/bench_2d_strips.py --cases 2x8p:32:0.1 4x8:16:0.2
"""

import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quantum.thermal_mps import prepare_local_purification, run_purification


def heisenberg_pair():
    sz = np.diag([0.5, -0.5])
    sp = np.array([[0.0, 1.0], [0.0, 0.0]])
    return np.kron(sz, sz) + 0.5 * (np.kron(sp, sp.T) + np.kron(sp.T, sp))


def ladder_terms(legs, rungs, periodic_legs):
    pair = heisenberg_pair()
    index = lambda rung, leg: rung * legs + leg
    terms = []
    for rung in range(rungs):
        for leg in range(legs - 1):
            terms.append(((index(rung, leg), index(rung, leg + 1)), pair))
    span = range(rungs) if periodic_legs else range(rungs - 1)
    for rung in span:
        for leg in range(legs):
            terms.append(((index(rung, leg), index((rung + 1) % rungs, leg)), pair))
    return terms, legs * rungs


def run_case(label, legs, rungs, periodic_legs, chi, beta_step):
    terms, n = ladder_terms(legs, rungs, periodic_legs)
    started = time.time()
    spec = prepare_local_purification(
        [2] * n, terms,
        {"betas": [1.0], "mps_maxdim": chi, "mps_beta_step": beta_step,
         "max_memory_mb": 32768})
    result = run_purification(spec, timeout=3600)
    elapsed = time.time() - started
    if result.get("status") not in ("ok", "inconclusive"):
        raise RuntimeError("%s failed: %s" % (label, result.get("blocker")))
    row = result["grid"][0]
    return {
        "label": label, "legs": legs, "rungs": rungs, "sites": n,
        "periodic_legs": periodic_legs, "chi": chi, "beta_step": beta_step,
        "elapsed_s": round(elapsed, 1),
        "energy_per_site": row["energy_per_site"]["value"],
        "max_discard": row["diagnostics"]["maximum_relative_discarded_norm"],
        "max_bond": row["diagnostics"].get("maximum_bond_dimension"),
        "status": result.get("status"),
    }


CASES = {
    "2x4o": (2, 4, False),
    "2x8p": (2, 8, True),
    "2x8o": (2, 8, False),
    "4x8": (4, 8, False),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", nargs="+", default=["2x8p:32:0.1", "2x8o:32:0.1", "4x8:16:0.2"])
    parser.add_argument("--out", default="/tmp/bench_2d_strips.json")
    args = parser.parse_args()
    rows = []
    for entry in args.cases:
        name, chi, beta_step = entry.split(":")
        legs, rungs, periodic = CASES[name]
        row = run_case(name, legs, rungs, periodic, int(chi), float(beta_step))
        rows.append(row)
        print(json.dumps(row), flush=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(rows, handle, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
