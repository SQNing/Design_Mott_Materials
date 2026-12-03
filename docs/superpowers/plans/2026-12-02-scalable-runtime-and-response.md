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

## F4b: restartable and measured MPS purification (complete, including N64 benchmark)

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

Runtime implementation and interruption/semantic validation are complete;
49 affected tests pass after supplying the frozen upstream dft2model checkout.
Independent review Ready. N16 measured319.012/196.407/200.246/62.820 seconds for
old/new/checkpoint/resume; resume performs zero new steps and preserves the grid.
The strict old/new1e-8 comparison failed at a truncated near-degenerate Schmidt
boundary, which was independently isolated using identical gates and removed by
retaining the boundary. Same-dtype updated gates reproduce the old path. Keep
all N16 runs inconclusive. The strict N4 full-rank bond control passes at the
original1e-8 comparison threshold: energy/heat/entropy differences≤9.24e-14,
logZ≤4.16e-13, completed resume has identical grid and zero new steps. Independent
full-spectrum Gibbs trace errors per site are≤8.60e-6/4.40e-6/5.38e-6 for E/C/S;
all four controls reportok. Combined F4b+F5 integration on frozen `2f82f04`
passed 8 tests in 548.54 seconds, including real/full and complex/fixed restart
and actual corrected-operator MPS dynamics. The two interruption tests excluded
from this combined run had passed separately before integration.
N64 chi512/1024 has now completed all 40/80/80 steps on the frozen snapshot.
Both temperatures pass the unchanged 1e-4/site refinement and 1e-8 norm/truncation
criteria; the largest refinement difference is 5.75877e-5/site. The original
wall time is 45046.660 seconds, largest child RSS 19.037 GiB. Completed restore
takes 72.745 seconds, performs zero new steps, restores 200 steps, and preserves
the complete scientific grid. The four E/C differences from the predeclared
independent SSE reference are at most 1.649 SSE standard errors. Raw completed
checkpoint rows, independently recomputed acceptance and source hashes are in
`../validation/2026-12-02-mps-runtime/n64/`. These are empirical finite-size
checks, not rigorous MPS error bounds or a controlled speedup measurement.

## F5: corrected physical-operator dynamics (complete)

Inspect existing ED/MPS/GSWT response contracts and the exported ordered bond
corrections. Connect finite-support physical operators through reusable generic
response paths; preserve anchor, units, tensor order and cross-sector actions.
Keep SSE estimators explicit about which response classes they can measure.
F5 has no numerical dependency on F4b and was merged into local main first at
`6cc0567` while the F4b comparison was investigated. 104 distinct affected tests,
the final phase/JSON subset, independent review, TFIM6 ED/MPS response and
square/cubic harmonic benchmarks passed. Details and limitations are in
`2026-12-02-dressed-physical-response.md` and its validation directory. Do not
claim arbitrary off-diagonal SSE response from diagonal estimators.

Inspection identifies three explicit refusals to replace: the ED/MPS shared
`dynamical_response.prepare_dynamics`, the harmonic `spectral_selection`, and
the corresponding refusal assertions in `test_dressed_observables`. SSE keeps
its estimator-specific refusal. Reuse `physical_local_terms`, which already
preserves source/target anchors, ordered tensor factors and periodic images.
Normalize by logical measured sites, not by the number of onsite/pair summands.

ED: compile Fourier-weighted finite-support terms, apply them without dense
global operators, and compare connected Lehmann poles, integrated weights and
sum rules to independent exact embedding. Include complex matrices, opposite
anchors, overlapping supports and translated images. Existing charge/irrep ED
currently refuses `dynamics`; its separate eigenstate-transition API must not
be silently replaced by projecting the operator into the starting sector.
Explicit target channels require their own accounting if added here.

MPS: compile the same terms into an exact operator MPO using ordered local
factor products; remap all support sites to MPS order. Revise response-memory
estimates for the actual operator MPO width before exact seed application.
Compare time correlations with independent ED on small corrected-observable
models. The existing fixed-charge MPS dynamics refusal remains necessary until
the response is split into explicit target-charge channels.

GSWT: expand each supplied pair observable about the actual two local rays,
contract the spectator ground ray, and sum both endpoint linear vertices with
the Fourier phase of the declared logical anchor. Magnetic-cell wrapping must
carry its Bloch phase; a translated bond is not a self interaction merely
because both endpoints share a magnetic-cell label. Test anchor changes and
nonzero momenta against an explicit large periodic one-excitation construction.
Only the linear one-boson response is included; a pair operator also has
quadratic/multiboson weight, which must remain excluded explicitly.

## Completion evidence

Keep source hashes, frozen remote snapshots, numerical logs, before/after
timing and independent review findings with each phase. The user's subsequent
2026-12-03 instruction explicitly authorizes commit and push after the N64 MPS
acceptance, followed by stopping and reporting next priorities. See
`2026-12-03-n64-mps-completion.md` for that boundary. The remaining charge/irrep
thermal routing and richer VMC ansatz work are later priorities, not part of F4.
