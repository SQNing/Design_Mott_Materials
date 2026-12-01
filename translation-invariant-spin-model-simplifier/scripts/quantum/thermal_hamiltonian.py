"""Finite Hermitian Hamiltonians for exact and stochastic thermal traces.

The operator stores H minus a scalar offset. Local terms may have arbitrary
body order and unequal local dimensions; no spin interpretation is inferred.
"""
from dataclasses import dataclass
import math
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import LinearOperator,aslinearoperator
from quantum.retained_operators import integer,positive


@dataclass
class ThermalHamiltonian:
    operator: LinearOperator
    dimension: int
    energy_offset: float
    local_dimensions: tuple | None
    storage_bytes: int
    metadata: dict


def _dimensions(values,dimension=None):
    if values is None:
        return None
    dims=tuple(integer(d,"local dimension",1) for d in values)
    if not dims or (dimension is not None and math.prod(dims)!=dimension):
        raise ValueError("local_dimensions must multiply to the Hamiltonian dimension")
    return dims


def _center_dense(matrix):
    a=np.array(matrix,dtype=complex,copy=True)
    if not np.all(np.isfinite(a)):
        raise ValueError("Hamiltonian entries must be finite")
    diagonal=a.diagonal().copy()
    origin=float(diagonal[0].real)
    deviations=diagonal.real-origin
    # Preserve the origin separately. Forming origin + mean(deviations) can
    # round away a small scalar before later Hamiltonian terms cancel it.
    np.fill_diagonal(a,deviations+1j*diagonal.imag)
    if not np.all(np.isfinite(a)):
        raise ValueError("Hamiltonian energy spread exceeds floating-point range")
    scale=float(np.max(abs(a),initial=0.))
    error=float(np.max(abs(a-a.conj().T),initial=0.))
    if error>1e-12*max(1.,scale):
        raise ValueError("Hamiltonian must be Hermitian (centered residual %g)"%error)
    return a,origin,error


def matrix_hamiltonian(matrix,*,local_dimensions=None,hermitian=None,
                       energy_offset=0.,max_memory_mb=512):
    """Accept dense/sparse H, or an explicitly declared Hermitian LinearOperator.

    For a LinearOperator, ``hermitian=True`` is a caller assertion, not a
    random-probe certificate. ``energy_offset`` adds an explicit scalar to H.
    """
    memory=positive(max_memory_mb,"max_memory_mb")*1024**2
    offset=float(energy_offset)
    if not math.isfinite(offset):
        raise ValueError("energy_offset must be finite and real")
    shape=getattr(matrix,"shape",None)
    if shape is None:
        shape=(len(matrix),len(matrix[0]) if len(matrix) else 0)
    if len(shape)!=2 or shape[0]!=shape[1] or shape[0]<1:
        raise ValueError("Hamiltonian must be a nonempty square matrix")
    dimension=int(shape[0]); dims=_dimensions(local_dimensions,dimension)
    if isinstance(matrix,LinearOperator):
        if hermitian is not True:
            raise ValueError("matrix-free input requires explicit hermitian=True; use checked local terms otherwise")
        return ThermalHamiltonian(matrix,dimension,offset,dims,0,
            {"representation":"matrix_free","hermiticity":"user_declared",
             "limitation":"Caller is responsible for Hermiticity and matvec workspace."})
    if sparse.issparse(matrix):
        estimate=96*(matrix.nnz+dimension)
        if estimate>memory:
            raise ValueError("sparse Hamiltonian workspace exceeds max_memory_mb")
        a=matrix.astype(complex).tocsr(copy=True)
        if not np.all(np.isfinite(a.data)):
            raise ValueError("Hamiltonian entries must be finite")
        diagonal=a.diagonal(); origin=float(diagonal[0].real)
        deviations=diagonal.real-origin
        a.setdiag(deviations+1j*diagonal.imag)
        error=float(np.max(abs((a-a.getH()).data),initial=0.))
        scale=float(np.max(abs(a.data),initial=0.))
        if error>1e-12*max(1.,scale):
            raise ValueError("Hamiltonian must be Hermitian (centered residual %g)"%error)
        shift=origin
        storage=a.data.nbytes+a.indices.nbytes+a.indptr.nbytes
        kind="sparse"
    else:
        if 96*dimension**2>memory:
            raise ValueError("dense Hamiltonian workspace exceeds max_memory_mb")
        a,shift,error=_center_dense(matrix)
        if a.shape!=(dimension,dimension):
            raise ValueError("Hamiltonian must be a square matrix")
        storage=a.nbytes; kind="dense"
    return ThermalHamiltonian(aslinearoperator(a),dimension,math.fsum((offset,shift)),dims,storage,
        {"representation":kind,"hermiticity":"matrix_checked","hermiticity_residual":error})


def local_hamiltonian(local_dimensions,terms,*,energy_offset=0.,max_memory_mb=512):
    """Sum complete local matrices in their supplied tensor-factor order.

    ``terms`` consists of ``(site_indices, matrix)`` pairs. A matrix on sites
    (2,0) has site 2 as its major factor. Reversed or repeated interactions are
    preserved. A site cannot occur twice within one term.
    """
    dims=_dimensions(local_dimensions); dimension=math.prod(dims)
    memory=positive(max_memory_mb,"max_memory_mb")*1024**2
    active={site:i for i,site in enumerate(j for j,d in enumerate(dims) if d>1)}
    tensor_dims=tuple(d for d in dims if d>1)
    offset=float(energy_offset)
    if not math.isfinite(offset):
        raise ValueError("energy_offset must be finite and real")
    checked=[]; shifts=[offset]; storage=256*len(dims); max_error=0.
    for sites,matrix in terms:
        sites=tuple(integer(site,"term site") for site in sites)
        if len(set(sites))!=len(sites) or any(site>=len(dims) for site in sites):
            raise ValueError("local term sites must be distinct valid indices")
        size=math.prod(dims[site] for site in sites)
        storage+=16*size**2+256*len(sites)
        if storage+96*size**2>memory:
            raise ValueError("local Hamiltonian workspace exceeds max_memory_mb")
        if np.shape(matrix)!=(size,size):
            raise ValueError("local matrix shape disagrees with tensor-factor dimensions")
        centered,shift,error=_center_dense(matrix)
        shifts.append(shift); max_error=max(max_error,error)
        checked.append((tuple(active[site] for site in sites if dims[site]>1),centered))
    if storage>memory:
        raise ValueError("local Hamiltonian workspace exceeds max_memory_mb")

    def matvec(vector):
        tensor=np.asarray(vector,dtype=complex).reshape(tensor_dims)
        result=np.zeros(tensor_dims,dtype=complex)
        for sites,matrix in checked:
            axes=tuple(range(len(sites)))
            view=np.moveaxis(tensor,sites,axes)
            acted=(matrix@view.reshape(matrix.shape[1],-1)).reshape(view.shape)
            result+=np.moveaxis(acted,axes,sites)
        return result.reshape(dimension)

    operator=LinearOperator((dimension,dimension),matvec=matvec,rmatvec=matvec,dtype=complex)
    return ThermalHamiltonian(operator,dimension,math.fsum(shifts),dims,storage,
        {"representation":"local_terms","hermiticity":"all_local_matrices_checked",
         "hermiticity_residual":max_error,"term_count":len(checked),
         "tensor_order":"site-major; each term uses its explicitly supplied site order"})
