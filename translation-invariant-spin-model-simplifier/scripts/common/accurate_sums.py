"""Stable complex sums for separately represented, cancelling physical terms."""
import math
import numpy as np


def complex_fsum(values):
    values = list(values)
    return complex(math.fsum(float(np.real(v)) for v in values),
                   math.fsum(float(np.imag(v)) for v in values))


def matrix_fsum(matrices):
    matrices = list(matrices)
    if not matrices:
        raise ValueError('matrix sum requires at least one matrix')
    if len(matrices) == 1:
        return np.array(matrices[0], complex, copy=True)
    shape = matrices[0].shape
    if any(matrix.shape != shape for matrix in matrices):
        raise ValueError('matrix sum requires identical shapes')
    return np.fromiter((complex_fsum(values) for values in zip(*(m.flat for m in matrices))),
                       dtype=complex, count=matrices[0].size).reshape(shape)


def local_operator_sum(terms, d):
    """Merge equivalent onsite/pair terms without a partial-trace projection.

    Exact identity tensor factors can be stripped using literal submatrices.
    General pair matrices stay intact: subtracting partial traces can erase
    small but representable entries. Scalar subtraction is used only under
    Sterbenz's condition, where subtraction of represented real floats is exact.
    """
    terms = [(tuple(sites), np.asarray(matrix, complex)) for sites, matrix in terms]
    scalars = []
    while True:
        grouped = {}; changed = False
        for sites, matrix in terms:
            if len(sites) == 2 and sites[0] > sites[1]:
                sites = sites[::-1]
                matrix = matrix.reshape(d,d,d,d).transpose(1,0,3,2).reshape(d*d,d*d)
            origin = float(matrix[0,0].real)
            diagonal = matrix.diagonal().real
            if origin and np.all((diagonal/origin >= .5) & (diagonal/origin <= 2.)):
                matrix = matrix.copy()
                indices = np.diag_indices(len(matrix))
                matrix[indices] = (diagonal-origin) + 1j*matrix.diagonal().imag
                scalars.append(origin); changed = True
            if len(sites) == 2:
                tensor = matrix.reshape(d,d,d,d)
                left, right = tensor[:,0,:,0], tensor[0,:,0,:]
                if np.array_equal(matrix, np.kron(left, np.eye(d))):
                    sites, matrix = (sites[0],), left.copy(); changed = True
                elif np.array_equal(matrix, np.kron(np.eye(d), right)):
                    sites, matrix = (sites[1],), right.copy(); changed = True
            if np.any(matrix):
                if sites in grouped: changed = True
                grouped.setdefault(sites, []).append(matrix)
        terms = [(sites, matrix_fsum(matrices)) for sites, matrices in grouped.items()]
        if not changed:
            break
    return terms, complex_fsum(scalars)
