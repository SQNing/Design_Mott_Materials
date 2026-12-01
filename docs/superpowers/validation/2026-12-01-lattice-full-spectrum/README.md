# Full-spectrum ED and sector resource validation

All numerical work ran on `studio2` in the owned directory
`/Users/zhanghuanli/.codex-validation/spinforge-spectrum-2U0Ok082`.
No fixed Hilbert-dimension limit is imposed by default. Explicit user
`max_dimension` applies to the selected sector; `max_memory_mb` controls
preflight estimates. Dense full spectra still require quadratic storage.

- `red.log`: eight failures before implementation of the requested behavior.
- `regression.log`: 153 passed, one skipped in the affected ED/routing suite.
  The skip required `DFT2MODEL_ROOT`; `handoff.log` records that same live export
  test passing with the verified dft2model checkout supplied. This is 154
  affected passing checks, not a claim about the entire repository suite.
- `quspin-benchmark.json`: independent QuSpin 1.0.1 assembly, inputs, energies,
  dimensions, package versions, invocation timings and exact solver source
  SHA-256 hashes. Local source hashes were matched before commit. N=4 and N=6
  complete spectra agree to 4.45e-16 and 3.11e-15 respectively. N=24 Sz=0/k=0
  lowest two energies agree to 8.89e-15.
- `bethe-benchmark.log`: the existing 24-site Bethe reference check passed.

For N=24 the full dimension is 16,777,216, Sz=0 has 2,704,156 states,
and the k=0 momentum block has 112,720 states. No Hamiltonian term is dropped.
The ordinary and retained APIs now accept all levels and values-only output;
completeness and actual dense-diagonalization flags survive report export.

The independent reviewer reproduced and checked fixes for large-spin integer
overflow, boxed-integer workspace estimates, premature spin-table allocation,
ordinary state-observable budgets, clipped comparison counts and comparison
report metadata. Final disposition: ready within B1 scope. Generic additional
charge/irrep sectors and finite-temperature extensions remain subsequent phases.
