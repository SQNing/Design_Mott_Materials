# Independent review: completed N64 numerical evidence

Reviewer: `review_retained_ed`, read-only review on 2026-12-03.
Disposition: **Ready** for the actual final numerical evidence.

The reviewer independently recomputed the two temperatures from all three
completed checkpoint rows on studio2. The maximum time-step difference is
3.41898e-5/site and the maximum bond/cutoff difference is 5.75877e-5/site,
below the original 1e-4 threshold. The original truncation, norm and moment
roundoff criteria pass. Energy, heat capacity, entropy, free energy and logZ
normalization are correct.

The complete restored scientific grid is exactly equal to the original.
Original counts are 200 new / 0 resumed; restore counts are 0 new / 200 resumed.
Both records' 88 source hashes match the original frozen snapshot. The only
differences from the integrated source manifest are the exact four previously
reviewed F5 pairs and one benchmark CLI pair. The original checkpoints,
independent ordinary-file copies, reader fingerprints and all 12 local final
archives agree.

The reviewer also verified `summarize_completion.py`, the timing fractions,
memory scope and cross-method arithmetic. Signed E/C differences in SSE standard
error units are +1.21143/-1.64880 at T=2 and -0.816845/-0.979309 at T=1.
MPS refinement differences are not statistical errors, and no controlled
speedup is claimed. The former chi128/256 inconclusive record remains present.

The independent script and result are retained here as `final_check.py` and
`final-independent.json`; the full review directory is
`studio2:/Users/zhanghuanli/.codex-validation/review-n64-completion-01KRj5/`.
The reviewer ran no new tensor evolution and modified no product or Git state.
Document closure is checked separately after the final prose updates.
