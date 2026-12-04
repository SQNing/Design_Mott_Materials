---
name: 06-crosscheck-report
description: Produce a reproducible verification report for every material-level result with independent method/size crosschecks (<= 2 sigma), error decomposition, units and offsets, known limits, and exact rerun commands.
---

# 06 - Crosscheck and Verification Report

**Stage**: S5 (Close-out and delivery)
**Trigger**: Any numerical result intended for scientific conclusions, downstream decisions, or publication.

## Report Template

Save the report to the run's output directory (or `spinforge/docs/superpowers/validation/<YYYY-MM-DD>-<slug>/README.md` when archiving internal repository validations):

```markdown
# <Material / Calculation Title>

- Date / Host / Python & backend versions / Git commits (`dft2model`, `spinforge`)

## Model and Provenance
- `intake_spec.json` and `effective_model.json` paths, `(U, J_H, SOC)`, `observable_order` (0 / 2)
- Units (e.g., `meV`), `g`-factor, energy-offset conventions (pair constant kept, pure onsite scalar dropped)
- Strong-coupling gate metrics: `gap_Mott`, `t / U`, `|J_eff| / gap_Mott`, `H_2` residual

## Methods
| Method | Size / `L` | `T` / Parameters | Seed | Entry Point |
| --- | --- | --- | --- | --- |

## Results
| Quantity | Primary Value +/- Error | Independent Crosscheck | Delta / sigma | Notes |
| --- | --- | --- | --- | --- |

## Crosscheck and Convergence
- Independent method anchor (ED / TPQ / SSE / MPS / DSQSS): every quantity `<= 2 sigma` or `< 5%`
- Convergence checks: bond dimension `chi` / time step `dt` / MC sweeps / finite-size `L` sequence

## Known Limits and Scope
- Frustration / DMI / dimensionality / temperature range / sign problem / GPU availability

## Reproducibility
```bash
# Exact environment variables and commands to reproduce
```

## Artifacts
- Paths to JSON / CSV / figure outputs
```

## Workflow

1. Gather primary results and at least one independent crosscheck (different algorithm or smaller exact cluster).
2. Compute `z = |val_1 - val_2| / hypot(err_1, err_2)` or relative difference. If above threshold, diagnose (pair constants, `g^2` factor, units, `L = 2` double bonds, sign problem, convergence) before publishing.
3. Write the report using the template above and verify that every command in the Reproducibility section runs cleanly.

## Fail-Closed Status Labels

| Status | Criterion |
| --- | --- |
| `usable_within_scope` | Independent crosscheck `<= 2 sigma` (or `< 5%`); all limits explicitly stated |
| `inconclusive` | No independent crosscheck, unreliable errors, or unconverged size/parameters |
| `unsupported` | Model or request outside backend capability (e.g., DMI -> DSQSS, missing GPU) |

Forbidden practices:
- Claiming "verified" from a single solver with no independent anchor;
- Reporting MC statistical noise as total uncertainty while ignoring finite-size systematics;
- Omitting units, temperature grid, cluster size, or random seeds.

## Acceptance Checklist

- [ ] Units, pair-constant offset, dropped onsite scalar, and `g^2` convention stated
- [ ] Every numerical claim carries statistical and finite-size/systematic error estimates
- [ ] At least one independent method/size crosscheck `<= 2 sigma` (or `< 5%`)
- [ ] Convergence and finite-size scaling documented
- [ ] Exact reproducible commands, environment variables, seeds, and artifact paths recorded
- [ ] All assumed physical parameters (if any) explicitly flagged as `assumption`
