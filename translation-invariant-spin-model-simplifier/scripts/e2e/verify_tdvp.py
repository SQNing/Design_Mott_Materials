"""TDVP backend contract check against the validated gate backend.

The gate backend is the reference: it matches exact diagonalisation on the
8-site periodic ring (E/N = -0.204699 vs exact -0.204698) and on the 2x4 ladder
(0.0037% relative).  ITensorMPS' `tdvp` is used as an opt-in accelerator; this
script pins down where it agrees and where it does not:

* open nearest-neighbour purification chains (N = 3, 4, 6): tdvp must match the
  gate backend to 1e-4 (measured ~5e-6);
* the 8-site periodic ring: a product initial state cannot represent the
  cross-chain long-range bond, so two-site TDVP is warmed up with a couple of
  gate steps first (``mps_tdvp_warmup``, default 2); with that the ring matches
  the gate reference to ~2e-5 (it missed by 3.2e-2 without the warm start).

Usage (from scripts/, with SPINFORGE_JULIA_CMD pointing at a Julia wrapper):

    PYTHONPATH=. python e2e/verify_tdvp.py
"""

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quantum.thermal_mps import prepare_local_purification, run_purification


def _heisenberg():
    sz = np.diag([0.5, -0.5])
    sp = np.array([[0.0, 1.0], [0.0, 0.0]])
    pair = np.kron(sz, sz) + 0.5 * (np.kron(sp, sp.T) + np.kron(sp.T, sp))
    return pair


def _terms(n, periodic):
    pair = _heisenberg()
    bounds = range(n) if periodic else range(n - 1)
    return [((i, (i + 1) % n), pair) for i in bounds]


def _energy(terms, n, backend, chi=64, beta_step=0.05):
    spec = prepare_local_purification(
        [2] * n, terms,
        {"betas": [1.0], "mps_maxdim": chi, "mps_beta_step": beta_step,
         "max_memory_mb": 8192, "mps_backend": backend})
    result = run_purification(spec, timeout=3600)
    if result.get("status") not in ("ok", "inconclusive"):
        raise RuntimeError("%s backend failed: %s" % (backend, result.get("blocker")))
    return float(result["grid"][0]["energy"]["value"])


def main():
    summary = {"open_chains": [], "periodic_ring": None}
    ok = True
    for n in (3, 4, 6):
        terms = _terms(n, periodic=False)
        gate = _energy(terms, n, "gate")
        tdvp = _energy(terms, n, "tdvp")
        difference = abs(tdvp - gate)
        print("open chain N=%d: gate %.9f  tdvp %.9f  |diff| %.3e"
              % (n, gate, tdvp, difference))
        summary["open_chains"].append(
            {"n": n, "gate": gate, "tdvp": tdvp, "abs_diff": difference})
        ok = ok and difference <= 1e-4
    terms = _terms(8, periodic=True)
    gate = _energy(terms, 8, "gate")
    tdvp = _energy(terms, 8, "tdvp")
    difference = abs(tdvp - gate)
    print("periodic ring N=8: gate %.9f  tdvp %.9f  |diff| %.3e"
          % (gate, tdvp, difference))
    summary["periodic_ring"] = {"gate": gate, "tdvp": tdvp,
                                "abs_diff": difference}
    ok = ok and difference <= 1e-3
    summary["passed"] = ok
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
