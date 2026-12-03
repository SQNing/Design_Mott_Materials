# Independent review: acceptance tools prepared

Reviewer: `review_retained_ed`, read-only review on 2026-12-03.
Disposition: **Ready for final-data acceptance**, not a completed N64 result.

The reviewer compared `audit_completion.py` with the frozen product summary,
including normalization, thresholds, status and restart counts. The command
record matches the original input, full Gibbs QN ensemble, folded ordering and
memory budget. The reviewer also checked all 88 hashes in the current source
manifest against `e4645b7`: the source audit accepts only the four reviewed F5
hash pairs and the exact benchmark CLI pair, without attributing the frozen run
to current main.

Nine lightweight probes on studio2 behaved as expected. Passing-format and
internally inconclusive records remain distinct. Incomplete refinement data,
an incorrect overall status, added restore steps, a changed restored grid and
an unreviewed thermal source change are rejected. A truncation failure remains
inconclusive. `probe-results.json` and `probe.py` retain the evidence.

The third-run rows in these probes are **artificial JSON fixtures**, cloned or
modified from the completed first two runs solely to test acceptance logic.
They are not tensor calculations or evidence of actual N64 convergence. The
reviewer did not read active checkpoints, modify product/Git state or interrupt
the live calculation.

Full probe inputs, outputs and script copies are retained at
`studio2:/Users/zhanghuanli/.codex-validation/review-n64-completion-01KRj5/`.
Replaying the script requires a fresh output directory and copies of the two
audit scripts, current source manifest and parent integration audit; it uses
the frozen source and the existing two-run raw evidence on studio2. Final
review must still inspect the actual third run, completed restore and SSE
comparison.
