# Scalable execution and corrected physical response

Start: spinforge main `9d46118`; dft2model main `91e296b`, both pushed.
The user authorized continuing with runtime scalability first and corrected
operator dynamics next. All numerical work runs through ssh studio2. Preserve
artifacts, use local phase branches, benchmark and independently review each
phase before merging local main. No localization, automatic cleanup or imposed
walltime. The broad downfolding benchmark campaign remains deferred.

## F4a: independent SSE workers and restartable chains (complete)

Files: quantum/sse_driver.py, sse_qmc.py, sse_multilevel.py, a shared
quantum/sse_runtime.py, thermal_driver.py and public routing/reference controls.
Add explicit `workers`, `checkpoint_dir`, `resume`, `checkpoint_interval` SSE
settings. Default remains serial with no checkpoint I/O. Use spawn processes,
stable per-temperature/per-chain RNG streams and deterministic result ordering.
Preflight combined workspace before launching workers; never silently reduce
the requested chain count. Bound workers by useful jobs, not lattice size.

Checkpoint complete closed-worldline state between sweeps: RNG, strings, local
digits, samples and accumulated diagnostics. Save atomically, bind to complete
compiled physics/sampling/source identity, reject mismatches/corruption and
concurrent writers, and preserve partial progress on failure. Resume must give
the same samples and diagnostics as uninterrupted execution, including binary
XXZ, transverse Ising and multilevel charge loops. Complete checkpoints must not
rerun completed chains. Paths must also work through generic thermal routing.

Acceptance: observed red/green serial/parallel equality, interrupted/resumed
equality, completed resume, mismatch/corruption/locking and memory rejection;
actual public entry. Benchmark the same spin-one square parameters serial and
parallel on studio2, report actual throughput/resources without changing errors.

Implementation evidence so far: 77 affected tests passed, 1 skipped, followed
by the final 24 runtime-specific tests after review fixes (overlapping sets).
Independent review closed invalid completed-worldline acceptance, interrupted
multi-size initialization, and missing statistics/source identity coverage.
The implementation verifies complete resumed traces and metadata, array header
budgets, content digests, and the parent finite-size job identity. Frozen
candidate is `scalable-quantum-runtime-cFzyIs/candidate-sse` on studio2.
Sequential serial/four-worker/resumed 16x16 benchmarks finished in
545.479/134.873/0.854 seconds with identical scientific grids. Four-worker
32x32 finished in 539.494 seconds with statistical diagnostics passed.
The measured serial/parallel ratio is 4.0444; the 1024-site run has no full
spectrum oracle. Full records are in the SSE runtime validation directory.

## F4b: restartable and measured MPS purification (active)

Files: quantum/thermal_mps.py, run_thermal_mps.jl and a backend checkpoint helper.
Persist each refinement run after complete imaginary-time steps, including MPS,
indices, normalization, completed temperatures, diagnostics and sampling RNG.
Resume only compatible model/source/environment/controls; retain independently
completed refinements. Expose progress and measured gate/measurement costs.

The previous profile sampled complex SVD work; quantify gate application,
site moves, contractions and decomposition before choosing optimizations. Keep
the same physical matrices, independent time-step/bond checks and truncation
criteria. Verify mixed dimensions, complex operators, QNs and fixed ensembles
against the unchanged path and small exact traces. Validate forced interruption
and recovery, then rerun N64 spin-one T/J=1 with explicit refined controls.
Larger chains/strips are benchmarks only after resource and convergence checks;
do not convert an inconclusive result into success by relaxing tolerances.

Concrete interfaces to implement: `mps_checkpoint_dir`, `mps_resume`, and
`mps_checkpoint_interval` (complete imaginary-time steps). New directories are
explicitly owned jobs; resume binds the compiled physics, all refinement
controls, numerical source and Julia/ITensor versions. Use an atomic,
length-bounded, checksummed local restart envelope containing MPS indices/state,
progress and normalization, completed rows, diagnostics and RNG. It is a trusted
local restart format, not an external model interchange format. Keep three
refinement runs independent and reuse completed runs only when identities match.

The current decoder, Bell tensors and local-matrix product helper force
ComplexF64 even for exactly real Hamiltonians. Introduce a real arithmetic path
only when all Hamiltonian imaginary parts are exactly zero; retain nonzero
complex entries without thresholding. Preserve complex observables even on a
real state. Benchmark against the frozen old path with identical physical
matrices and controls. Instrument gate/site-move, measurement and checkpoint
costs; do not infer a speedup merely from reduced tensor storage.
The installed ITensorMPS 0.3.45 `product(ITensor,MPS)` reconstructs/applies the
same local gate tensor that `checked_gate` already builds for its pre-SVD norm.
Evaluate reusing that evolved local tensor with `replacebond!` (one-site direct
assignment), preserving canonical form, truncation and norm checks. This could
help complex Hamiltonians too; verify the full state/observables against the
old path before accepting it. Installed sources are under
`/Users/zhanghuanli/.julia/packages/ITensorMPS/fZDBz/src/`.

## F5: corrected physical-operator dynamics (pending F4)

Inspect existing ED/MPS/GSWT response contracts and the exported ordered bond
corrections. Connect finite-support physical operators through reusable generic
response paths; preserve anchor, units, tensor order and cross-sector actions.
Keep SSE estimators explicit about which response classes they can measure.
Write detailed implementation/acceptance tasks after inspecting those paths;
do not claim arbitrary off-diagonal SSE response from diagonal estimators.

## Completion evidence

Keep source hashes, frozen remote snapshots, numerical logs, before/after
timing and independent review findings with each phase. No new push is implied
by the prior one-off push request. The remaining charge/irrep thermal routing
and richer VMC ansatz work are later priorities, not part of F4.
