"""Finite-group projectors for general site-local unitary mixing.

G first applies U_i to source site i, then sends that factor to sites[i].
Only the selected product basis is materialized; a unitarity certificate rejects
leakage before it could be hidden by projection. Dense cost is explicit.
"""
import math
import numpy as np
from scipy import sparse
from quantum.finite_groups import check_memory,conjugacy_classes,character_table,split_isotypic
from quantum.discrete_sectors import parse_generators
from quantum.eigenstate_analysis import canonical_local_supports,normalized_support_norm
from research.contracts import restore_complex


def requires_general_action(spec):
    records=spec.get("generators") if isinstance(spec,dict) else None
    return isinstance(records,list) and any(isinstance(g,dict) and
        ("local_unitary" in g or "local_unitaries" in g) for g in records)


def _generators(spec,n,d,memory_mb):
    if not isinstance(spec,dict) or set(spec)-{"generators","characters","irrep","resolve_rows","max_group_order"}:
        raise ValueError("symmetry_sector requires generators and optional characters or irrep")
    records=spec.get("generators")
    if not isinstance(records,list) or not records:
        raise ValueError("symmetry_sector generators must be a nonempty list")
    check_memory(128*n*d*d*len(records),memory_mb,"local mixing matrices")
    names=set();out=[]
    for record in records:
        if not isinstance(record,dict) or set(record)-{"name","sites","local_unitary","local_unitaries","local_permutation","local_phases"}:
            raise ValueError("unknown mixed symmetry generator fields")
        name=record.get("name")
        if not isinstance(name,str) or not name or name in names:
            raise ValueError("symmetry generator names must be nonempty and unique")
        names.add(name)
        sites=np.asarray(record.get("sites",list(range(n))))
        if sites.shape!=(n,) or not np.array_equal(np.sort(sites),np.arange(n)):
            raise ValueError("symmetry sites must permute every cluster site")
        mixed="local_unitary" in record or "local_unitaries" in record
        if mixed:
            if ("local_unitary" in record and "local_unitaries" in record) or any(k in record for k in ("local_permutation","local_phases")):
                raise ValueError("choose one local unitary representation per generator")
            raw=([record["local_unitary"]]*n if "local_unitary" in record else record["local_unitaries"])
            matrices=np.asarray(restore_complex(raw),complex)
            if matrices.shape!=(n,d,d) or not np.all(np.isfinite(matrices)):
                raise ValueError("local unitary matrices must have shape (site_count,local_dim,local_dim)")
            if any(np.linalg.norm(u.conj().T@u-np.eye(d),ord=2)>1e-10 for u in matrices):
                raise ValueError("local symmetry matrix must be unitary")
        else:
            _,_,permutation,phases=parse_generators({"generators":[record]},n,d)[0]
            u=np.zeros((d,d),complex);u[permutation,np.arange(d)]=phases
            matrices=np.repeat(u[None,:,:],n,axis=0)
        out.append((name,sites.astype(int),matrices))
    return out


def _outside_amplitude(states,generator):
    """Positive outside probability, without subtracting nearly equal norms.

    Each source product vector remains a product after this operation. A trie
    partitions its output configurations by the first absent selected-basis
    prefix. Summing those disjoint positive masses gives the leakage Frobenius
    norm, an upper bound on its operator norm, without enumerating d**N.
    """
    _,sites,matrices=generator
    size,n=states.shape;d=matrices.shape[1]
    if size==d**n:return 0.
    children=[{}]
    for digits in states:
        node=0
        for digit in digits:
            digit=int(digit)
            if digit not in children[node]:
                children[node][digit]=len(children);children.append({})
            node=children[node][digit]
    inverse=np.argsort(sites);outside=[]
    for source in states:
        probabilities=[abs(matrices[i][:,source[i]])**2 for i in inverse]
        stack=[(0,0,1.)];lost=[]
        while stack:
            node,level,weight=stack.pop()
            if level==n:continue
            branches=children[node];p=probabilities[level]
            lost.append(weight*math.fsum(float(p[k]) for k in range(d) if k not in branches))
            for digit,child in branches.items():
                new=weight*float(p[digit])
                if new:stack.append((child,level+1,new))
        outside.append(math.fsum(lost))
    return math.sqrt(math.fsum(outside))


def _action(states,generator,memory_mb):
    name,sites,matrices=generator
    size,n=states.shape
    check_memory(96*size**2+1024*size*n,memory_mb,"selected-basis mixing action")
    leakage=_outside_amplitude(states,generator)
    if leakage>1e-9:
        raise ValueError("symmetry generator %s does not preserve the selected charge basis (outside amplitude %.3g)"%(name,leakage))
    action=np.ones((size,size),complex)
    for i in range(n):
        action*=matrices[i][states[:,sites[i]][:,None],states[:,i][None,:]]
    error=np.linalg.norm(action.conj().T@action-np.eye(size),ord='fro')/max(1,np.sqrt(size))
    if error>1e-8:
        raise ValueError("symmetry generator %s does not preserve the selected charge basis (unitarity error %.3g)"%(name,error))
    return action,error,leakage


def _closure(actions,memory_mb,max_order):
    n=len(actions[0]);elements=[np.eye(n,dtype=complex)]
    depths=[0]
    # Group relations are assessed at multiplication-roundoff scale, not at a
    # user/physics tolerance that could erase a small but resolvable phase.
    roundoff=16*np.finfo(float).eps*max(1,np.sqrt(n))
    def index(matrix,depth):
        return next((i for i,g in enumerate(elements)
            if np.max(abs(matrix-g))<=roundoff*max(1,depth+depths[i])),None)
    for action in actions:
        distance=np.max(abs(action-elements[0]))
        if 0<distance<=roundoff:
            raise ValueError("symmetry generator is unresolved from identity at arithmetic precision; provide an exact identity or a resolved finite action")
    cursor=0
    while cursor<len(elements):
        for action in actions:
            product=elements[cursor]@action
            depth=depths[cursor]+1
            if index(product,depth) is None:
                size=len(elements)+1
                check_memory((64*size+256)*n*n+128*size*size,memory_mb,"dense finite-group closure")
                if max_order is not None and size>max_order:
                    raise ValueError("symmetry group larger than %s elements"%max_order)
                elements.append(product);depths.append(depth)
        cursor+=1
    order=len(elements)
    table=np.empty((order,order),int)
    for i,a in enumerate(elements):
        for j,b in enumerate(elements):
            k=index(a@b,depths[i]+depths[j])
            if k is None:
                raise ValueError("local mixing generators do not form a numerically closed finite group")
            table[i,j]=k
    labels=np.arange(order)
    if (not np.array_equal(table[0],labels) or not np.array_equal(table[:,0],labels) or
        any(not np.array_equal(np.sort(row),labels) for row in table) or
        any(not np.array_equal(np.sort(column),labels) for column in table.T)):
        raise ValueError("finite-group closure is unresolved at arithmetic precision (identity or inverse failure)")
    for i in range(order):
        for j in range(order):
            if not np.array_equal(table[table[i,j]],table[i,table[j]]):
                raise ValueError("finite-group closure is unresolved at arithmetic precision (associativity failure)")
    return elements,table,[index(a,1) for a in actions],roundoff*max(1,3*max(depths))


def mixed_blocks(terms,states,codes,d,spec,*,memory_mb=512):
    size,n=states.shape
    count=len(spec.get("generators",[]))
    estimate=128*size**2*(2+count)+256*n*d*d*count+1024*size*n
    check_memory(estimate,memory_mb,"general mixing representation workspace")
    generators=_generators(spec,n,d,memory_mb)
    max_order=spec.get("max_group_order")
    if max_order is not None and (isinstance(max_order,bool) or not isinstance(max_order,(int,float)) or not np.isfinite(max_order) or int(max_order)!=max_order or max_order<1):
        raise ValueError("max_group_order must be a positive integer or None")
    resolve=spec.get("resolve_rows",True)
    if not isinstance(resolve,bool):raise ValueError("resolve_rows must be boolean")
    diagnostic=canonical_local_supports(terms,d)
    norm=normalized_support_norm(diagnostic,d)
    actions=[];certificates=[]
    for generator in generators:
        name,sites,matrices=generator
        transformed=[]
        for support,h in diagnostic:
            u=matrices[support[0]] if len(support)==1 else np.kron(matrices[support[0]],matrices[support[1]])
            transformed.append((tuple(int(sites[i]) for i in support),u@h@u.conj().T))
        difference=canonical_local_supports(diagnostic+[(s,-h) for s,h in transformed],d)
        error=normalized_support_norm(difference,d)/max(norm,np.finfo(float).tiny)
        if error>1e-9:
            raise ValueError("symmetry generator %s does not commute with the full Hamiltonian (relative error %.3g)"%(name,error))
        action,closure,leakage=_action(states,generator,memory_mb)
        actions.append(action)
        certificates.append({"name":name,"status":"conserved","scope":"full_cluster",
            "method":"canonical-support-general-unitary-covariance","relative_error":error,
            "selected_basis_unitarity_error":closure,
            "outside_sector_frobenius_amplitude":leakage})
    elements,table,indices,closure_tolerance=_closure(actions,memory_mb,max_order)
    order=len(elements);classes,inv=conjugacy_classes(table)
    estimate=max(estimate,16*size**2*(2*order+24+count)+24*len(classes)**3+256*order**2)
    check_memory(estimate,memory_mb,"dense finite-group character projectors")
    chars,dims,class_of=character_table(table,classes,inv,memory_mb=memory_mb)
    names=[g[0] for g in generators]
    characters=restore_complex(spec.get("characters"));irrep=spec.get("irrep")
    if characters is not None and (not isinstance(characters,dict) or set(characters)!=set(names) or irrep is not None):
        raise ValueError("characters must specify every generator, without an irrep index")
    if irrep is not None and (isinstance(irrep,bool) or not isinstance(irrep,(int,float)) or not np.isfinite(irrep) or int(irrep)!=irrep or not 0<=irrep<len(dims)):
        raise ValueError("irrep must be an index in the reported character table")
    out=[];estimate_peak=estimate
    for mu,dim in enumerate(dims):
        dim=int(round(dim))
        gen_chars={name:complex(chars[mu,class_of[g]]) for name,g in zip(names,indices)}
        if irrep is not None and mu!=irrep:continue
        if characters is not None and (dim!=1 or any(not np.isfinite(complex(characters[name])) or abs(gen_chars[name]-complex(characters[name]))>1e-8 for name in names)):continue
        p=sum((dim/order*np.conj(chars[mu,class_of[g]])*u for g,u in enumerate(elements)),np.zeros((size,size),complex))
        if np.linalg.norm(p-p.conj().T)>1e-8*max(1,np.linalg.norm(p)):
            raise ArithmeticError("mixed-unitary character projector is not Hermitian")
        values,vectors=np.linalg.eigh((p+p.conj().T)/2)
        if np.max(np.minimum(abs(values),abs(values-1)),initial=0)>1e-8:
            raise ArithmeticError("mixed-unitary character projector is not idempotent")
        q=sparse.csr_matrix(vectors[:,values>.5]);width=q.shape[1]
        if not width:continue
        if width%dim:raise ArithmeticError("nonintegral irrep multiplicity")
        label={"irrep_index":mu,"irrep_dimension":dim,"generator_characters":gen_chars}
        if resolve and dim>1:
            row_work=16*(4*size*width+(5*order+12)*width**2+6*order*dim**4)
            check_memory(estimate+row_work,memory_mb,"general-unitary irrep row workspace")
            peak=estimate+row_work
            blocks=[q[:,i:i+1] for i in range(dim)] if width==dim else split_isotypic(q,elements,dim,memory_mb=memory_mb)
            out.extend(({**label,"row":i},qi) for i,qi in enumerate(blocks))
        else:
            peak=estimate;out.append((label,q))
        # Keep the base estimate separate from the transient peak.
        estimate_peak=max(estimate_peak,peak)
    if characters is None and irrep is None and sum(q.shape[1] for _,q in out)!=size:
        raise ArithmeticError("mixed-unitary decomposition does not cover the selected basis")
    if not out:raise ValueError("selected symmetry sector is empty or characters are incompatible")
    metadata={"order":order,"representation":"general local unitary image on selected product basis",
        "generator_names":names,"generator_indices":indices,"conjugacy_classes":classes,
        "characters":chars.tolist(),"irrep_dimensions":np.rint(dims).astype(int).tolist(),
        "estimated_peak_memory_bytes":estimate_peak,"selected_basis_dimension":size,
        "maximum_group_comparison_roundoff":closure_tolerance}
    return out,metadata,certificates
