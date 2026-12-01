"""Finite unitary group projectors for tensor-product ED.

Class-algebra and row-resolution algorithms adapted from the project's
companion dft2model symmetry implementation (18c8194). No fermion lift or
sibling-checkout dependency is used here. Groups are representation images
on the selected charge basis; labels include actual generator characters.
"""
import numpy as np
from scipy import sparse


def check_memory(estimate, memory_mb, purpose):
    if not np.isfinite(memory_mb) or memory_mb <= 0:
        raise ValueError("max_memory_mb must be finite and positive")
    if estimate > memory_mb * 1024**2:
        raise ValueError(purpose + " exceeds max_memory_mb before allocation")


def _action_key(action, decimals: int = 10):
    target, phase = action
    # "+ 0.0" folds -0.0 into +0.0: they have different bytes but are equal
    return (target.tobytes(),
            (np.round(phase.real, decimals) + 0.0).tobytes(),
            (np.round(phase.imag, decimals) + 0.0).tobytes())


def _compose(a, b):
    """Group product ``a . b`` (apply ``b`` first) for basis-state actions."""
    ta, pa = a
    tb, pb = b
    return ta[tb], pa[tb] * pb


def group_closure(actions, max_order: int | None = None, *, memory_mb=4096.):
    """Finite monomial group closure; optional user cap, no fixed order limit."""
    if not actions:
        return []
    n = len(actions[0][0])
    identity = (np.arange(n), np.ones(n, dtype=complex))
    elements = [identity]
    seen = {_action_key(identity)}
    frontier = [identity]
    while frontier:
        new = []
        for a in frontier:
            for g in actions:
                for prod in (_compose(a, g), _compose(g, a)):
                    key = _action_key(prod)
                    if key in seen:
                        continue
                    seen.add(key)
                    elements.append(prod)
                    new.append(prod)
                    size = len(elements)
                    check_memory(80*n*size + 8*size**2, memory_mb,"finite symmetry group closure")
                    if max_order is not None and size > max_order:
                        raise ValueError(
                            f"symmetry group larger than {max_order} elements")
        frontier = new
    return elements


def group_table(elements):
    """Multiplication table: ``table[i, j]`` is the index of ``e_i e_j``."""
    index = {_action_key(e): i for i, e in enumerate(elements)}
    m = len(elements)
    table = np.empty((m, m), dtype=int)
    for i, a in enumerate(elements):
        for j, b in enumerate(elements):
            table[i, j] = index[_action_key(_compose(a, b))]
    return table


def conjugacy_classes(table):
    """Conjugacy classes of the group given by its multiplication table."""
    m = len(table)
    inv = np.empty(m, dtype=int)
    for i in range(m):
        inv[i] = int(np.flatnonzero(table[i] == 0)[0])
    seen = -np.ones(m, dtype=int)
    classes = []
    for g in range(m):
        if seen[g] >= 0:
            continue
        members = sorted({int(table[table[h, g], inv[h]]) for h in range(m)})
        cid = len(classes)
        for x in members:
            seen[x] = cid
        classes.append(members)
    return classes, inv


def character_table(table, classes, inv, tol: float = 1e-6, *, memory_mb=4096.):
    """Full character table from the class algebra (Abelian or not).

    ``C_i C_j = sum_k a_ijk C_k`` gives commuting matrices ``M_i`` whose common
    eigenvectors are the vectors ``omega_mu`` with
    ``chi_mu(g_i) = d_mu omega_mu,i / |C_i|``.  The irrep dimensions follow
    from ``sum_g |chi(g)|^2 = |G|``.  Nothing here assumes one-dimensional
    irreps.
    """
    m = len(table)
    r = len(classes)
    # Complex tensordot promotes the real coefficient tensor while the real
    # tensor remains alive. Include both, not just its final r-by-r output.
    check_memory(24*r**3 + 128*r**2 + table.nbytes, memory_mb,"group class algebra")
    class_of = np.empty(m, dtype=int)
    for cid, members in enumerate(classes):
        class_of[members] = cid
    coeff = np.zeros((r, r, r))
    for i, ci in enumerate(classes):
        for j, cj in enumerate(classes):
            for k, ck in enumerate(classes):
                x = ck[0]                      # fixed representative of C_k
                count = 0
                for g in ci:
                    h = int(table[inv[g], x])  # h = g^{-1} x
                    if class_of[h] == j:       # ... must lie in C_j
                        count += 1
                coeff[i, j, k] = count
    rng = np.random.default_rng(0)
    weights = rng.normal(size=r) + 1j * rng.normal(size=r)
    combo = np.tensordot(weights, coeff, axes=(0, 0))
    _, vectors = np.linalg.eig(combo)
    chars = np.zeros((r, r), complex)
    dims = np.zeros(r)
    for mu in range(r):
        v = vectors[:, mu]
        norm = np.vdot(v, v)
        omega = np.array([np.vdot(v, coeff[i] @ v) / norm for i in range(r)])
        scale = sum(abs(omega[i]) ** 2 / len(classes[i]) for i in range(r))
        d = np.sqrt(m / scale)
        dims[mu] = d.real
        chars[mu] = np.array([d * omega[i] / len(classes[i]) for i in range(r)])
    order = np.argsort(-dims)
    dims = dims[order]
    chars = chars[order]
    # --- checks: dimensions, orthogonality, identity character
    err = abs(np.sum(dims ** 2) - m)
    assert err < 1e-5, f"sum of d^2 != |G|: {err}"
    sizes = np.array([len(c) for c in classes])
    gram = (chars * sizes) @ chars.conj().T
    err = np.max(abs(gram - m * np.eye(r)))
    assert err < 1e-5, f"character orthogonality violated: {err}"
    ident = class_of[0]
    err = np.max(abs(chars[:, ident] - dims))
    assert err < 1e-6, f"chi(identity) != d: {err}"
    return chars, dims, class_of


def split_isotypic(q, elements, d: int, tol: float = 1e-8,
                   seed: int = 0, max_tries: int = 4, *, memory_mb=4096.):
    """Resolve an isotypic block into its ``d`` irrep *rows*.

    ``q`` is an ``(n, m*d)`` isotypic basis (irrep dimension ``d``,
    multiplicity ``m``), ``elements`` the group's monomial actions
    ``(target, phase)`` on the full sector.  On the block the group acts
    as ``I_m (x) D_mu(g)``; the twirl

        X = (1/|G|) sum_g R_g Y R_g^dag ,   R_g = Q^dag Gamma_g Q ,

    is exactly the projector onto the commutant ``Mat_m (x) I_d`` (finite
    sum of the actual R_g, hence numerically exact), so a generic
    Hermitian Y gives X = A (x) I_d with A having m nondegenerate
    eigenvalues, each d-fold.  The d-dimensional eigenspaces are the
    irrep copies; the row subspaces ``C^m (x) e_i`` are invariant under
    H (since H = B (x) I_d there) and pairwise equivalent.

    Returns ``d`` sparse ``(n, m)`` row blocks.  Raises if the cluster
    structure is wrong after ``max_tries`` random seeds, and asserts the
    tensor-product structure ``W^dag R_g W = I_m (x) D_mu(g)`` explicitly
    -- a failed split can never go silent.
    """
    d = int(round(d))
    md = q.shape[1]
    assert md % d == 0, (md, d)
    m = md // d
    if d == 1 or m == 1:
        return [q]
    check_memory(16*(4*q.shape[0]*md + (5*len(elements)+12)*md**2
                     + 6*len(elements)*d**4),
                 memory_mb,"non-Abelian irrep row decomposition")
    a = q.toarray()
    n = a.shape[0]
    rg = []
    for element in elements:
        if isinstance(element,tuple):
            target, phase = element
            gq = np.empty_like(a)
            gq[target, :] = phase[:, None] * a
        else:
            gq = element @ a
        rg.append(a.conj().T @ gq)
    rng = np.random.default_rng(seed)
    for _ in range(max_tries):
        y = rng.normal(size=(md, md)) + 1j * rng.normal(size=(md, md))
        y = y + y.conj().T
        x = np.zeros((md, md), complex)
        for r in rg:
            x += r @ y @ r.conj().T
        x /= len(rg)
        eig, vec = np.linalg.eigh(x)
        scale = max(1.0, float(np.max(abs(eig))))
        gaps = np.diff(eig)
        split_at = np.flatnonzero(gaps > 1e-6 * scale) + 1
        clusters = np.split(np.arange(md), split_at)
        if sorted(len(c) for c in clusters) == [d] * m:
            break
    else:
        raise ValueError(
            f"could not resolve copies: eigenvalue clusters "
            f"{[len(c) for c in clusters]} instead of {m} x {d}")
    # order columns copy by copy: W[:, c*d + i] = row i of copy c
    w = np.concatenate([vec[:, c] for c in clusters], axis=1)
    # Align the per-copy bases: eigh picks an arbitrary basis inside each
    # d-fold eigenspace, so copy c carries D^(c)(g) = V_c^dag D^(0)(g) V_c
    # with an unknown V_c.  The intertwiner V_c is the 1-dimensional
    # (Schur) nullspace of the Sylvester system D^(0)(g) V = V D^(c)(g).
    reps = [w.conj().T @ r @ w for r in rg]        # (md, md), I_m (x) D
    d0 = [r[:d, :d] for r in reps]                 # copy 0, top-left block
    for c in range(1, m):
        dc = [r[c * d:(c + 1) * d, c * d:(c + 1) * d] for r in reps]
        # want V_c^dag D^(c) V_c = D^(0), i.e. D^(c) V = V D^(0)
        sys_mat = np.concatenate(
            [np.kron(np.eye(d), b) - np.kron(a.T, np.eye(d))
             for a, b in zip(d0, dc)])
        _, sv, vh = np.linalg.svd(sys_mat,full_matrices=False)
        assert sv[-1] < 1e-8 * max(1.0, sv[0]), \
            f"intertwiner system has no solution: {sv}"
        assert sv[-2] > 1e-6 * max(1.0, sv[0]), \
            f"intertwiner not unique (Schur violated): {sv}"
        v = vh[-1].conj().reshape(d, d, order="F")  # right singular vec:
        # M = U S V^dag, so the null vector is conj(V^dag[-1]); vec is
        # column-major
        v *= np.sqrt(d)                            # Schur: V V^dag = I/d
        w[:, c * d:(c + 1) * d] = w[:, c * d:(c + 1) * d] @ v
    # certificate: in this basis every R_g is I_m (x) D_mu(g)
    for r in rg:
        s = (w.conj().T @ r @ w).reshape(m, d, m, d)
        off = max(float(np.max(abs(s[c, :, cp, :])))
                  for c in range(m) for cp in range(m) if c != cp)
        assert off < tol, f"copy-mixing block survives the split: {off}"
        spread = max(float(np.max(abs(s[c, :, c, :] - s[0, :, 0, :])))
                     for c in range(m))
        assert spread < tol, f"copies disagree across rows: {spread}"
    return [(q @ sparse.csr_matrix(w[:, i::d])).tocsr() for i in range(d)]


def _orbits(targets: np.ndarray):
    """Orbits of the basis states under the group actions ``targets[g, i]``."""
    n = targets.shape[1]
    orbit_of = -np.ones(n, dtype=int)
    orbits = []
    for i in range(n):
        if orbit_of[i] >= 0:
            continue
        members = set()
        stack = [i]
        while stack:
            j = stack.pop()
            if j in members:
                continue
            members.add(j)
            stack.extend(int(t) for t in targets[:, j])
        oid = len(orbits)
        for j in members:
            orbit_of[j] = oid
        orbits.append(sorted(members))
    return orbits


def monomial_blocks(actions, names, *, memory_mb=512, max_order=None,
                    characters=None, irrep=None, resolve_rows=True):
    """Sparse orbit-by-orbit irreps of supplied permutation/phase actions.

    A character selection specifies a one-dimensional representation by its
    eigenvalue on every generator. Non-Abelian irreps use the reported index.
    With no selection all blocks are returned and their dimensions sum to D.
    """
    if not actions or len(actions)!=len(names) or len(set(names))!=len(names):
        raise ValueError("finite-group generators require unique names")
    n=len(actions[0][0])
    normalized=[]
    if max_order is not None and (isinstance(max_order,bool) or int(max_order)!=max_order or max_order<1):
        raise ValueError("max_group_order must be a positive integer or None")
    if not isinstance(resolve_rows,bool):
        raise ValueError("resolve_rows must be boolean")
    for target,phase in actions:
        target=np.asarray(target)
        phase=np.asarray(phase,dtype=complex)
        if (target.shape!=(n,) or phase.shape!=(n,) or
            not np.array_equal(np.sort(target),np.arange(n)) or
            not np.all(np.isfinite(phase)) or np.max(abs(abs(phase)-1),initial=0)>1e-9):
            raise ValueError("group action must be a unitary permutation with phases")
        normalized.append((target.astype(int),phase))
    elements=group_closure(normalized,max_order=max_order,memory_mb=memory_mb)
    order=len(elements)
    table=group_table(elements)
    classes,inv=conjugacy_classes(table)
    # Include Python orbit/triplet objects, closure keys, all resident sparse
    # projectors and conversion copies, not just the final CSR arrays.
    estimate=512*n*order+24*len(classes)**3+256*order**2
    check_memory(estimate,memory_mb,"finite-group projectors")
    chars,dims,class_of=character_table(table,classes,inv,memory_mb=memory_mb)
    lookup={_action_key(e):i for i,e in enumerate(elements)}
    indices=[lookup[_action_key(a)] for a in normalized]
    targets=np.stack([a[0] for a in elements])
    phases=np.stack([a[1] for a in elements])
    orbits=_orbits(targets)
    metadata={"order":order,"representation":"unitary image on selected product basis",
        "generator_names":list(names),"generator_indices":indices,
        "conjugacy_classes":classes,"characters":chars.tolist(),
        "irrep_dimensions":np.rint(dims).astype(int).tolist(),
        "estimated_peak_memory_bytes":estimate}
    if characters is not None and (set(characters)!=set(names) or irrep is not None):
        raise ValueError("characters must specify every generator, without an irrep index")
    if irrep is not None and (isinstance(irrep,bool) or int(irrep)!=irrep or not 0<=int(irrep)<len(dims)):
        raise ValueError("irrep must be an index in the reported character table")
    out=[]
    for mu,dim in enumerate(dims):
        dim=int(round(dim))
        gen_chars={name:complex(chars[mu,class_of[g]]) for name,g in zip(names,indices)}
        if irrep is not None and mu!=irrep:
            continue
        if characters is not None and (dim!=1 or any(abs(gen_chars[name]-complex(characters[name]))>1e-8 for name in names)):
            continue
        rows,cols,values=[],[],[]
        column=0
        for members in orbits:
            size=len(members)
            check_memory(estimate+128*size**2,memory_mb,"orbit projector workspace")
            position={s:i for i,s in enumerate(members)}
            matrix=np.zeros((size,size),complex)
            for g in range(order):
                coefficient=dim/order*np.conj(chars[mu,class_of[g]])
                if abs(coefficient)<1e-13:
                    continue
                matrix[[position[int(t)] for t in targets[g,members]],np.arange(size)] += coefficient*phases[g,members]
            eigenvalues,u=np.linalg.eigh((matrix+matrix.conj().T)/2)
            if np.max(np.minimum(abs(eigenvalues),abs(eigenvalues-1)),initial=0)>1e-8:
                raise ArithmeticError("finite-group projector is not idempotent")
            active=u[:,eigenvalues>.5]
            r,c=np.nonzero(abs(active)>1e-14)
            rows.extend(np.asarray(members)[r].tolist())
            cols.extend((c+column).tolist())
            values.extend(active[r,c].tolist())
            column+=active.shape[1]
        if column==0:
            continue
        q=sparse.csr_matrix((values,(rows,cols)),shape=(n,column))
        label={"irrep_index":mu,"irrep_dimension":dim,"generator_characters":gen_chars}
        if column%dim:
            raise ArithmeticError("nonintegral irrep multiplicity")
        if resolve_rows and dim>1:
            if column==dim:
                row_blocks=[q[:,i:i+1] for i in range(dim)]
            else:
                row_estimate=16*(4*n*column+(5*order+12)*column**2+6*order*dim**4)
                row_estimate+=estimate+sum(24*old.nnz+8*n for _,old in out)
                check_memory(row_estimate,memory_mb,"non-Abelian row workspace with resident projectors")
                metadata["estimated_peak_memory_bytes"]=max(metadata["estimated_peak_memory_bytes"],row_estimate)
                row_blocks=split_isotypic(q,elements,dim,memory_mb=memory_mb)
            for row,qi in enumerate(row_blocks):
                out.append(({**label,"row":row},qi))
        else:
            out.append((label,q))
    if characters is None and irrep is None and sum(q.shape[1] for _,q in out)!=n:
        raise ArithmeticError("finite-group decomposition does not cover the selected basis")
    if not out:
        raise ValueError("selected symmetry sector is empty or characters are incompatible")
    return out,metadata
