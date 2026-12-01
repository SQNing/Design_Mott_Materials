# Finite-size scaling with retained sampling uncertainty

The public research tasks `classical_finite_size` and `quantum_finite_size`
collect comparable periodic sizes and optionally fit an explicitly selected
scaling hypothesis. The quantum task uses the verified SSE route described in
[quantum-sse.md](quantum-sse.md). Models are supplied through the normal
canonical-model and full-Hamiltonian symmetry pipeline.

Example settings for a retained binary quantum model:

```json
{
  "quantum_method": "sse",
  "supercell_shapes": [[8,8,1], [12,12,1], [16,16,1], [24,24,1]],
  "temperatures": [1.8,1.9,2.0,2.1,2.2,2.3,2.4],
  "observable_id": "magnetic_moment",
  "component": "z",
  "order_momentum": [0,0,0],
  "chains": 4,
  "burn_in": 2000,
  "sweeps": 20000,
  "seed": 47,
  "scaling": {
    "form": "binder_linear_correction",
    "nu": 1.0,
    "omega": 2.0,
    "scaled_axes": [0,1],
    "min_linear_size": 8,
    "temperature_window": [1.8,2.4],
    "bootstrap_samples": 999,
    "seed": 31
  }
}
```

The numerical exponents and temperatures above illustrate the request format;
they are not recommendations for an arbitrary model. Select them from the
physical hypothesis under investigation. Ordinary quantum spins additionally
require `spin: 0.5`. Classical sphere sampling uses `spin_length`, measures the
norm of the full three-component order vector, and uses two independent chains.
No exponents or universality class are selected from a material or model name.

## Comparable input and sampling

Each size records `comparison_provenance`: the model fingerprint, ensemble,
energy units, periodic boundary condition, measured observable definition,
order momentum and Binder definition. These records must match. The first
listed scaled axis defines L; all scaled axes maintain their aspect ratios,
and every unscaled axis retains its fixed length. The order momentum must be
commensurate with every cell. Quantum and classical ensembles, different
operators or units, changing strip widths and repeated shapes cannot be mixed.

Every size and temperature has independently initialized, separately seeded
chains. Selected points must pass **all** their producer diagnostics, including
the classical two-chain mean/thermalization tests as well as the newer
split-chain and sufficient-moment checks. Window-excluded temperatures do not
block an otherwise valid selected-window analysis. Two or three classical
samples are retained as an explicitly inadequate calculation rather than
becoming a worker exception.

Classical final estimates now use the same complete blocks from both chains
that are exported for resampling. The output includes heat-capacity, Binder
and uniform-susceptibility errors. Each `mc-independent-blocks/v1` record
contains normalized second/fourth order moments, block length and independent
chain seeds. Blocks are validated as nonnegative and must satisfy the moment
inequality. Zero blocks are legal; a vanishing aggregate or bootstrap
denominator makes Binder inference inconclusive. An energy scalar is removed
before fluctuation arithmetic, and restored in the reported mean.

## Fits and uncertainty

`binder_linear_correction` fits

```
U(L,T) = Ustar + a (T-Tc) (L/Lref)^(1/nu) + b (L/Lref)^(-omega)
```

This is a four-parameter linear regression after reparameterizing `a*Tc`;
the reported Tc and its uncertainty are transformed back for every bootstrap
replica. Exponents are fixed inputs. A temperature slope distinguishable from
zero by three standard errors is required to identify Tc. The data-point
covariance is diagonal because the sampling design explicitly requires
independent size/temperature runs.

For adjacent selected sizes the unique crossing is interpolated inside the
measured temperature grid. The drift fit is

```
Tcross(L1,L2) = Tc + A (L1^(-omega)-L2^(-omega)) / (L2^(1/nu)-L1^(1/nu))
```

It accommodates unequal size ratios. A single resampled set of moment blocks
generates all crossings in each replica, so crossings that share a size have
the correct joint uncertainty. Drift fitting uses their full covariance;
crossings are never treated as independent Gaussian measurements. Rank loss,
ill-conditioned design, ambiguous/missing crossings, or inadequate degrees of
freedom prevents an accepted fit.

Bootstrap draws stay within independent chains and preserve their block counts.
There must be at least two chains and eight blocks per chain, four comparable
sizes, five temperatures in the fit window, and 200 bootstrap replicas.
Point estimates, 95% percentile intervals, parameter covariance, chi-squared,
degrees of freedom and the approximate Gaussian goodness-of-fit p value are
reported. Crossing intervals are explicitly conditional on locating all
selected crossings; fewer than 95% successful joint replicas is inconclusive.

The fit must also survive dropping the smallest size and trimming both
temperature endpoints. Changes in Tc use paired bootstrap errors from the
same replicas, not independent error addition. Main and drift Tc values must
agree on the same basis. Goodness-of-fit p values must be at least 0.01, the
main Tc interval must lie within the chosen temperature window, and every
stability check must pass.

Passing returns `critical_temperature_estimated: true`, with a claim explicitly
conditional on the chosen form, exponents, sizes and window.
`critical_temperature_certified` remains false: neither a good collapse nor
these diagnostics proves a phase transition or its universality class.
Exponent uncertainty, omitted corrections, and interpolation/finite-size
systematics are not absorbed into the statistical confidence interval.

## Resources and reuse

Both outer `max_memory_mb` and optional `scaling.max_memory_mb` are respected;
the smaller controls fitting. Known geometry and a conservative bootstrap
budget are checked before new sampling. Standalone `analyze_finite_size` in
`scripts/common/finite_size_scaling.py` accepts saved size calculations in the
same schema. It checks the total input and bootstrap workspace before copying
large moment arrays, requires actual boolean convergence evidence and nonempty
physical provenance, and rejects repeated chain seeds between data points.

Validation includes known-Tc synthetic curves, wrong-form and unidentifiable
counterexamples, correlated crossings, and actual classical and quantum
four-size/five-temperature public workflows. The latter are finite chains with
no supported positive-temperature transition; their inference remains
inconclusive even after sampling diagnostics pass.

Context for subleading corrections and correlated crossing fits:
[Beach, Wang and Sandvik](https://arxiv.org/abs/cond-mat/0505194),
[Ballesteros et al.](https://arxiv.org/abs/hep-lat/9607079).
