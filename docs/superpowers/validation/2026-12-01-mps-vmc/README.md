# Finite geometry, explicit sectors and variational backends

Numerical validation ran exclusively on studio2. Base: 9fb2c35. No push.

- Actual ITensor/ITensorMPS DMRG plus research workflow: 45 passed, one optional
  N=100 Bethe benchmark skipped. Tests cover ordinary/retained models, polarized
  local Casimirs, weak nonzero couplings, correlations, physical operators,
  unlimited default execution, and explicit finite time budgets.
- Actual NetKet 3.23.0 / JAX 0.10.2: 58 passed, one optional larger VMC benchmark
  skipped. Python 3.11.16; NumPy 2.4.6; SciPy 1.17.1.
- Final resource/index refinements: 25 geometry/sector/resource tests passed.
  These add two regression cases to the earlier suite: the physical dimension
  in double-MPO variance intermediates and NetKet's cheaper generic index for
  small high-spin spaces. Backend solver code did not change after the full
  numerical suites. The final manifest records the integrated source; benchmark
  JSON records the preceding numerical snapshot (resource estimates and public
  environment discovery were subsequently refined).

Independent QuSpin 1.0.1 comparisons (finite periodic models, all coefficients):

| Calculation | QuSpin energy | Computed minus reference |
| --- | ---: | ---: |
| ITensor DMRG cubic 2x2x2 AF Heisenberg | -9.640178748749577 | 1.07e-14 |
| ITensor DMRG easy-axis FM N=4, full Hilbert space | -1 | 1.11e-16 |
| NetKet RBM full_sum, same FM N=4 | -1 | 7.89e-5 |

The VMC residual is retained, not recast as exact agreement. Both methods
remain variational; sweep convergence or low variance alone does not prove a
global minimum. No chain length, strip width, or dimensional-geometry upper
cutoff is imposed. Requested bond dimensions and memory budgets still matter.

Dependencies: Julia 1.12.5 with /Users/zhanghuanli/.julia-env-dmrg;
NetKet interpreter /Users/zhanghuanli/.codex-validation/spinforge-mps-rArIFSl6/venv-netket/bin/python.
Frozen full-suite snapshot: /Users/zhanghuanli/.codex-validation/spinforge-mps-final-gG8BVDlq.
Final resource-test snapshot: /Users/zhanghuanli/.codex-validation/spinforge-thermal-sFHtNvpm.
Independent reviewer probes: /Users/zhanghuanli/.codex-validation/review-b3-followup-QAD6xK.

References: https://quspin.github.io/QuSpin/ ; https://docs.itensor.org/ITensorMPS/stable/ ;
https://netket.readthedocs.io/en/latest/api/_generated/hilbert/netket.hilbert.Spin.html .
