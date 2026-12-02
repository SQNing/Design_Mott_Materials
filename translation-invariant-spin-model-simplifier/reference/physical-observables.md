# Physical observables and virtual-charge corrections

Physical operators are supplied in the retained basis; local dimension alone
does not define a magnetic moment, spin, charge or g tensor. The optional
`physical_observables` block uses `schema_version: "local-observables/v1"`.
Each operator specifies `observable_id`, `site`, `basis_ref`, `components`,
`units`, `coordinate_frame` and one Hermitian local `matrix` per component in
the `matrices` list. Complex entries follow the model's complex-number encoding.

With dft2model, set `observable_order: 2` and supply `moment_onebody` or
`observable_onebody` to generate virtual-charge corrections. The default order
0 preserves the direct projection. The producer's `observable_memory_mb`
controls the full electronic pair workspace. Physical units remain unchanged
when the effective Hamiltonian is exported in a different energy unit.

An optional `bond_corrections` list extends each local operator:

| Field | Meaning |
| --- | --- |
| `source`, `target` | Basis-site indices of the ordered pair |
| `translation` | Three integer cell offsets from source to target |
| `anchor` | `source` or `target`: which endpoint's logical observable receives the correction |
| `matrices` | One full ordered-pair matrix per component; source is the major tensor factor |
| `order` | `2` for the second-order expansion |

For a source anchor at cell c, the pair is (source at c, target at c+R).
For a target anchor at cell c, it is (source at c-R, target at c). All applicable
corrections add to the local bare matrix. Exporters that keep only selected
Hamiltonian bonds must select matching corrections; dft2model provides
`select_observable_bonds` and its square-Hubbard/SrMnO3 exporters use it.

For a four-site periodic chain, request static measurements with:

```json
{
  "supercell_shape": [4, 1, 1],
  "observables": ["physical_observables", "physical_correlations"],
  "observable_momenta": [[0, 0, 0]],
  "max_memory_mb": 512
}
```

These settings apply to the corresponding ED/DMRG/VMC/thermal calculation task;
its solver settings are supplied separately. Classical saved local rays use the
same operator plan. Correlations include overlapping products and products on
four distinct sites. Finite periodic cells must not collapse a pair correction
onto a self pair. Budgets include explicit query matrices, their products and
the relevant backend workspaces; there is no new fixed site-count cap.

Products of dressed operators measure low-energy transition channels. A full
electronic equal-time product needs its own downfolding; multiplying two
second-order operators does not establish all higher-order electronic terms.
Physical sampling errors use a conservative sum of primitive standard errors
when their cross-covariance is unavailable.

Corrected operators currently work for static classical states, ED including
selected sectors, DMRG/VMC, and exact/TPQ/MPS finite-temperature measurements.
Zero-temperature ED and MPS response use the complete corrected Fourier operator;
the phase belongs to the logical anchor, even when a correction acts on its
neighbor. Normalization counts measured logical sites, not correction terms.
The GSWT response includes the linear contribution at both endpoints after
contracting the other endpoint with its reference ray. It excludes quadratic
and higher-boson continua, so its sum rule covers only that same linear channel.
Existing SSE response estimators still reject corrected operators explicitly.
See [the dynamical response contract](quantum-dynamical-response.md) for numerical
checks, workspace budgets and the remaining sector/geometry restrictions.
Eigenstate analysis includes their full action but needs a conservation certificate before
calling a value a quantum number; a large unresolved corrected charge is
reported as unverified rather than receiving the old onsite certificate.
