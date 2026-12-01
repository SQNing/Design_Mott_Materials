"""Certified site/internal monomial symmetries of complete local Hamiltonians."""
import numpy as np
from scipy import sparse

from quantum.eigenstate_analysis import canonical_local_supports,normalized_support_norm
from quantum.finite_groups import monomial_blocks,check_memory
from quantum.ed_sectors import state_powers,spin_digit_data
from research.contracts import restore_complex,json_safe


def parse_generators(spec,n,d):
    if not isinstance(spec,dict) or set(spec)-{"generators","characters","irrep","resolve_rows","max_group_order"}:
        raise ValueError("symmetry_sector requires generators and optional characters or irrep")
    if spec.get("characters") is not None and spec.get("irrep") is not None:
        raise ValueError("select characters or an irrep index, not both")
    records=spec.get("generators")
    if not isinstance(records,list) or not records:
        raise ValueError("symmetry_sector generators must be a nonempty list")
    parsed=[]
    names=set()
    for record in records:
        if not isinstance(record,dict) or set(record)-{"name","sites","local_permutation","local_phases"}:
            raise ValueError("symmetry generator requires name, sites and/or local_permutation/local_phases")
        name=record.get("name")
        sites=np.asarray(record.get("sites",list(range(n))))
        permutation=np.asarray(record.get("local_permutation",list(range(d))))
        phases=np.asarray(restore_complex(record.get("local_phases",[1]*d)),complex)
        if not isinstance(name,str) or not name or name in names:
            raise ValueError("symmetry generator names must be nonempty and unique")
        names.add(name)
        if sites.shape!=(n,) or not np.array_equal(np.sort(sites),np.arange(n)):
            raise ValueError("symmetry sites must permute every cluster site")
        if permutation.shape!=(d,) or not np.array_equal(np.sort(permutation),np.arange(d)):
            raise ValueError("local_permutation must permute every retained basis state")
        if phases.shape!=(d,) or not np.all(np.isfinite(phases)) or np.max(abs(abs(phases)-1))>1e-10:
            raise ValueError("local_phases must have unit modulus")
        parsed.append((name,sites.astype(int),permutation.astype(int),phases))
    return parsed


def certify_generators(terms,d,generators,tolerance=1e-9):
    """Full-cluster certificates; identity energy offsets do not mask failure."""
    terms=canonical_local_supports(terms,d)
    norm=normalized_support_norm(terms,d)
    certificates=[]
    for name,sites,permutation,phases in generators:
        unitary=np.zeros((d,d),complex)
        unitary[permutation,np.arange(d)]=phases
        transformed=[]
        for support,h in terms:
            u=unitary if len(support)==1 else np.kron(unitary,unitary)
            transformed.append((tuple(int(sites[i]) for i in support),u@h@u.conj().T))
        difference=canonical_local_supports(terms+[(s,-h) for s,h in transformed],d)
        error=normalized_support_norm(difference,d)/max(norm,np.finfo(float).tiny)
        if error>tolerance:
            raise ValueError("symmetry generator %s does not commute with the full Hamiltonian (relative error %.3g)"%(name,error))
        certificates.append({"name":name,"status":"conserved","scope":"full_cluster",
            "method":"canonical-support-unitary-covariance","relative_error":error})
    return certificates


def product_action(states,codes,d,generator):
    """Action in a selected product basis, without expansion to d**N."""
    name,sites,permutation,phases=generator
    n=states.shape[1]
    powers=state_powers(n,d)
    targets=np.empty(len(states),int)
    factors=np.ones(len(states),complex)
    inverse=np.argsort(sites)
    for start in range(0,len(states),32768):
        stop=min(len(states),start+32768)
        current=states[start:stop]
        mapped=permutation[current[:,inverse]]
        destination=mapped@powers
        positions=np.searchsorted(codes,destination)
        if np.any(positions>=len(codes)) or np.any(codes[np.minimum(positions,len(codes)-1)]!=destination):
            raise ValueError("symmetry generator %s does not preserve the selected charge sector"%name)
        targets[start:stop]=positions
        for i in range(n):
            factors[start:stop]*=phases[current[:,i]]
    return targets,factors


def spin_local_terms(system,spin):
    from quantum.ed_solver import _grouped_bonds
    d,m,up,_=spin_digit_data(spin)
    plus=np.diag(up[:-1],-1)
    matrices=[(plus+plus.T)/2,(plus-plus.T)/(2j),np.diag(m)]
    return [((i,j),sum(tensor[a,b]*np.kron(matrices[a],matrices[b])
                      for a in range(3) for b in range(3)))
            for (i,j),tensor in _grouped_bonds(system).items()]


def refine_spin_sector(hamiltonian,states,codes,sector,system,spin,spec,memory_mb):
    """Add a one-dimensional finite-group irrep to an Sz/momentum basis.

    Reject incompatible momentum stars instead of assigning reflection parity
    to a single generic k. The generic product solver handles non-Abelian rows.
    """
    d=int(round(2*spin+1))
    if not isinstance(spec,dict) or spec.get("characters") is None:
        raise ValueError("spin symmetry_sector currently requires generator characters; use the generic product-sector API for non-Abelian rows")
    generator_count=len(spec.get("generators",[]))
    preparation_bytes=(256+128*generator_count)*len(states)+64*system.site_count*d*d+64*len(system.source)*d**4
    check_memory(preparation_bytes,memory_mb,"spin finite-group preparation")
    generators=parse_generators(spec,system.site_count,d)
    certificates=certify_generators(spin_local_terms(system,spin),d,generators)
    rep,coeff=sector["rep_of"],sector["coeff"]
    active=np.flatnonzero(rep>=0)
    representative=np.full(sector["dimension"],len(states),int)
    np.minimum.at(representative,rep[active],active)
    actions=[]
    for generator in generators:
        target,phase=product_action(states,codes,d,generator)
        if not np.array_equal(rep>=0,rep[target]>=0):
            raise ValueError("symmetry generator does not preserve the selected momentum sector")
        destination=rep[target[representative]]
        factors=phase[representative]*coeff[representative]/coeff[target[representative]]
        if (not np.array_equal(rep[target[active]],destination[rep[active]]) or
            np.max(abs(phase[active]*coeff[active]-factors[rep[active]]*coeff[target[active]]),initial=0)>1e-9):
            raise ValueError("symmetry generator does not preserve the selected momentum sector; include its momentum star")
        actions.append((destination,factors))
    blocks,metadata=monomial_blocks(actions,[g[0] for g in generators],memory_mb=memory_mb,
        characters=restore_complex(spec["characters"]),max_order=spec.get("max_group_order"))
    if len(blocks)!=1:
        raise ArithmeticError("one-dimensional generator characters did not select exactly one irrep")
    label,q=blocks[0]
    if np.any(np.diff(q.indptr)>1):
        raise ArithmeticError("one-dimensional orbit projector has overlapping columns")
    mapping=np.full(q.shape[0],-1,int)
    weights=np.zeros(q.shape[0],complex)
    rows=np.flatnonzero(np.diff(q.indptr))
    mapping[rows]=q.indices[q.indptr[rows]]
    weights[rows]=q.data[q.indptr[rows]]
    new_rep=np.full(len(states),-1,int)
    new_coeff=np.zeros(len(states),complex)
    new_rep[active]=mapping[rep[active]]
    new_coeff[active]=coeff[active]*weights[rep[active]]
    reduced=(q.conj().T@hamiltonian@q).tocsr()
    residual=hamiltonian@q-q@reduced
    centered=hamiltonian-sparse.eye(hamiltonian.shape[0])*hamiltonian.diagonal().mean()
    error=sparse.linalg.norm(residual)/max(sparse.linalg.norm(centered),np.finfo(float).tiny)
    if error>1e-9:
        raise ArithmeticError("selected finite-group subspace is not invariant under the Hamiltonian")
    sector={**sector,"dimension":q.shape[1],"rep_of":new_rep,"coeff":new_coeff,
            "symmetry_sector":json_safe({"characters":spec["characters"],"irrep":label,
                "group":metadata,"certificates":certificates,"closure_error":error,
                "dimension_before":q.shape[0]})}
    estimate=max(preparation_bytes,metadata["estimated_peak_memory_bytes"]+128*len(states)+64*hamiltonian.nnz)
    return reduced,sector,estimate
