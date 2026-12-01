# General local unitary symmetry: acceptance

Base: da2cb14. All numerical runs used studio2, source snapshot
`/Users/zhanghuanli/.codex-validation/spinforge-mixing-Vvx83Hsx`.
Final affected ED/routing acceptance: **131 passed** (`mixed-acceptance-final.log`).
This includes the actual dft2model handoff; its existing isotropic-axis warning
and the spglib deprecation remain visible. No numerical work ran locally.

New behavior: uniform or site-dependent unitary matrices combined with site
permutations; complete Hamiltonian covariance; amplitude-level selected-charge
closure; finite-group characters, non-Abelian rows and explicit memory checks.
Monomial requests retain the sparse implementation. The general representation
is dense in the selected product basis, not the complete unconstrained space.

Literature benchmark: Affleck, Kennedy, Lieb and Tasaki, Phys. Rev. Lett. 59,
799 (1987), [DOI 10.1103/PhysRevLett.59.799](https://journals.aps.org/prl/abstract/10.1103/PhysRevLett.59.799).
Periodic spin-one chain with J=1 and each bond
`Si.Sj + (Si.Sj)^2/3 + 2/3`, i.e. twice the spin-two projector. A common generic
complex local basis rotation makes both D3 generators general mixing matrices.
The product solver receives only complete matrices and generators. Independent
QuSpin assembly uses physical spin-one ladder/z operators in the unrotated
basis and compares every energy, not just the exact zero ground energy.

| N | Full states | Maximum full-spectrum error | Ground energy absolute error |
| --- | --- | --- | --- |
| 4 | 81 | 1.07e-14 | 4.44e-15 |
| 6 | 729 | 4.80e-14 | 3.55e-15 |

Final inputs, spectra, row blocks, certificates, versions and source hashes are
in `aklt-acceptance.json`; script: scripts/validation/mixed_symmetry_benchmark.py.
These are finite-spectrum checks of the literature Hamiltonian, not a
thermodynamic Haldane-gap extrapolation or a controlled speed benchmark.

Observed regression failures are retained: `mixed-red.log` (seven missing
capability tests), `leakage-red.log` (2e-5 amplitude hidden by its squared
unitarity defect), and `group-phase-red.log` (weak finite-group phase collapsed
by a fixed 1e-8 equality test). Fixes use a product-prefix probability trie and
arithmetic-scale group comparisons. Unresolved near-identity input generators
are rejected, not labeled as exact identity. No tolerance was enlarged to pass.
`group-roundoff-red.log` also captures the initially missing group-table
validation; identity, bijections and associativity are now verified before
character decomposition, with a descriptive ValueError on unresolved closure.

Independent review probes are retained at
`/Users/zhanghuanli/.codex-validation/review-mixing-IlgAA5`.
They additionally check nonuniform complex site bases, a site cycle, onsite
matrices and reversed pair support against independent full configuration
assembly. Source/destination and local-factor conventions agree.
Final independent disposition: ready within reviewed scope. All 102 recorded
source hashes in the final benchmark match the accepted local source.
