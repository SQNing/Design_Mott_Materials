# SSE reference precision and 4096-site scale audit

Start: local spinforge main `8454804`; dft2model unchanged at `91e296b`.
Continue the authorized solver-scale work while the frozen N64 MPS refinement
job runs. All numerical work uses ssh studio2. Preserve raw attempts and all
checkpoints; no walltime cutoff. This is solver validation, separate from the
deferred material/downfolding benchmark campaign.

The original benchmark CLI fixes SSE memory at4096MiB. The product already
accepts explicit max_memory_mb and refuses an insufficient budget. Expose
`--sse-memory-mb` in the audit CLI, keep its default4096MiB, and reject it for
MPS/QuSpin. Leave numerical kernels and convergence criteria unchanged.

1. Add an independent N64 spin-one Heisenberg reference at temperatures2/1:
   eight chains,4000 burn-in and128000 production sweeps per chain, seed41033,
   eight workers,16GiB explicit budget, checkpoint every1000 sweeps. Retain the
   original four-chain8000-sweep reference. This sample count is fixed before
   viewing the final new MPS result; do not select a realization by agreement.
   Preserve the initial rejected4096MiB attempt as preflight evidence.
2. Extend the existing periodic spin-one square benchmark to64x64 (4096 sites),
   temperature2, eight chains/workers,1000 burn-in and8000 production sweeps,
   seed41034,32GiB budget and checkpoint every500 sweeps. Report trace/sampling
   diagnostics, uncertainty, elapsed time and memory. There is no full-spectrum
   oracle for this size; use smaller audited cases as correctness evidence and
   keep finite-size comparisons separate from exact accuracy claims.
3. Add a direct numerical comparison with Harada, Troyer and Kawashima,
   JPSJ67,1130(1998), arXiv:cond-mat/9712292v3 TableI. Use itsL30 andbetaJ=.5
   point, with the explicitly supplied Sz operator and reciprocal-lattice
   order_momentum[.5,.5,0]. Predeclare eight chains,10000 burn-in and64000
   production sweeps,seed41035,eight workers and16GiB budget. The preflight
   requires13,046,909,328bytes. Compare uniform susceptibility directly and
   structure factor as900*order_parameter_squared, retaining both error bars.
   The component normalization is identified from the paper's high-temperature
   values and susceptibility expression; its spatial boundary convention is
   not explicit. Our input uses periodic boundaries. Do not claim to reproduce
   its correlation length or independently establish its thermodynamic limit.
   The reference values are stored only in postprocessing audit data.
4. Review source identity and results, retain all benchmark files, then merge
   the phase into local main. The long MPS job remains on candidate-mps-r1;
   these benchmark changes do not alter its source or restart identity.

Execution snapshot `scalable-quantum-runtime-cFzyIs/sse-reference-r1` derives
from the previously tested combined2f82f04 source, with only the updated audit
CLI. Eight independent chains balance useful CPU work against the ongoing
four-thread MPS calculation on the32-core host. Concurrent timings are actual
costs of these runs, not isolated serial/parallel speedup measurements.

The N64 extended reference completed with statusok in631.077 seconds. Its
conservative preflight was12,244,994,496bytes, within16GiB. The4096-site case
rejects16GiB and passes32GiB with estimated32,958,339,912bytes across the parent
and eight workers. These budgets follow the actual preflight; sample counts,
worker count and numerical/statistical criteria are unchanged. Both preflight
attempts are retained. The4096-site sampling job completed with statusok:
E/N=-1.3980713882446305±0.0002777208795771513,
C/N=.6447192287069323±.01825823213015208, wall2116.491seconds.
All trace and sampling diagnostics passed. A completed resume with4workers
instead of8 returned in2.126seconds with the entire scientific grid identical.
The concurrent timings do not establish a controlled speedup.

Snapshot sse-reference-r2 additionally exposes the already supported
order_momentum through the audit CLI, with explicit non-SSE rejection. It
preserves r1, which owns the4096 calculation. The product numerical
kernels are unchanged in both snapshots. The final preflight helper rejects
non-SSE methods before importing numerical code; the earlier forwarding gap
was independently reproduced with backend sentinels and closed with them.

Integration boundary: the N64 reference,4096 scale and completed-resume checks
are complete and independently Ready (F4c). Integrate that completed portion
into local main now, including the predeclared paper input and explicit pending
status. The paper run and the independent long MPS refinement remain separate
follow-up acceptance tasks; neither is declared converged by this merge.

The paper run subsequently completed with statusok after the predeclared
8x64000 production sweeps (wall4088.023s). Uniform susceptibility is
0.1041322342±0.0002211872, compared with0.104000±0.000008 in TableI;
the single-component staggered structure factor is4.735259397±0.024613995,
compared with4.776±0.001. Signed differences over combined standard errors
are+0.59745 and-1.65382. All traces and sampling diagnostics pass. These are
reported discrepancies, not a new acceptance threshold, seed-selection rule
or claim of paper-level precision. Both source conventions/finite-size caveats
remain. All88 recorded hashes match frozenr2 and integrated main28b687e.
This literature acceptance is F4d; the N64 bond1024 run remains independent.

Subsequent N64 closure: all three MPS runs completed, both temperatures pass
the original criteria, and the complete grid is identical after a zero-new-step
restore. Comparison with this predeclared SSE reference has a maximum E/C
difference of 1.649 SSE standard errors. See the N64 MPS completion plan and
`../validation/2026-12-02-mps-runtime/n64/README.md` for the actual final data.
F4d independent review was Ready after separate studio2 postprocessing and all
88 hash checks. Its evidence was merged into local main at e4645b7 before the
user's subsequent N64 completion/push instruction. The current authorized
boundary is to commit and merge the completed N64 closure, push main, then stop;
see `2026-12-03-n64-mps-completion.md`.
