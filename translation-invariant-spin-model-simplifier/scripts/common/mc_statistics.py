"""Independent-chain diagnostics and retained blocks for nonlinear MC estimates."""
import math
import numpy as np


def autocorrelation_time(values):
    """FFT autocovariance with Geyer's initial positive, monotone pair sequence."""
    x = np.asarray(values, float)
    if np.ptp(x)==0:
        return .5
    x = x - x.mean()
    scale = np.max(np.abs(x))
    if not scale:
        return .5
    x /= scale
    n = len(x)
    transform = np.fft.rfft(x, n=1 << (2*n-1).bit_length())
    cov = np.fft.irfft(transform*transform.conj())[:n] / n
    rho = cov/cov[0]
    total, previous = 0., float("inf")
    for i in range(0, n-1, 2):
        pair = min(previous, float(rho[i]+rho[i+1]))
        if pair <= 0:
            break
        total += pair
        previous = pair
    return max(.5, total-.5)


def independent_blocks(chains, *, constant_columns=(), rhat_limit=1.05, min_effective=50):
    """Never treat an observed frozen estimator as analytically constant.

    Each chain has independent initialization and RNG. Caller proves constants
    from its operators. Block boundaries do not cross chains; partial final
    blocks are discarded consistently from values and bootstrap sufficient data.
    Diagnostics apply to every supplied sufficient statistic.
    """
    arrays = [np.asarray(c, float) for c in chains]
    if len(arrays) < 2 or min(len(c) for c in arrays) < 4:
        raise ValueError("at least two independent chains with four samples each are required")
    columns = arrays[0].shape[1]
    diagnostics, failures = [], []
    tau_max = .5
    for column in range(columns):
        values = [c[:,column] for c in arrays]
        taus = [autocorrelation_time(v) for v in values]
        tau_max = max(tau_max, *taus)
        effective = [0. if np.ptp(v)==0 and column not in constant_columns else len(v)/(2*t)
                     for v,t in zip(values,taus)]
        half = min(len(v)//2 for v in values)
        split = np.asarray([part for v in values for part in (v[:half],v[-half:])])
        frozen_splits = [i for i,v in enumerate(split) if np.ptp(v)==0] if column not in constant_columns else []
        # Normalize before variance arithmetic: moment units may be very small.
        scale = max(float(np.max(np.abs(split))), np.finfo(float).tiny)
        split = split/scale
        within = float(np.mean(np.var(split,axis=1,ddof=1)))
        between = float(np.var(np.mean(split,axis=1),ddof=1))
        rhat = math.sqrt((half-1)/half + between/within) if within > 0 else (
            1. if column in constant_columns and between == 0 else None)
        reason = []
        if frozen_splits: reason.append("unexplained frozen chain or split")
        if rhat is None: reason.append("unexplained frozen estimator")
        elif rhat > rhat_limit: reason.append("split-chain Rhat exceeds limit")
        if min(effective) < min_effective: reason.append("too few effective samples per chain")
        if reason: failures.append({"column":column,"reasons":reason})
        diagnostics.append({"column":column,"tau_int_samples":taus,"effective_samples":effective,
                            "split_rhat":rhat,"frozen_splits":frozen_splits,
                            "analytically_constant":column in constant_columns})
    block_size = max(1, math.ceil(10*tau_max), max(len(a) for a in arrays)//64)
    blocks = [a[:len(a)//block_size*block_size].reshape(-1,block_size,columns).mean(axis=1)
              for a in arrays]
    if min(len(b) for b in blocks) < 8:
        failures.append({"reasons":["fewer than eight decorrelated blocks per chain"]})
    return blocks, {"passed":not failures,"failures":failures,"estimators":diagnostics,
        "block_size_samples":block_size,"blocks_per_chain":[len(b) for b in blocks],
        "split_rhat_limit":rhat_limit,"min_effective_per_chain":min_effective,
        "scope":"diagnostic evidence from independent chains, not proof of equilibration"}


def jackknife_blocks(blocks, estimator):
    all_blocks = np.concatenate(blocks)
    if len(all_blocks) < 2:
        return None, None
    total = all_blocks.sum(axis=0)
    value = np.asarray(estimator(total/len(all_blocks)),float)
    leave = np.asarray([estimator((total-block)/(len(all_blocks)-1)) for block in all_blocks])
    error = np.std(leave,axis=0,ddof=0)*math.sqrt(len(leave)-1)
    return value,error
