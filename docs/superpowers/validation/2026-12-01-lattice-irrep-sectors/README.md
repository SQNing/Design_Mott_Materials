# Charge/irrep ED validation

All numerical work ran on `studio2` in the owned directory
`/Users/zhanghuanli/.codex-validation/spinforge-spectrum-2U0Ok082`.
Final sources were held fixed during the tests and benchmark. Local SHA-256
hashes match every source recorded in `quspin-benchmark.json`.

- `discrete-red.log` and `product-red.log`: five initial failures each before
  the corresponding implementation existed.
- `regression.log`: **177 passed**, including the live dft2model export handoff.
  This is the affected ED/routing suite, not the entire repository suite.
- `quspin-benchmark.json`: independently constructed QuSpin Hamiltonians,
  package versions, inputs, dimensions, source hashes, energies and timings.
  N=12 and N=24 Sz=0/k=0/reflection-even/spin-inversion-even blocks have dimensions
  35 and 28,968. Energy errors are 4.45e-15 and 5.33e-15 respectively.
  The retained three-level six-site model has 141 states at charge N=6;
  its complete non-Abelian dihedral irrep-row spectrum agrees to 3.74e-14.

The N=24 reduction is 16,777,216 product states -> 2,704,156 Sz=0 states ->
112,720 k=0 states -> 28,968 states after the two additional characters.
The qutrit route uses explicit local matrices and charges, without inferring
that a three-level system is physically spin one. Spin-one matrices are used
only to define this independently checkable benchmark input.

Independent read-only review on studio2: **ready within reviewed scope**.
Reproduced issues were fixed with regression tests: integer charge origins and
large irrelevant charge spreads masking forbidden transitions; symmetry-only
scope/report errors; missing certificate workspace preflight; scalar-block
ARPACK failure; false degeneracy-completeness claims; dropped property/report
fields. Outside-sector operator action is retained in spin quantum-number
variance. The final ARPACK failure matvec count is unknown (`null`), not zero.

Scope: explicit integer additive charges; site permutations and uniform local
permutation/phase unitaries; complete finite-group image character tables and
non-Abelian row resolution. Selected product bases are enumerated directly.
Dense non-Abelian row workspace has a resource guard. General local mixing
unitaries, arbitrary extra property operators and cross-sector dynamics are
not claimed by this new path; unsupported requests are rejected explicitly.
