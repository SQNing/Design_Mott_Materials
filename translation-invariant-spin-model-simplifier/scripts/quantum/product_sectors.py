"""Charge and finite-group ED of explicitly supplied local multiplets.

Charges are integer labels in the supplied local basis, never inferred from
the number of states. Sparse assembly acts directly in the selected product
basis. The finite-group decomposition includes non-Abelian irrep rows.
"""
import math
from dataclasses import dataclass
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import ArpackError

from quantum.retained_operators import compile_retained_operators,integer,positive
from quantum.finite_groups import check_memory,monomial_blocks
from quantum.discrete_sectors import parse_generators,certify_generators,product_action
from quantum.eigenstate_analysis import (canonical_local_supports,normalized_support_norm,
                                        analysis_options)
from quantum.ed_sectors import state_powers
from quantum.ed_solver import _lowest_eigenpairs,requested_levels,dense_requested
from research.contracts import json_safe,restore_complex


def charge_labels(records,n,d,basis_count):
    if not isinstance(records,list):
        raise ValueError("charge_sectors must be a list of explicit charge definitions")
    names=set()
    arrays=[]
    totals=[]
    for record in records:
        if not isinstance(record,dict) or set(record)-{"name","local_values","values_by_basis","total"}:
            raise ValueError("charge sector requires name, local_values or values_by_basis, and total")
        name=record.get("name")
        if not isinstance(name,str) or not name or name in names:
            raise ValueError("charge names must be nonempty and unique")
        names.add(name)
        if ("local_values" in record)==("values_by_basis" in record):
            raise ValueError("supply exactly one of local_values and values_by_basis")
        raw=([record["local_values"]]*basis_count if "local_values" in record else record["values_by_basis"])
        if len(raw)!=basis_count or any(len(row)!=d for row in raw):
            raise ValueError("charge labels must specify every retained state at every basis site")
        def signed(value):
            if isinstance(value,bool) or not isinstance(value,(int,float)) or (isinstance(value,float) and not math.isfinite(value)) or int(value)!=value:
                raise ValueError("charge labels and totals must be integers; rescale fractional charges explicitly")
            return int(value)
        by_basis=[[signed(v) for v in row] for row in raw]
        arrays.append([by_basis[i%basis_count] for i in range(n)])
        totals.append(signed(record.get("total")))
    return arrays,tuple(totals)


def certify_charges(terms,d,charges,records,tolerance=1e-9):
    diagnostic=canonical_local_supports(terms,d)
    hnorm=normalized_support_norm(diagnostic,d)
    certificates=[]
    for values,record in zip(charges,records):
        forbidden=[]
        # Integer labels define equality of charge sectors exactly. Neither
        # their common origin nor an unused distant charge may weaken this
        # selection-rule check. Test H's forbidden transitions, not [H,Q]/||Q||.
        for sites,h in diagnostic:
            q=values[sites[0]]
            if len(sites)==2:
                q=[a+b for a in q for b in values[sites[1]]]
            mask=np.asarray([[a!=b for b in q] for a in q],bool)
            forbidden.append((sites,h*mask))
        error=normalized_support_norm(forbidden,d)/max(hnorm,np.finfo(float).tiny)
        if error>tolerance:
            raise ValueError("Hamiltonian does not conserve charge %s (relative forbidden-transition norm %.3g)"%(record["name"],error))
        certificates.append({"name":record["name"],"total":record["total"],"status":"conserved",
            "scope":"full_cluster","method":"canonical-support-forbidden-charge-transitions","relative_error":error})
    return certificates


def product_basis(n,d,charges,totals,memory_mb,*,count_only=False):
    """Count constrained states first, then enumerate only feasible prefixes.

    Suffix dynamic programming supports simultaneous charges and inequivalent
    basis sites. Its table size and boxed-integer basis storage are budgeted.
    """
    memory=memory_mb*1024**2
    bits=int(math.ceil(n*math.log2(d)))
    code_bytes=40+4*((bits+29)//30) if bits>63 else 8
    check_memory(n*(code_bytes+16*d*(len(charges)+1)),memory_mb,"charge basis metadata")
    per_state=16*n+8*code_bytes+512
    suffix=None
    if charges:
        k=len(charges)
        zero=(0,)*k
        prefix_min=[zero]
        prefix_max=[zero]
        for i in range(n):
            prefix_min.append(tuple(prefix_min[-1][a]+min(charges[a][i]) for a in range(k)))
            prefix_max.append(tuple(prefix_max[-1][a]+max(charges[a][i]) for a in range(k)))
        suffix=[None]*(n+1)
        suffix[n]={zero:1}
        entries=1
        for i in range(n-1,-1,-1):
            current={}
            for remaining,count in suffix[i+1].items():
                for digit in range(d):
                    q=tuple(remaining[a]+charges[a][i][digit] for a in range(k))
                    if all(prefix_min[i][a]<=totals[a]-q[a]<=prefix_max[i][a] for a in range(k)):
                        if q not in current:
                            entries+=1
                            check_memory(entries*(256+64*k),memory_mb,"charge counting tables")
                        current[q]=current.get(q,0)+count
            suffix[i]=current
        dimension=suffix[0].get(totals,0)
        table_bytes=entries*(256+64*k)
    else:
        if n>math.log(max(memory/per_state,1))/math.log(d):
            raise ValueError("product basis exceeds max_memory_mb before counting")
        dimension=d**n
        table_bytes=0
    if not dimension:
        raise ValueError("selected charge sector is empty")
    estimate=dimension*per_state+table_bytes+n*code_bytes
    check_memory(estimate,memory_mb,"selected product basis")
    if count_only:
        return dimension,int(estimate)
    dtype=np.min_scalar_type(d-1)
    states=np.empty((dimension,n),dtype=dtype)
    powers=state_powers(n,d)
    codes=np.empty(dimension,dtype=powers.dtype)
    path=np.empty(n,dtype=dtype)
    stack=[(0,totals,0,0)]
    row=0
    while stack:
        i,remaining,code,next_digit=stack.pop()
        if i==n:
            states[row]=path
            codes[row]=code
            row+=1
            continue
        for digit in range(next_digit,d):
            new=tuple(remaining[a]-charges[a][i][digit] for a in range(len(charges)))
            if suffix is not None and new not in suffix[i+1]:
                continue
            path[i]=digit
            stack.append((i,remaining,code,digit+1))
            stack.append((i+1,new,code*d+digit,0))
            break
    if row!=dimension:
        raise ArithmeticError("charge basis count/enumeration mismatch")
    return states,codes,int(estimate)


def product_matrix(terms,states,codes,d,memory_mb):
    """Exact P H P from complete local terms after a conservation certificate."""
    size,n=states.shape
    powers=state_powers(n,d)
    nonzeros=sum(int(np.max(np.count_nonzero(matrix,axis=0),initial=0))*size for _,matrix in terms)
    estimate=128*nonzeros+128*size+64*min(size,32768)*n
    check_memory(estimate,memory_mb,"selected sparse Hamiltonian assembly")
    result=sparse.csr_matrix((size,size),dtype=complex)
    for sites,matrix in terms:
        rr,cc=np.nonzero(matrix)
        rows,columns,data=[],[],[]
        for start in range(0,size,32768):
            stop=min(size,start+32768)
            local=np.zeros(stop-start,int)
            for site in sites:
                local=local*d+states[start:stop,site]
            for r,c in zip(rr,cc):
                columns_here=np.flatnonzero(local==c)+start
                if not len(columns_here):
                    continue
                delta=0
                r_digits=[]
                c_digits=[]
                a,b=int(r),int(c)
                for _ in sites:
                    r_digits.append(a%d); c_digits.append(b%d)
                    a//=d; b//=d
                for site,a,b in zip(sites,r_digits[::-1],c_digits[::-1]):
                    delta+=(a-b)*int(powers[site])
                destination=codes[columns_here]+delta
                positions=np.searchsorted(codes,destination)
                valid=positions<size
                positions=np.minimum(positions,size-1)
                valid &= codes[positions]==destination
                rows.append(positions[valid])
                columns.append(columns_here[valid])
                data.append(np.full(np.count_nonzero(valid),matrix[r,c],complex))
        if data:
            result+=sparse.csr_matrix((np.concatenate(data),(np.concatenate(rows),np.concatenate(columns))),shape=(size,size))
    result.sum_duplicates()
    if sparse.linalg.norm(result-result.conj().T)>1e-10*max(sparse.linalg.norm(result),np.finfo(float).tiny):
        raise ArithmeticError("selected Hamiltonian is not Hermitian")
    return result,estimate


def one_site_density(states,vector,d,site):
    # Group by the environment without allocating a d**N amplitude tensor.
    environments={}
    for digits,amplitude in zip(states,vector):
        key=tuple(int(x) for j,x in enumerate(digits) if j!=site)
        if key not in environments:
            environments[key]=np.zeros(d,complex)
        environments[key][int(digits[site])]=amplitude
    return sum((np.outer(v,v.conj()) for v in environments.values()),np.zeros((d,d),complex))


def prepare_product_ed(model,request,*,operators=None):
    from quantum.retained_ed import _SETTINGS
    unknown=set(request)-_SETTINGS-{"charge_sectors","symmetry_sector"}
    if unknown:
        raise ValueError("unsupported product-sector ED settings: "+",".join(sorted(unknown)))
    if any(request.get(key) is not None for key in ("spin","spin_length","sz_total","momentum")) or request.get("compare_sectors"):
        raise ValueError("retained product sectors require explicit charges/generators; spin is not inferred")
    if request.get("backend","python") not in {"python","auto"} or request.get("quantum_method",request.get("method","ed")) not in {"ed","exact_diagonalization","lanczos","arnoldi"}:
        raise ValueError("product-sector ED requires a Python ED method")
    if request.get("boundary","periodic")!="periodic":
        raise ValueError("product-sector ED currently compiles periodic finite cells")
    if request.get("dynamics"):
        raise ValueError("dynamics between charge sectors requires explicit target-sector operators")
    kinds=request.get("observables") or []
    if not isinstance(kinds,list) or set(kinds)-{"gaps","local_density_matrices"}:
        raise ValueError("product-sector observables currently include gaps and local_density_matrices")
    options=analysis_options(request,retained=True)
    if options and (options["charges"] or options["permutations"]):
        raise ValueError("product-sector analysis reports its certified sector charges/irreps; additional operator analysis requires the full-space ED route")
    only=request.get("eigenvalues_only",False)
    if not isinstance(only,bool) or only and (options is not None or set(kinds)-{"gaps"}):
        raise ValueError("eigenvalues_only must be boolean and cannot request state properties")
    positive(request.get("tolerance",1e-10),"tolerance")
    integer(request.get("maxiter",1000),"maxiter",1)
    integer(request.get("seed",0),"seed")
    memory=positive(request.get("max_memory_mb",512),"max_memory_mb")
    if operators is None:
        operators=compile_retained_operators(model,request.get("supercell_shape"),max_memory_mb=memory)
    n,d=operators.site_count,operators.local_dimension
    diagnostic_bytes=8*sum(matrix.nbytes for _,matrix in operators.terms)+256*n*d*d
    diagnostic_bytes+=operators.estimated_operator_bytes
    check_memory(diagnostic_bytes,memory,"full-Hamiltonian charge/symmetry certificate workspace")
    records=request.get("charge_sectors",[])
    if not isinstance(records,list):
        raise ValueError("charge_sectors must be a list")
    charge_preparation_bytes=diagnostic_bytes+256*n*d*len(records)
    check_memory(charge_preparation_bytes,memory,"charge label/certificate workspace")
    charges,totals=charge_labels(records,n,d,operators.basis_count)
    certificates=certify_charges(operators.terms,d,charges,records)
    remaining=memory-operators.estimated_operator_bytes/1024**2
    states,codes,basis_bytes=product_basis(n,d,charges,totals,remaining)
    remaining-=basis_bytes/1024**2
    h,assembly_bytes=product_matrix(operators.terms,states,codes,d,remaining)
    persistent=basis_bytes+operators.estimated_operator_bytes+24*h.nnz+8*len(states)
    group=None
    group_preparation_bytes=0
    if request.get("symmetry_sector") is not None:
        spec=request["symmetry_sector"]
        if not isinstance(spec,dict) or not isinstance(spec.get("generators"),list):
            raise ValueError("symmetry_sector requires a list of generators")
        group_preparation_bytes=persistent+diagnostic_bytes+256*(n+d+len(states))*len(spec["generators"])
        check_memory(group_preparation_bytes,memory,"finite-group action/certificate workspace")
        from quantum.mixed_symmetry import requires_general_action,mixed_blocks
        if requires_general_action(spec):
            blocks,group,mixed_certificates=mixed_blocks(operators.terms,states,codes,d,spec,
                memory_mb=memory-persistent/1024**2)
            certificates+=mixed_certificates
        else:
            generators=parse_generators(spec,n,d)
            certificates+=certify_generators(operators.terms,d,generators)
            actions=[product_action(states,codes,d,g) for g in generators]
            blocks,group=monomial_blocks(actions,[g[0] for g in generators],
                memory_mb=memory-persistent/1024**2,max_order=spec.get("max_group_order"),
                characters=restore_complex(spec.get("characters")),irrep=spec.get("irrep"),
                resolve_rows=spec.get("resolve_rows",True))
    else:
        blocks=[({},sparse.eye(len(states),format="csr",dtype=complex))]
    persistent+=sum(24*q.nnz+8*q.shape[0] for _,q in blocks)
    total_selected=sum(q.shape[1] for _,q in blocks)
    limit=request.get("max_dimension")
    if limit is not None:
        limit=integer(limit,"max_dimension",1)
        if any(q.shape[1]>limit for _,q in blocks):
            raise ValueError("an actual irrep block exceeds the user's max_dimension")
    output=0
    peak=max(charge_preparation_bytes,group_preparation_bytes,basis_bytes+assembly_bytes,
             group["estimated_peak_memory_bytes"]+persistent if group else persistent)
    for _,q in blocks:
        dim=q.shape[1]
        count=requested_levels(request.get("eigenvalues",2),dim)
        output+=count*(8192+1024*n*d*d if options or "local_density_matrices" in kinds else 256)
        work=(128*dim**2 if dense_requested(dim,count) else 64*dim*max(2*count+1,20))
        work+=96*len(states)*count+128*q.nnz+64*h.nnz
        if "local_density_matrices" in kinds:
            work+=len(states)*(256+64*n+32*d)+2048*n*d*d
        peak=max(peak,persistent+output+work)
    check_memory(peak,memory,"product-sector eigensolver and output")
    return {"operators":operators,"states":states,"codes":codes,"hamiltonian":h,
            "blocks":blocks,"group":group,"certificates":certificates,
            "estimated_workspace_bytes":int(peak),"options":options,"observables":kinds,
            "total_selected":total_selected}


def solve_product_ed(model,request,*,operators=None):
    prepared=prepare_product_ed(model,request,operators=operators)
    operators=prepared["operators"]
    h,states=prepared["hamiltonian"],prepared["states"]
    d,n=operators.local_dimension,operators.site_count
    offset=float(h.diagonal().real.mean())
    h=h-offset*sparse.eye(len(states),format="csr")
    norm=sparse.linalg.norm(h)
    records=[]
    block_results=[]
    complete=True
    converged=True
    dense=False
    orthogonality_max=0.
    only=request.get("eigenvalues_only",False)
    for label,q in prepared["blocks"]:
        reduced=(q.conj().T@h@q).tocsr()
        closure=sparse.linalg.norm(h@q-q@reduced)/max(norm,np.finfo(float).tiny)
        if closure>1e-8:
            raise ArithmeticError("irrep block is not invariant under the full selected-charge Hamiltonian")
        count=requested_levels(request.get("eigenvalues",2),q.shape[1])
        scalar=float(reduced[0,0].real)
        nonscalar=reduced-scalar*sparse.eye(q.shape[1],format="csr")
        nonscalar.eliminate_zeros()
        numerical_issue=None
        if nonscalar.nnz==0:
            values=np.full(count,scalar)
            vectors=np.zeros((q.shape[1],0 if only else count),complex)
            if not only:
                vectors[np.arange(count),np.arange(count)]=1
            method,products="scalar-identity",0
        else:
            try:
                values,vectors,method,products=_lowest_eigenpairs(reduced,count,
                    float(request.get("tolerance",1e-10)),int(request.get("maxiter",1000)),int(request.get("seed",0)),eigenvalues_only=only)
            except ArpackError as exc:
                values,vectors=np.zeros(0),np.zeros((q.shape[1],0),complex)
                method,products,numerical_issue="arpack-failure",None,str(exc)
        del nonscalar
        dense |= method=="dense-lapack"
        if not only and method!="dense-lapack" and len(values):
            u,s,_=np.linalg.svd(vectors,full_matrices=False)
            u=u[:,s>s[0]*1e-12]
            values,rotation=np.linalg.eigh(u.conj().T@(reduced@u))
            vectors=u@rotation
        residuals=[float(np.linalg.norm(reduced@vectors[:,j]-v*vectors[:,j])) for j,v in enumerate(values)] if not only else []
        orthogonality=float(np.linalg.norm(vectors.conj().T@vectors-np.eye(vectors.shape[1]))) if not only else 0.
        orthogonality_max=max(orthogonality_max,orthogonality)
        good=bool(len(values)==count and orthogonality<=1e-7 and max(residuals,default=0)<=max(1e-9,10*float(request.get("tolerance",1e-10))*norm))
        converged &= good
        full=good and len(values)==q.shape[1]
        complete &= full
        block_results.append({"label":json_safe(label),"dimension":q.shape[1],"closure_error":closure,
            "eigenvalues":(values+offset).tolist(),"spectrum_complete":full,"converged":good,
            "centered_eigenvalues":values.tolist(),"energy_offset":offset,
            "eigenvector_orthogonality_error":None if only else orthogonality,
            "numerical_issue":numerical_issue,
            "residual_norms":None if only else residuals,"method":method,"matrix_vector_products":products})
        for j,v in enumerate(values):
            entry={"centered_energy":float(v),"energy":float(v+offset),"block":len(block_results)-1,
                   "irrep":json_safe(label),"quantum_numbers":{r["name"]:r["total"] for r in request.get("charge_sectors",[])},
                   "residual_norm":None if only else residuals[j]}
            if not only and (prepared["options"] or prepared["observables"]):
                vector=q@vectors[:,j]
                entry["norm"]=float(np.vdot(vector,vector).real)
                if "local_density_matrices" in prepared["observables"]:
                    entry["properties"]={"local_density_matrices":{"sites":[
                        {"site":site,"matrix":json_safe(one_site_density(states,vector,d,site))} for site in range(n)]}}
            records.append(entry)
    records.sort(key=lambda r:r["centered_energy"])
    requested=requested_levels(request.get("eigenvalues",2))
    if requested is not None:
        records=records[:requested]
    values=[r["energy"] for r in records]
    for i,record in enumerate(records):
        record["index"]=i
    scope="full_hilbert_space" if prepared["total_selected"]==d**n else "selected_sector"
    analysis=None
    if prepared["options"]:
        groups=[]
        for i,r in enumerate(records):
            if not groups or abs(r["centered_energy"]-records[groups[-1][0]]["centered_energy"])>prepared["options"]["degeneracy_tolerance"]:
                groups.append([])
            groups[-1].append(i)
        group_records=[]
        ordered_certificate=all(b["method"] in {"dense-lapack","scalar-identity"} or b["spectrum_complete"] for b in block_results)
        for gi,indices in enumerate(groups):
            at_boundary=indices[-1]==len(records)-1 and len(records)<prepared["total_selected"]
            energy=records[indices[0]]["centered_energy"]
            block_cutoff=any(not b["spectrum_complete"] and b["centered_eigenvalues"] and
                b["centered_eigenvalues"][-1]<=energy+prepared["options"]["degeneracy_tolerance"] for b in block_results)
            group_records.append({"id":gi,"state_indices":indices,"returned_multiplicity":len(indices),
                "complete":bool(converged and ordered_certificate and not at_boundary and not block_cutoff),
                "touches_upper_spectrum_boundary":bool(at_boundary or block_cutoff),
                "completeness_scope":scope})
            for index in indices:
                records[index]["degeneracy_group"]=gi
        analyzed=[]
        for record in records:
            analyzed.append({**record,"energy_residual_norm":record["residual_norm"],
                "quantum_numbers":{name:{"expectation":value,"variance":0.,"sharp":True,
                    "good_quantum_number":bool(converged),"value":value if converged else None,
                    "eigenstate_residual_norm":0.} for name,value in record["quantum_numbers"].items()}})
        analysis={"schema_version":"eigenstate-analysis/v1","scope":scope,"state_count":len(records),
                  "states":analyzed,"degeneracy_groups":group_records,
                  "basis":"charge product states and certified finite-group irrep rows",
                  "certificates":prepared["certificates"]}
    observables=None
    if prepared["observables"]:
        static={"energy":{"total":values[0] if values else None,"per_site":values[0]/n if values else None}}
        if "gaps" in prepared["observables"]:
            static["gaps"]={"definition":"E[level]-E[0] across the selected charge/irrep blocks",
                "excitation_gaps":[r["centered_energy"]-records[0]["centered_energy"] for r in records[1:]]}
        if records:
            static.update(records[0].get("properties",{}))
        observables={"schema_version":"observables/v1","provenance":{"backend":"ed-retained-local",
            "cluster":{"supercell_shape":list(operators.shape),"site_count":n,"boundary":"periodic"},
            "sector":{"basis_kind":"charge+irrep"},"convergence":{"converged":bool(converged)},
            "state":"lowest returned eigenvector in the selected charge/irrep space"},
            "static":static,"dynamic":{"status":"deferred","reason":"explicit inter-sector actions required"}}
    return {"status":"ok" if converged else "inconclusive","method":"product-charge-irrep-ed",
        "local_dimension":d,"site_count":n,"supercell_shape":list(operators.shape),"boundary":"periodic",
        "hilbert_dimension":d**n,"sector":{"basis_kind":"charge+irrep" if prepared["group"] else "charge",
            "sector_dimension":prepared["total_selected"],"charge_basis_dimension":len(states),"hilbert_dimension":d**n,
            "charges":request.get("charge_sectors",[]),"certificates":prepared["certificates"]},
        "eigenvalues":values,"residual_norms":None if only else [r["residual_norm"] for r in records],
        "energy_per_site":values[0]/n if values else None,"converged":bool(converged),
        "eigenvector_orthogonality_error":None if only else orthogonality_max,
        "spectrum_complete":bool(complete and len(records)==prepared["total_selected"]),"spectrum_scope":scope,
        "eigenvectors_computed":not only,"dense_hamiltonian_allocated":bool(dense),"sector_dense_diagonalized":bool(dense),
        "blocks":block_results,"symmetry_group":json_safe(prepared["group"]),"eigenstate_analysis":analysis,
        "observables":observables,
        "state_labels":[{"energy":r["energy"],"quantum_numbers":r["quantum_numbers"],"irrep":r["irrep"]} for r in records],
        "ground_state_properties":records[0].get("properties") if records else None,
        "estimated_workspace_bytes":prepared["estimated_workspace_bytes"],"term_mapping":operators.term_mapping,
        "onsite_term_count":operators.onsite_term_count,"pair_term_count":operators.pair_term_count,
        "limitations":["Finite cluster only; charge and irrep labels are supplied and certified, not inferred.",
            "Returned levels are globally sorted across the selected irrep blocks; partial spectra do not complete multiplets.",
            "General additional operators/dynamics require explicit inter-sector actions; this path reports certified sector labels and local density matrices."]}


def solve_spin_irrep_ed(system,request):
    """General finite-group path for an explicitly specified physical spin."""
    from quantum.discrete_sectors import spin_local_terms
    from quantum.ed_sectors import spin_dimension
    from quantum.retained_operators import RetainedOperators
    spin=float(request["spin"])
    d=spin_dimension(spin)
    if request.get("momentum") is not None:
        raise ValueError("non-Abelian spin irreps require translation generators for the entire momentum star; omit momentum")
    memory=positive(request.get("max_memory_mb",512),"max_memory_mb")
    estimate=128*d**4*max(1,len(system.source))+128*system.site_count
    check_memory(estimate,memory,"spin local operator matrices")
    terms=spin_local_terms(system,spin)
    operators=RetainedOperators(d,tuple(system.shape),system.basis_count,system.site_count,terms,
        [{"source":i,"target":j,"operator_family":"full_spin_pair","instances":1} for (i,j),_ in terms],0,len(terms),estimate)
    converted={k:v for k,v in request.items() if k not in {"spin","spin_length","sz_total","momentum","task","assembly_chunk_size"}}
    charges=list(converted.get("charge_sectors",[]))
    if request.get("sz_total") is not None:
        target=2*float(request["sz_total"])
        if not np.isfinite(target) or target!=round(target):
            raise ValueError("sz_total must be an integer or half integer")
        charges.append({"name":"two_total_sz","local_values":[int(2*i-2*spin) for i in range(d)],"total":int(target)})
    converted["charge_sectors"]=charges
    result=solve_product_ed(None,converted,operators=operators)
    result["spin"]=spin
    result["method"]="spin-"+result["method"]
    if result["observables"]:
        result["observables"]["provenance"]["backend"]="ed-sparse-sector"
    return result
