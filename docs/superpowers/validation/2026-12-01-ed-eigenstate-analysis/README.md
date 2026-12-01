# ED eigenstate analysis validation

Base: `3e20a63`, branch `codex/ed-eigenstate-analysis`. The user authorized integration of completed phases into local main; no push or branch/worktree cleanup is part of this phase.

All numerical calculations ran through SSH to studio2 using `/opt/homebrew/anaconda3/bin/python` (3.14.6). Isolated source, numerical artifacts and intermediate logs remain at:

```
/Users/zhanghuanli/.codex-validation/spinforge-eigenstates-JRtaUm0l
```

- [Final regression](final-regression.log): **158 passed, 2 skipped, 7 deselected**, 9.94 seconds. Includes the **37 new eigenstate tests**, existing spin-sector ED, retained ED, physical observables, public workflow, ED dynamics and FTLM/TPQ tests.
- The two skips are existing opt-in FTLM heavy benchmarks. The seven deselections are actual DMRG/VMC/MPS integration cases requiring Julia/NetKet environments unavailable in this isolated snapshot. Those backends were not changed or revalidated in this phase. All ED-specific cases ran.
- [Initial missing-feature failures](red-ready.log): three tests fail because ordinary ED has no analysis output and retained ED rejects the new setting.
- [Observed charge-offset regression](charge-offset-red.log): adding a large identity component falsely hid nonconservation before the fix; the final suite verifies invariance of labels/variance under this offset.
- [Public persisted result](public-evidence.json): actual `prepare_research_task` / `execute_research_action` calculation, four returned states with charge, translation, entanglement and physical-operator measurements. The report renders the saved analysis without recalculating.
- [Source manifest](source-manifest.json): SHA-256 of every changed production source/test and feature documentation in the remote snapshot, matched against the local files before integration.

Numerical assertions cover singlet/triplet total S and Sz, complex translation phases and selected-sector conventions, degenerate-basis resolution, disabled resolution, noncommuting charges, partial eigenspaces with leakage, incomplete multiplet metadata, a 24-site polarized sector without full-space expansion, qutrit properties without inferred spin, broken site permutations, and comparison-sector properties.

Conservation tests include energy rescaling to 1e-16, energy/charge identity offsets, and large onsite/pair contributions which cancel in the complete Hamiltonian. The diagnostic support decomposition separates pair scalar/one-body pieces and merges identical supports before calculating global normalized Hilbert-Schmidt norms. The solver's Hamiltonian is unchanged. Small nonzero ordinary-spin ladder terms are retained; invalid Sz sectors cannot become accepted merely by changing energy units.

An independent read-only reviewer inspected the diff and executed targeted studio2 probes. Findings addressed before approval: permutation/charge offset invariance, onsite/pair cancellation, scale-dependent sector gating, missing comparison-sector properties, and resource accounting for physical tensor results, explicit charges, dense solves, lifted exact-check columns and accumulated comparisons. Its independent three-site complex qutrit matrix-element oracle verified reconstructed H (about 5e-15 error), normalized norm (about 2e-15), permutation difference (about 4e-16), and charge commutator (about 6e-17). Final verdict: **ready within reviewed scope**.

The final resource estimates include each expanded finite-cell matrix instance; they remain conservative workspace estimates, not hard operating-system RSS enforcement. `git diff --check` passed. The spglib deprecation warning and pre-existing dft2model analysis normalization warning remain visible in the log; neither invalidated the tested assertions.

Scope: finite-cluster eigenstate analysis in spinforge. No automatic non-Abelian irrep decomposition, antiunitary parity, inferred spin from local dimension, generic finite-temperature multiplet solver, or Wannier localization was added. The dft2model checkout remains at `4f5ef16`.
