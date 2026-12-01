"""Bosonic frequencies without a non-Hermitian Goldstone Jordan problem.

For a numerically positive-semidefinite Hessian K, the nonzero spectrum of
eta K equals that of sqrt(K) eta sqrt(K), which is Hermitian. Null directions
are resolved at arithmetic precision, never by adding an artificial gap.
This frequency-only calculation does not assert a normalized zero-mode vacuum.
"""
import numpy as np


def _rayleigh_roundoff(matrix,vectors,values):
    """Componentwise arithmetic scale; a small diagonal block stays small."""
    absolute=np.abs(vectors)
    scale=np.sum(absolute*(np.abs(matrix)@absolute),axis=0)
    residual=np.hypot.reduce(np.abs(matrix@vectors-vectors*values),axis=0)
    return 64*np.finfo(float).eps*len(matrix)*scale+2*residual


def _finite_arithmetic(*values):
    if not all(np.all(np.isfinite(value)) for value in values):
        raise ValueError('bosonic diagonalization exceeds finite numerical range; rescale energy units')


def bosonic_spectrum(value,*,stability_tolerance=1e-8,assembly_error=None):
    h=np.asarray(value,complex)
    if h.ndim!=2 or h.shape[0]!=h.shape[1] or not len(h) or len(h)%2 or not np.all(np.isfinite(h)):
        raise ValueError('bosonic Hessian must be a finite nonempty even square matrix')
    scale=max(float(np.max(abs(h))),np.finfo(float).tiny)
    if np.max(abs(h-h.conj().T))>64*np.finfo(float).eps*len(h)*scale:
        raise ValueError('bosonic Hessian must be Hermitian')
    if not np.isfinite(stability_tolerance) or stability_tolerance<=0:
        raise ValueError('stability_tolerance must be positive and finite')
    h=h*.5+h.conj().T*.5;m=len(h)//2
    signs=np.r_[np.ones(m),-np.ones(m)]
    values,vectors=np.linalg.eigh(h)
    _finite_arithmetic(values,vectors)
    bounds=_rayleigh_roundoff(h,vectors,values)
    if assembly_error is not None:
        error=np.asarray(assembly_error,float)
        if error.shape!=h.shape or not np.all(np.isfinite(error)) or np.any(error<0):
            raise ValueError('assembly_error must be a finite nonnegative entrywise bound')
        bounds+=np.sum(abs(vectors)*(error@abs(vectors)),axis=0)
    _finite_arithmetic(bounds)
    negative=values < -bounds
    common={'minimum_hessian_eigenvalue':float(values[0]),
        'negative_curvature_count':int(np.count_nonzero(negative)),
        'maximum_assembly_entry_error':0. if assembly_error is None else float(np.max(error)),
        'hessian_roundoff_bounds':bounds.tolist(),
        'stability_scope':'arithmetic positive-semidefiniteness at this momentum, plus separately checked reference stationarity'}
    if np.any(negative):
        # Do not force a positive square root of an unstable quadratic form.
        # Keep its raw dynamic eigenvalues as diagnostics instead.
        dynamic=np.linalg.eigvals(signs[:,None]*h)
        _finite_arithmetic(dynamic)
        positive=sorted(float(v.real) for v in dynamic if v.real>0 and abs(v.imag)<=stability_tolerance)
        return {**common,'stable':False,'method':'nonhermitian-unstable-diagnostic',
            'bands':positive[:m],'zero_mode_count':0,
            'maximum_imaginary_frequency':float(np.max(abs(dynamic.imag))),
            'complex_eigenvalue_count':int(np.count_nonzero(abs(dynamic.imag)>stability_tolerance)),
            'unresolved_hessian_eigenvalues':[],
            'dynamic_eigenvalues':[{'real':float(v.real),'imag':float(v.imag)} for v in dynamic]}
    resolved=values>bounds;positive_values=values[resolved];basis=vectors[:,resolved]
    roots=np.sqrt(positive_values)
    compressed=(roots[:,None]*(basis.conj().T@(signs[:,None]*basis)))*roots[None,:]
    compressed=compressed*.5+compressed.conj().T*.5
    _finite_arithmetic(compressed)
    if len(compressed):
        frequencies,rotation=np.linalg.eigh(compressed)
        _finite_arithmetic(frequencies,rotation)
        # Account for cancellation in eta as well as the Hermitian eigensolve.
        absolute_basis=np.abs(basis)
        arithmetic=(64*np.finfo(float).eps*len(h))*(roots[:,None]*(absolute_basis.T@absolute_basis))*roots[None,:]
        freq_bounds=np.sum(abs(rotation)*(arithmetic@abs(rotation)),axis=0)
        freq_bounds+=_rayleigh_roundoff(compressed,rotation,frequencies)
        _finite_arithmetic(freq_bounds)
        frequencies=np.where(abs(frequencies)<=freq_bounds,0.,frequencies)
    else:
        frequencies=np.zeros(0);freq_bounds=np.zeros(0)
    frequencies=np.r_[frequencies,np.zeros(len(h)-len(positive_values))]
    positive=np.sort(frequencies[frequencies>0])
    zeros=int(np.count_nonzero(frequencies==0))
    needed=m-len(positive)
    stable=bool(0<=needed<=zeros and np.count_nonzero(frequencies<0)<=m)
    bands=np.r_[positive,np.zeros(max(0,needed))] if stable else positive
    return {**common,'stable':stable,'method':'hermitian-semidefinite-congruence',
        'bands':bands.tolist(),'zero_mode_count':max(0,needed),
        'maximum_imaginary_frequency':0.,'complex_eigenvalue_count':0,
        'unresolved_hessian_eigenvalues':values[~resolved].tolist(),
        'frequency_roundoff_bounds':freq_bounds.tolist(),
        'zero_mode_note':'Zero frequencies include directions unresolved within arithmetic roundoff; no gap is added and no finite-norm vacuum is inferred.'}
