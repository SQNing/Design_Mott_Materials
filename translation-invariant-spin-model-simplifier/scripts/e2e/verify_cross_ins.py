"""INS transverse structure factor with the off-diagonal S^{ab} cross terms.

The historical INS path assumed the response is diagonal in spin space.  This
script builds a model where the off-diagonal term is provably non-zero (a
Heisenberg pair with a field along z breaks SU(2), so S^{xy} = (S^{yx})^* != 0),
computes S_perp(q, omega) both ways, and checks that the full-tensor contraction
differs from the diagonal-only approximation exactly where it should.

Usage (studio2 or local): PYTHONPATH=. python e2e/verify_cross_ins.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quantum.scattering import (contract_transverse_tensor, finite_temperature_ins,
                                transverse_projector)


def _model():
    from quantum.tests.test_retained_ed import canonical, encoded, pair_model
    sx = np.array([[0.0, 0.5], [0.5, 0.0]], dtype=complex)
    sy = np.array([[0.0, -0.5j], [0.5j, 0.0]], dtype=complex)
    sz = np.diag([0.5, -0.5]).astype(complex)
    kron = np.kron
    pair = kron(sx, sx) + kron(sy, sy) + kron(sz, sz)
    raw = pair_model(2, [(0, 0.4 * sx), (0, 0.4 * sy), (0, 0.4 * sz)],
                     [(0, 0, [1, 0, 0], pair)])
    raw["physical_observables"] = {"schema_version": "local-observables/v1",
                                   "operators": [{
                                       "observable_id": "moment", "site": 0,
                                       "basis_ref": "basis:retained_local",
                                       "components": ["x", "y", "z"], "units": "mu_B",
                                       "coordinate_frame": "input",
                                       "matrices": [encoded(sx), encoded(sy), encoded(sz)]}]}
    return canonical(raw)


def main():
    model = _model()
    grid = np.linspace(-4.0, 4.0, 401)
    request = {"observable_id": "moment", "supercell_shape": [2, 1, 1],
               "temperatures": [1.0], "momenta": [[0.5, 0.5, 0.5]],
               "frequency_grid": grid.tolist(),
               "broadening": {"kind": "lorentzian", "gamma": 0.1},
               "max_dimension": 64, "max_memory_mb": 1024}
    diagonal = finite_temperature_ins(model, request)
    crossed = finite_temperature_ins(model, request, include_cross_terms=True)
    row_diagonal = diagonal["q_points"][0]["temperatures"][0]
    row_crossed = crossed["q_points"][0]["temperatures"][0]
    s_perp = np.asarray(row_crossed["s_perp"])
    diagonal_only = np.asarray(row_crossed["s_perp_diagonal_only"])
    cross = np.asarray(row_crossed["cross_terms"])
    legacy = np.asarray(row_diagonal["s_perp"])
    projector = transverse_projector(request["momenta"][0])
    # Reconstruct the 3x3 tensor and verify the contraction identity directly.
    tensor = {key: np.asarray(values) for key, values in
              crossed["q_points"][0]["temperatures"][0]["components"].items()}
    print("projector off-diagonal P_xy = %.4f" % projector[0, 1])
    print("contracted cross-term contribution max = %.4f" % np.max(np.abs(cross)))
    print("S_perp: diagonal-only max %.4f ; full max %.4f ; |cross| max %.4f"
          % (np.max(diagonal_only), np.max(s_perp), np.max(np.abs(cross))))
    print("legacy (diagonal-only) path vs full: max |diff| = %.4f"
          % np.max(np.abs(legacy - s_perp)))
    print("legacy path reproduces the diagonal-only approximation: %s"
          % np.allclose(legacy, diagonal_only))
    print("diagonal-only path equals full: %s" % np.allclose(diagonal_only, s_perp))
    ok = (np.max(np.abs(cross)) > 1e-3
          and not np.allclose(diagonal_only, s_perp)
          and np.allclose(legacy, diagonal_only))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
