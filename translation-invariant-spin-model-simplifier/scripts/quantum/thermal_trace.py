"""Complex-safe exact traces, random-phase TPQ, and Gibbs-basis measurements.

TPQ uses Hermitian Lanczos with two-pass full reorthogonalization. Reported
jackknife errors concern random trace vectors; Krylov errors are checked
separately by comparing nested spaces. Neither certifies an infinite lattice.
"""
import math
import numpy as np
from scipy.linalg import eigh_tridiagonal
from scipy.special import logsumexp
from quantum.retained_operators import integer,positive
from quantum.thermal_hamiltonian import ThermalHamiltonian,matrix_hamiltonian,_center_dense


def thermal_options(request):
    request=dict(request or {})
    allowed={"temperatures","betas","thermal_method","max_memory_mb","max_dimension","random_samples",
        "krylov_steps","krylov_tolerance","thermal_exact_threshold","basis_samples","return_probabilities","seed"}
    if set(request)-allowed:
        raise ValueError("unsupported thermal trace settings: "+",".join(sorted(set(request)-allowed)))
    if not isinstance(request.get("return_probabilities",False),bool):
        raise ValueError("return_probabilities must be a boolean")
    if "temperatures" in request and "betas" in request:
        raise ValueError("supply temperatures or betas, not both")
    if "betas" in request:
        betas=np.asarray(request["betas"],dtype=float)
        if betas.ndim!=1 or not len(betas) or not np.all(np.isfinite(betas)) or np.any(betas<0):
            raise ValueError("betas must be a nonempty finite nonnegative list")
    else:
        temperatures=[positive(t,"temperature") for t in request.get("temperatures",[])]
        if not temperatures:
            raise ValueError("supply a nonempty temperatures or betas grid")
        betas=1/np.asarray(temperatures)
        if not np.all(np.isfinite(betas)):
            raise ValueError("inverse temperature exceeds floating-point range")
    method=request.get("thermal_method","auto")
    if method not in {"auto","exact","tpq"}:
        raise ValueError("thermal_method must be auto, exact, or tpq")
    memory=positive(request.get("max_memory_mb",512),"max_memory_mb")*1024**2
    if not math.isfinite(memory):
        raise ValueError("max_memory_mb byte count exceeds floating-point range")
    return {"betas":betas,"method":method,"memory":memory,
        "samples":integer(request.get("random_samples",16),"random_samples",2),
        "steps":integer(request.get("krylov_steps",80),"krylov_steps",1),
        "tolerance":positive(request.get("krylov_tolerance",1e-9),"krylov_tolerance"),
        "exact_threshold":integer(request.get("thermal_exact_threshold",512),"thermal_exact_threshold",1),
        "basis_samples":integer(request.get("basis_samples",0),"basis_samples"),
        "probabilities":bool(request.get("return_probabilities",False)),
        "seed":integer(request.get("seed",0),"seed"),"request":request}


def thermal_workspace(h,options,observable_bytes=0,observable_count=0):
    d=h.dimension; nt=len(options["betas"])
    limit=options["request"].get("max_dimension")
    if limit is not None and d>integer(limit,"max_dimension",1):
        raise ValueError("thermal Hilbert space exceeds the user's max_dimension")
    k=min(options["steps"],d)
    output=nt*(4096*(observable_count+1)+options["basis_samples"]*128*(1+len(h.local_dimensions or ())))
    if options["probabilities"]:
        output+=128*nt*d
    need_prob=options["probabilities"] or options["basis_samples"]>0
    common=h.storage_bytes+observable_bytes+output+(32*nt*d if need_prob else 0)
    exact=common+192*d*d+128*d*(observable_count+1)
    tpq=common+64*d*(k+8)+256*k*k+128*nt*options["samples"]*(observable_count+8)
    method=options["method"]
    if method=="auto":
        method="exact" if d<=options["exact_threshold"] and exact<=options["memory"] else "tpq"
    estimate=exact if method=="exact" else tpq
    if estimate>options["memory"]:
        raise ValueError("%s thermal workspace exceeds max_memory_mb before allocation"%method)
    return method,int(estimate)


def _lanczos(operator,start,steps,absolute_breakdown_tolerance,hermiticity_roundoff=0.):
    dimension=len(start); count=min(steps,dimension)
    basis=np.empty((dimension,count),complex)
    alpha=[]; beta=[]; q=start/np.linalg.norm(start); previous=np.zeros_like(q)
    exhausted=False
    for i in range(count):
        basis[:,i]=q
        w=np.asarray(operator@q,dtype=complex).reshape(dimension)
        if not np.all(np.isfinite(w)):
            raise ValueError("Hamiltonian matvec returned nonfinite values")
        scale=np.linalg.norm(w)
        a=np.vdot(q,w)
        if abs(a.imag)>max(hermiticity_roundoff,1e-10*max(scale,np.finfo(float).tiny)):
            raise ValueError("Hamiltonian matvec is inconsistent with Hermiticity")
        alpha.append(float(a.real)); w-=a.real*q
        if i:
            w-=beta[-1]*previous
        active=basis[:,:i+1]
        for _ in range(2):
            w-=active@(active.conj().T@w)
        residual=float(np.linalg.norm(w))
        exhausted=residual<=min(absolute_breakdown_tolerance,
            64*np.finfo(float).eps*max(scale,np.finfo(float).tiny)) or i+1==dimension
        if exhausted or i+1==count:
            return np.asarray(alpha),np.asarray(beta),active,exhausted
        beta.append(residual); previous,q=q,w/residual
    raise AssertionError("empty Krylov space")


def _dense_operator(operator,dimension):
    matrix=np.empty((dimension,dimension),complex); unit=np.zeros(dimension,complex)
    for j in range(dimension):
        unit[j]=1; matrix[:,j]=operator@unit; unit[j]=0
    return matrix


def _center_black_box(h):
    """Subtract a measured diagonal origin, retaining a roundoff warning.

    Subtraction after an opaque matvec cannot recover precision already lost
    inside that matvec. Large origins therefore limit the convergence claim.
    The caller can supply a centered operator plus energy_offset to avoid this.
    """
    if h.metadata.get("hermiticity")!="user_declared":
        return h,0.
    from scipy.sparse.linalg import LinearOperator
    unit=np.zeros(h.dimension,complex); unit[0]=1
    first=np.asarray(h.operator@unit).reshape(-1)
    origin=float(first[0].real)
    if not np.all(np.isfinite(first)):
        raise ValueError("Hamiltonian matvec returned nonfinite values")
    def action(vector):
        vector=np.asarray(vector).reshape(-1)
        return h.operator@vector-origin*vector
    operator=LinearOperator(h.operator.shape,matvec=action,rmatvec=action,dtype=complex)
    centered=ThermalHamiltonian(operator,h.dimension,math.fsum((h.energy_offset,origin)),h.local_dimensions,
        h.storage_bytes,{**h.metadata,"matvec_subtracted_origin":origin})
    return centered,128*np.finfo(float).eps*abs(origin)


def _thermal_vector(alpha,beta,basis,inverse_temperature):
    if len(alpha)==1:
        values=alpha.copy(); vectors=np.ones((1,1))
    else:
        values,vectors=eigh_tridiagonal(alpha,beta,lapack_driver="stev")
    anchor=float(values[0])
    amplitudes=vectors@(np.exp(-.5*inverse_temperature*(values-anchor))*vectors[0,:])
    norm=float(np.linalg.norm(amplitudes))
    if norm==0 or not math.isfinite(norm):
        raise ValueError("thermal Krylov vector has an invalid norm")
    return basis@(amplitudes/norm),anchor,2*math.log(norm)


def _aggregate(anchors,lognorms,relative_energy,variances,observables,beta,dimension,reference):
    delta=anchors-reference
    logs=lognorms-beta*delta
    if not np.all(np.isfinite(logs)):
        raise ValueError("temperature/energy product exceeds floating-point range")
    normalization=float(logsumexp(logs))
    probabilities=np.exp(logs-normalization)
    energy_samples=relative_energy+delta
    energy=float(probabilities@energy_samples)
    fluctuation=float(probabilities@(variances+(energy_samples-energy)**2))
    lnz=math.log(dimension)+normalization-math.log(len(logs))
    return np.asarray([energy,beta**2*fluctuation,lnz+beta*energy,lnz,
                       *(probabilities@observables)],float)


def _record(value,error=0.):
    return {"value":float(value),"stderr":float(error)}


def _row(beta,values,errors,anchor,offset,names,observable_offsets):
    # Entropy and heat capacity are formed without the possibly huge scalar H offset.
    if not np.all(np.isfinite(values)) or not np.all(np.isfinite(errors)):
        raise ValueError("thermal moments exceed floating-point range")
    logz_center=float(values[3]-beta*anchor)
    physical_logz=float(values[3])-beta*math.fsum((anchor,offset))
    result={"beta":float(beta),"temperature":None if beta==0 else float(1/beta),
        "energy":_record(math.fsum((values[0],anchor,offset)),errors[0]),
        "energy_centered":_record(values[0]+anchor,errors[0]),
        "heat_capacity":_record(values[1],errors[1]),"entropy":_record(values[2],errors[2]),
        "log_partition_function_centered":_record(logz_center,errors[3]),
        "log_partition_function":None if not math.isfinite(physical_logz) else _record(physical_logz,errors[3]),
        "free_energy":None if beta==0 else _record(math.fsum((anchor,offset,-values[3]/beta)),errors[3]/beta),
        "observables":{name:{**_record(values[i+4]+observable_offsets[i],errors[i+4]),
            "centered_value":float(values[i+4]),"scalar_offset":observable_offsets[i]}
            for i,name in enumerate(names)}}
    return result


def _measurements(row,probabilities,options,dims,rng,method):
    if probabilities is None:
        return
    probabilities=np.maximum(np.asarray(probabilities,float),0)
    probabilities/=probabilities.sum()
    if options["probabilities"]:
        row["basis_probabilities"]=probabilities.tolist()
    if options["basis_samples"]:
        indices=rng.choice(len(probabilities),size=options["basis_samples"],p=probabilities)
        samples={"indices":indices.tolist(),"basis":"input computational basis",
            "distribution":"exact_gibbs_diagonal" if method=="exact" else "tpq_estimated_gibbs_diagonal",
            "independent_conditional_on_estimated_distribution":True}
        if dims:
            codes=indices.copy(); configurations=np.empty((len(indices),len(dims)),int)
            for i in reversed(range(len(dims))):
                configurations[:,i]=codes%dims[i]; codes//=dims[i]
            samples["configurations"]=configurations.tolist()
        row["basis_samples"]=samples


def thermal_trace(hamiltonian,request=None,*,observables=None):
    """Solve a finite Hermitian thermal problem without a positive-weight assumption.

    ``observables`` maps names to full Hermitian matrices or checked Hamiltonian
    operator descriptors. Samples measure the diagonal of the Gibbs density
    matrix in the supplied basis; they are not eigenstate samples.
    """
    options=thermal_options(request)
    h=hamiltonian if isinstance(hamiltonian,ThermalHamiltonian) else matrix_hamiltonian(
        hamiltonian,max_memory_mb=options["memory"]/1024**2)
    # Reject exponentially large work before constructing observable copies.
    thermal_workspace(h,options)
    operators={}
    for name,value in (observables or {}).items():
        if not isinstance(name,str) or not name:
            raise ValueError("thermal observable names must be nonempty strings")
        from scipy.sparse import issparse
        stored=sum(o.storage_bytes for o in operators.values())
        estimated=(value.storage_bytes if isinstance(value,ThermalHamiltonian) else
                   32*(value.nnz+h.dimension) if issparse(value) else 16*h.dimension**2)
        thermal_workspace(h,options,stored+estimated,len(operators)+1)
        op=value if isinstance(value,ThermalHamiltonian) else matrix_hamiltonian(
            value,max_memory_mb=(options["memory"]-stored-h.storage_bytes)/1024**2)
        if op.dimension!=h.dimension:
            raise ValueError("thermal observable dimension mismatch")
        operators[name]=op
    method,workspace=thermal_workspace(h,options,sum(o.storage_bytes for o in operators.values()),len(operators))
    rng=np.random.default_rng(options["seed"]); names=list(operators)
    d=h.dimension; betas=options["betas"]; need_prob=options["probabilities"] or options["basis_samples"]>0
    grid=[]; convergence={"krylov_converged":True,"checks":[],"roundoff_limited":False}
    effective_offset=h.energy_offset
    if method=="exact":
        dense=_dense_operator(h.operator,d)
        dense,numerical_shift,_=_center_dense(dense)
        effective_offset=math.fsum((h.energy_offset,numerical_shift))
        scale=float(np.max(abs(dense),initial=0.))
        if np.max(abs(dense-dense.conj().T),initial=0.)>1e-11*max(scale,np.finfo(float).tiny):
            raise ValueError("Hamiltonian matvec is inconsistent with Hermiticity")
        energies,vectors=np.linalg.eigh(dense); anchor=float(energies[0]); delta=energies-anchor
        obs_rows=[]; observable_offsets=[]
        for op in operators.values():
            if op.metadata.get("hermiticity")=="user_declared":
                local,shift,_=_center_dense(_dense_operator(op.operator,d))
                action=local@vectors
            else:
                action=op.operator@vectors; shift=0.
            obs_rows.append(np.real(np.sum(vectors.conj()*action,axis=0)))
            observable_offsets.append(math.fsum((op.energy_offset,shift)))
        obs=np.asarray(obs_rows).reshape(len(operators),d)
        for beta in betas:
            logs=-beta*delta; lnz=float(logsumexp(logs)); weights=np.exp(logs-lnz)
            mean=float(weights@delta)
            entropy=float(-np.sum(weights[weights>0]*(logs[weights>0]-lnz)))
            values=np.asarray([mean,beta**2*float(weights@(delta-mean)**2),entropy,lnz,*(obs@weights)])
            row=_row(beta,values,np.zeros_like(values),anchor,effective_offset,names,observable_offsets)
            probabilities=abs(vectors)**2@weights if need_prob else None
            _measurements(row,probabilities,options,h.local_dimensions,rng,method); grid.append(row)
        sampling={"random_state_samples":0,"trace":"complete spectrum","basis_samples_per_temperature":options["basis_samples"]}
    else:
        h,hamiltonian_roundoff=_center_black_box(h)
        effective_offset=h.energy_offset
        floors={"hamiltonian":hamiltonian_roundoff,"observables":{}}
        for name,op in list(operators.items()):
            operators[name],floors["observables"][name]=_center_black_box(op)
        observable_offsets=[op.energy_offset for op in operators.values()]
        absolute_tolerance=options["tolerance"]/max(1.,float(max(betas)))
        convergence["matvec_roundoff_floors"]=floors
        convergence["roundoff_limited"]=any(floor>absolute_tolerance for floor in
            [hamiltonian_roundoff,*floors["observables"].values()])
        if convergence["roundoff_limited"]:
            convergence["roundoff_note"]="Opaque matvec has a large scalar origin; supply a centered operator and energy_offset for resolvable differences."
        count=options["samples"]; nt=len(betas)
        anchors=np.empty((count,nt)); norms=np.empty((count,nt)); energy=np.empty((count,nt)); variance=np.empty((count,nt))
        observed=np.empty((count,nt,len(operators)))
        mixtures=np.zeros((nt,d)) if need_prob else None
        mixture_log=np.full(nt,-np.inf)
        for r in range(count):
            start=np.exp(2j*np.pi*rng.random(d))/math.sqrt(d)
            a,b,q,exhausted=_lanczos(h.operator,start,options["steps"],absolute_tolerance,hamiltonian_roundoff)
            previous=max(1,len(a)-max(1,len(a)//4))
            check={"sample":r,"krylov_dimension":len(a),"invariant_subspace_exhausted":bool(exhausted),"grid":[]}
            for ti,beta in enumerate(betas):
                psi,anchor,lnnorm=_thermal_vector(a,b,q,beta)
                vector_error=weight_error=0.
                if not exhausted and beta>0:
                    if len(a)==1:
                        vector_error=weight_error=float("inf")
                    else:
                        old,old_anchor,old_norm=_thermal_vector(a[:previous],b[:previous-1],q[:,:previous],beta)
                        vector_error=float(np.linalg.norm(psi-old))
                        weight_error=abs(lnnorm-old_norm-beta*(anchor-old_anchor))
                passed=vector_error<=options["tolerance"] and weight_error<=options["tolerance"]
                convergence["krylov_converged"] = bool(convergence["krylov_converged"] and passed)
                check["grid"].append({"beta":float(beta),"converged":bool(passed),
                    "normalized_vector_difference":None if not math.isfinite(vector_error) else vector_error,
                    "log_weight_difference":None if not math.isfinite(weight_error) else weight_error})
                acted=h.operator@psi-anchor*psi
                e=float(np.vdot(psi,acted).real)
                anchors[r,ti]=anchor; norms[r,ti]=lnnorm; energy[r,ti]=e
                variance[r,ti]=float(np.linalg.norm(acted-e*psi)**2)
                for oi,op in enumerate(operators.values()):
                    observed[r,ti,oi]=float(np.vdot(psi,op.operator@psi).real)
                if need_prob:
                    lw=lnnorm-beta*anchor
                    if not math.isfinite(lw):
                        raise ValueError("temperature/energy product exceeds floating-point range")
                    total=np.logaddexp(mixture_log[ti],lw)
                    mixtures[ti]*=np.exp(mixture_log[ti]-total)
                    mixtures[ti]+=np.exp(lw-total)*abs(psi)**2
                    mixture_log[ti]=total
            convergence["checks"].append(check)
        for ti,beta in enumerate(betas):
            reference=float(anchors[:,ti].min())
            arrays=(anchors[:,ti],norms[:,ti],energy[:,ti],variance[:,ti],observed[:,ti])
            values=_aggregate(*arrays,beta,d,reference)
            leave_one=np.asarray([_aggregate(*(np.delete(x,r,axis=0) for x in arrays),beta,d,reference)
                                  for r in range(count)])
            errors=np.sqrt((count-1)/count*np.sum((leave_one-leave_one.mean(axis=0))**2,axis=0))
            row=_row(beta,values,errors,reference,effective_offset,names,observable_offsets)
            _measurements(row,None if mixtures is None else mixtures[ti],options,h.local_dimensions,rng,method); grid.append(row)
        sampling={"random_state_samples":count,"trace":"independent complex random-phase vectors",
            "stderr":"delete-one jackknife of ratios of summed trace contributions",
            "basis_samples_per_temperature":options["basis_samples"],
            "temperature_errors_correlated":True,"seed":options["seed"]}
    return {"status":"ok" if convergence["krylov_converged"] and not convergence["roundoff_limited"] else "inconclusive",
        "schema_version":"thermodynamics/v1","method":method,"source":"generic_hermitian_thermal",
        "dimension":d,"energy_offset":effective_offset,"local_dimensions":h.local_dimensions,
        "estimated_workspace_bytes":workspace,"hamiltonian":h.metadata,"grid":grid,
        "sampling":sampling,"convergence":convergence,
        "definitions":{"units":"Hamiltonian energy units; k_B=1","beta":"inverse temperature",
            "energy_centered":"expectation of H minus energy_offset",
            "basis_samples":"measurements in the input computational basis; TPQ probabilities are estimated"},
        "limitations":["Finite Hilbert space; no thermodynamic-limit claim.",
            "TPQ jackknife errors describe random-state fluctuations, not bias or Krylov truncation; increase samples and steps.",
            "Nested Krylov comparisons are convergence diagnostics, not rigorous error bounds.",
            "Complex amplitudes avoid a positive-weight restriction; vector storage still grows with Hilbert dimension."]}
