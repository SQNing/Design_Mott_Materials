# N64 thermal MPS completion and requested stopping boundary

User instruction: finish N64 finite-temperature MPS, commit and push, then stop
and explain subsequent priorities. Do not start another development/calculation
phase after this acceptance. All numerical work remains on ssh studio2.

Local main starts at e4645b7. The completed 4096-site SSE and Harada L30 paper
comparison are already independently reviewed and merged; dft2model is unchanged
at 91e296b. The local phase branch is codex/n64-mps-completion.

## Fixed calculation

Remote root: /Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs.
Use the original candidate-mps-r1 snapshot and mps64-runtime-checkpoints. Preserve
the original source/input/checkpoints and every earlier inconclusive result.
No walltime cutoff. The 64-site periodic spin-one Heisenberg chain has J=1,
temperatures 2 and 1, the full Gibbs ensemble with QN tensors, and folded ordering.

Independent refinements are chi512/step.025/cutoff1e-12,
chi512/step.0125/cutoff1e-12, and chi1024/step.0125/cutoff1e-13. Preserve the
original 1e-4 per-site refinement and 1e-8 truncation/norm criteria. BLAS/OMP use 4
threads, Julia uses 1; the explicit memory budget is 229376 MiB. When this plan
was created, the first two runs were complete and their time-step checks passed;
the bond refinement was still active. That partial evidence was committed at
28b687e without an overall convergence claim. The completed three-run result
and restore acceptance are recorded below.

## Acceptance

1. Follow the remaining run to its actual result. Inspect both temperatures,
   all three refinements, norm/truncation/roundoff diagnostics, measured storage,
   step counts and runtime. If inconclusive, retain that result and diagnose the
   failing control; do not relax the criterion to mark success.
   Export all three completed checkpoint rows using the already validated,
   source-guarded inspect_checkpoint.jl on immutable copies. Independently
   recompute the criteria and summary values with audit_completion.py; its
   1e-12/site serialization arithmetic check is separate from physical criteria.
2. Run compare_mps64.py on studio2 against the independently predeclared,
   completed sse64-reference-r1.json (8chains,128000 production sweeps per chain,
   seed41033). Retain the older chi128/256 result as historical comparison.
   Cross-method agreement never overrides an internal convergence failure.
3. Restore the completed N64 checkpoint with the identical frozen source and
   controls, --mps-resume, and new output/log paths. Require an identical full
   result grid and zero new evolution steps. Preserve the original files.
4. Verify result-record source hashes against the frozen snapshot. Keep explicit
   the four already-reviewed F5 source differences and the later SSE-only CLI
   flags relative to current main; thermal MPS kernels are unchanged. Reuse the
   recorded combined2f82f04 integration tests as integration evidence, without
   calling the original long run an execution of a different source snapshot.
5. Archive raw results/logs, comparisons, source records and the independent
   review. Update capability/phase documentation with measured limits. Commit
   the reviewed phase and merge to local main. Fetch the configured origin,
   resolve any actual integration issue, and push main without force.

After verifying the remote main contains the completed commit, stop. Report the
benchmark outcomes, remaining limitations and suggested next priorities. No new
solver work, extra benchmark campaign or scheduled follow-up is authorized by
this completion step. dft2model needs no new commit for an unchanged checkout.

## Completed numerical acceptance

All three original runs completed 40/80/80 steps, with 200 new and 0 resumed steps.
Both T/J=2 and 1 report ok and independently pass the unchanged criteria. The
largest per-site refinement difference is 5.75877305e-5, maximum single-step
relative loss 3.26236571e-9 and norm consistency error 2.21530288e-11. The guarded
reader validates the original source/physics/Manifest identity on immutable
copies of all three completed checkpoints. The completed restore is ok,
0 new / 200 resumed, with exactly the same complete scientific grid and unchanged
checkpoint fingerprints.

Original/resume wall times are 45046.660/72.745 seconds; the original largest
child RSS is 19.037 GiB. Predeclared independent SSE comparisons give signed
E/C differences in SSE-SE units of +1.21143/-1.64880 at T2 and -.816845/-.979309 at T1.
The earlier 128/256 MPS result remains inconclusive. Source audits confirm both
records match the original 88-source snapshot and only the exact reviewed
integration differences separate it from e4645b7. No product numerical kernels
were changed in this closure phase. Final evidence, derived metrics and reviews
are in `../validation/2026-12-02-mps-runtime/n64/`.

Final independent data review is Ready. Integrate the reviewed closure with
its phase commit and local main merge, perform the explicitly authorized push,
then stop. Do not launch the suggested subsequent solver work as part of this phase.
