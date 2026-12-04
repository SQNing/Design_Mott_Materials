# Complete-matrix thermal purification. Physical-major, ancilla-minor sites.
using ITensors, ITensorMPS, JSON3, LinearAlgebra, Random
include("local_matrix_products.jl")
include("charge_mps.jl")
include("thermal_checkpoint.jl")
const THERMAL_OPERATORS = Dict{String,Matrix}()
function ITensors.op(::OpName{name}, ::SiteType"ThermalPurified", s::Index) where {name}
    key=String(name)
    haskey(THERMAL_OPERATORS,key) || return nothing
    return op(THERMAL_OPERATORS[key],s)
end

function decode_matrix(record;real_only=false)
    if real_only
        all(all(iszero,row) for row in record.imag) || error("real arithmetic would discard complex matrix entries")
        return Float64[record.real[i][j] for i in eachindex(record.real),j in eachindex(record.real[1])]
    end
    return ComplexF64[record.real[i][j]+im*record.imag[i][j]
        for i in eachindex(record.real),j in eachindex(record.real[1])]
end
complex_record(z)=Dict("real"=>real(z),"imag"=>imag(z))

function build_mpo(terms,sites,dims;real_only=false)
    empty!(THERMAL_OPERATORS)
    os=OpSum();count=0
    for (k,term) in enumerate(terms)
        indices=Int.(term.sites).+1
        matrix=decode_matrix(term.matrix;real_only=real_only)
        local_matrix_products(matrix, dims[indices]) do factors
            count+=1
            product=Any[1.0]
            for (j,factor) in enumerate(factors)
                name="Product_$(count)_$(j)";d=dims[indices[j]]
                THERMAL_OPERATORS[name]=kron(factor,Matrix{eltype(matrix)}(I,d,d))
                append!(product,[name,indices[j]])
            end
            os+=Tuple(product)
        end
    end
    if count==0
        return zero_mpo(sites)
    end
    result=MPO(os,sites;cutoff=0.)
    empty!(THERMAL_OPERATORS)
    return result
end

function bell_product(sites,dims; element_type=ComplexF64)
    psi=MPS(sites,fill(1,length(sites)))
    for i in eachindex(sites)
        indices=collect(inds(psi[i]));tensor=ITensor(element_type,indices...)
        for a in 1:dims[i]
            coordinates=[index=>(index==sites[i] ? (a-1)*dims[i]+a : 1) for index in indices]
            tensor[coordinates...]=1/sqrt(dims[i])
        end
        psi[i]=tensor
    end
    normalize!(psi)
    return psi
end

function make_gate(term,sites,dims,coeff,charge;real_only=false)
    indices=Int.(term.sites).+1
    h=decode_matrix(term.matrix;real_only=real_only)
    groups=Dict{Tuple,Vector{Int}}()
    for row in 1:size(h,1)
        digit=row-1;labels=zeros(Int,isnothing(charge) ? 0 : length(charge.names))
        for i in reverse(indices)
            local_digit=mod(digit,dims[i])+1;digit=div(digit,dims[i])
            !isnothing(charge) && (labels .+= Int.(charge.site_charges[i][local_digit]))
        end
        push!(get!(groups,Tuple(labels),Int[]),row)
    end
    blocks=[(rows,eigen(Hermitian(h[rows,rows]))) for rows in values(groups)]
    anchor=minimum(minimum(spectrum.values) for (_,spectrum) in blocks)
    # Local anchors prevent exponential overflow; their exact scalar factors
    # enter log normalization below. Exponentiate each exact charge block
    # separately so a dense degenerate eigensolver cannot mix sectors.
    matrix=zeros(eltype(h),size(h))
    for (rows,spectrum) in blocks
        matrix[rows,rows]=spectrum.vectors*Diagonal(exp.(-coeff*(spectrum.values.-anchor)))*spectrum.vectors'
    end
    tensor_indices=vcat([prime(sites[i]) for i in indices],[dag(sites[i]) for i in indices])
    tensor=ITensor(eltype(h),tensor_indices...)
    physical_dims=dims[indices];shape=Tuple(vcat(physical_dims,physical_dims))
    for coordinates in CartesianIndices(shape)
        digits=Tuple(coordinates);count=length(indices)
        row=1;col=1
        for k in 1:count
            row=(row-1)*physical_dims[k]+digits[k]
            col=(col-1)*physical_dims[k]+digits[count+k]
        end
        iszero(matrix[row,col]) && continue
        for ancilla in CartesianIndices(Tuple(physical_dims))
            values=vcat([(digits[k]-1)*physical_dims[k]+ancilla[k] for k in 1:count],
                [(digits[count+k]-1)*physical_dims[k]+ancilla[k] for k in 1:count])
            tensor[(tensor_indices[k]=>values[k] for k in eachindex(values))...]=matrix[row,col]
        end
    end
    return (gate=tensor,indices=sort(indices),log_scale=-2*coeff*anchor)
end

function record_norm_check(expected,observed,maxdiscard,cumulative,consistency)
    expected>0 && isfinite(expected) || error("invalid pre-truncation norm; reduce mps_beta_step")
    observed>0 && isfinite(observed) || error("invalid truncated norm; refine step or bond controls")
    discard=max(0.,(expected-observed)/expected)
    return max(maxdiscard,discard),cumulative+discard,max(consistency,max(0.,(observed-expected)/expected))
end

function swap_adjacent!(psi,j,chi,cutoff;ortho="right",timing=nothing)
    started=time_ns()
    orthogonalize!(psi,j)
    phi=psi[j]*psi[j+1]
    expected=norm(phi)^2
    s_next=siteind(psi,j+1)
    u_inds=j>1 ? [linkind(psi,j-1),s_next] : [s_next]
    U,S,V=svd(phi,u_inds...;cutoff=cutoff,maxdim=chi,lefttags=tags(linkind(psi,j)))
    if ortho=="right"
        psi[j]=U;psi[j+1]=S*V
        ITensorMPS.setleftlim!(psi,j);ITensorMPS.setrightlim!(psi,j+2)
        oc=j+1
    else
        psi[j]=U*S;psi[j+1]=V
        ITensorMPS.setleftlim!(psi,j-1);ITensorMPS.setrightlim!(psi,j+1)
        oc=j
    end
    observed=norm(psi[oc])^2
    maxdiscard,cumulative,consistency=record_norm_check(expected,observed,0.,0.,0.)
    psi[oc]./=sqrt(observed)
    !isnothing(timing) && (timing["site_moves"]+=(time_ns()-started)/1e9)
    return log(observed),maxdiscard,cumulative,consistency
end

function apply_contiguous_gate!(psi,gate,active,chi,cutoff;ortho="right",timing=nothing)
    maxdiscard=0.;cumulative=0.;consistency=0.
    started=time_ns()
    p=first(active)
    orthogonalize!(psi,p)
    if length(active)==1
        evolved=apply(gate.gate,psi[p])
        expected=norm(evolved)^2
        !isnothing(timing) && (timing["local_contraction"]+=(time_ns()-started)/1e9)
        maxdiscard,cumulative,consistency=record_norm_check(expected,expected,0.,0.,0.)
        psi[p]=evolved./sqrt(expected)
        return log(expected)+gate.log_scale,maxdiscard,cumulative,consistency
    end
    phi=psi[p]*psi[p+1]
    evolved=apply(gate.gate,phi)
    expected=norm(evolved)^2
    !isnothing(timing) && (timing["local_contraction"]+=(time_ns()-started)/1e9)
    started=time_ns()
    rb_ortho=(ortho=="right") ? "left" : "right"
    replacebond!(psi,p,evolved;cutoff=cutoff,maxdim=chi,ortho=rb_ortho,normalize=false)
    oc=(ortho=="right") ? (p+1) : p
    observed=norm(psi[oc])^2
    maxdiscard,cumulative,consistency=record_norm_check(expected,observed,0.,0.,0.)
    psi[oc]./=sqrt(observed)
    !isnothing(timing) && (timing["factorization"]+=(time_ns()-started)/1e9)
    return log(observed)+gate.log_scale,maxdiscard,cumulative,consistency
end

function apply_long_gate!(psi,gate,chi,cutoff;timing=nothing)
    indices=gate.indices
    left,right=indices[1],indices[2]
    log_delta=0.;maxdiscard=0.;cumulative=0.;consistency=0.
    # Move site at `right` leftwards to `left+1` via adjacent swaps.
    for pos in (right-1):-1:(left+1)
        dl,md,cs,nc=swap_adjacent!(psi,pos,chi,cutoff;ortho="left",timing=timing)
        log_delta+=dl;maxdiscard=max(maxdiscard,md);cumulative+=cs;consistency=max(consistency,nc)
    end
    dl,md,cs,nc=apply_contiguous_gate!(psi,gate,[left,left+1],chi,cutoff;ortho="right",timing=timing)
    log_delta+=dl;maxdiscard=max(maxdiscard,md);cumulative+=cs;consistency=max(consistency,nc)
    # Restore site from `left+1` back to `right`.
    for pos in (left+1):(right-1)
        dl,md,cs,nc=swap_adjacent!(psi,pos,chi,cutoff;ortho="right",timing=timing)
        log_delta+=dl;maxdiscard=max(maxdiscard,md);cumulative+=cs;consistency=max(consistency,nc)
    end
    return log_delta,maxdiscard,cumulative,consistency
end

function apply_swap_layer!(psi,swaps,chi,cutoff;direction=:ltr,timing=nothing)
    log_delta=0.;maxdiscard=0.;cumulative=0.;consistency=0.
    ordered=(direction==:ltr) ? swaps : reverse(swaps)
    ortho=(direction==:ltr) ? "right" : "left"
    for pos in ordered
        dl,md,cs,nc=swap_adjacent!(psi,pos,chi,cutoff;ortho=ortho,timing=timing)
        log_delta+=dl;maxdiscard=max(maxdiscard,md);cumulative+=cs;consistency=max(consistency,nc)
    end
    return log_delta,maxdiscard,cumulative,consistency
end

function apply_contiguous_layer!(psi,entries,chi,cutoff;direction=:ltr,timing=nothing)
    log_delta=0.;maxdiscard=0.;cumulative=0.;consistency=0.
    ordered=(direction==:ltr) ? entries : reverse(entries)
    ortho=(direction==:ltr) ? "right" : "left"
    for entry in ordered
        dl,md,cs,nc=apply_contiguous_gate!(psi,entry.gate,entry.active,chi,cutoff;ortho=ortho,timing=timing)
        log_delta+=dl;maxdiscard=max(maxdiscard,md);cumulative+=cs;consistency=max(consistency,nc)
    end
    return log_delta,maxdiscard,cumulative,consistency
end

function build_step_plan(terms,sites,dims,delta,charge;real_only=false)
    near_terms=Any[];nnn_a_terms=Any[];nnn_b_terms=Any[];long_terms=Any[]
    for term in terms
        idx=sort(Int.(term.sites).+1)
        if length(idx)==1 || idx[2]-idx[1]==1
            push!(near_terms,(term,idx))
        elseif length(idx)==2 && idx[2]-idx[1]==2
            if mod(idx[1]-1,4) in (0,1)
                push!(nnn_a_terms,(term,idx))
            else
                push!(nnn_b_terms,(term,idx))
            end
        else
            push!(long_terms,(term,idx))
        end
    end
    sort!(near_terms,by=x->(first(x[2]),last(x[2])))
    sort!(nnn_a_terms,by=x->first(x[2]))
    sort!(nnn_b_terms,by=x->first(x[2]))

    swaps_a=sort(unique([4*div(idx[1]-1,4)+2 for (_,idx) in nnn_a_terms]))
    swaps_b=sort(unique([4*div(idx[1]-3,4)+4 for (_,idx) in nnn_b_terms]))

    function active_after_swaps(idx,group)
        if group==:a
            # Swaps are at (4k+2, 4k+3): (4k+1,4k+3)->(4k+1,4k+2), (4k+2,4k+4)->(4k+3,4k+4)
            return mod(idx[1]-1,4)==0 ? [idx[1],idx[1]+1] : [idx[1]+1,idx[1]+2]
        else
            # Swaps are at (4k+4, 4k+5): (4k+3,4k+5)->(4k+3,4k+4), (4k+4,4k+6)->(4k+5,4k+6)
            return mod(idx[1]-1,4)==2 ? [idx[1],idx[1]+1] : [idx[1]+1,idx[1]+2]
        end
    end

    near_gates=[(gate=make_gate(t,sites,dims,delta/4,charge;real_only=real_only),active=idx) for (t,idx) in near_terms]
    # Check if middle layer can be fused into a single delta/2 pass (all active pairs distinct => mutually commuting).
    can_fuse_b=isempty(long_terms) && !isempty(nnn_b_terms) &&
        length(unique([active_after_swaps(idx,:b) for (_,idx) in nnn_b_terms]))==length(nnn_b_terms)
    can_fuse_a=isempty(long_terms) && isempty(nnn_b_terms) && !isempty(nnn_a_terms) &&
        length(unique([active_after_swaps(idx,:a) for (_,idx) in nnn_a_terms]))==length(nnn_a_terms)

    a_coeff=can_fuse_a ? delta/2 : delta/4
    b_coeff=can_fuse_b ? delta/2 : delta/4
    nnn_a_gates=[(gate=make_gate(t,sites,dims,a_coeff,charge;real_only=real_only),active=active_after_swaps(idx,:a))
                 for (t,idx) in nnn_a_terms]
    nnn_b_gates=[(gate=make_gate(t,sites,dims,b_coeff,charge;real_only=real_only),active=active_after_swaps(idx,:b))
                 for (t,idx) in nnn_b_terms]
    long_gates=[make_gate(t,sites,dims,delta/4,charge;real_only=real_only) for (t,_) in long_terms]

    return (near=near_gates,nnn_a=nnn_a_gates,swaps_a=swaps_a,fuse_a=can_fuse_a,
            nnn_b=nnn_b_gates,swaps_b=swaps_b,fuse_b=can_fuse_b,long=long_gates)
end

function evolve_step!(psi,plan,chi,cutoff;timing=nothing)
    log_delta=0.;maxdiscard=0.;cumulative=0.;consistency=0.;maxbond=maxlinkdim(psi)
    function accum(dl,md,cs,nc)
        log_delta+=dl;maxdiscard=max(maxdiscard,md);cumulative+=cs;consistency=max(consistency,nc)
        maxbond=max(maxbond,maxlinkdim(psi))
    end
    # Forward half-sweep
    !isempty(plan.near) && accum(apply_contiguous_layer!(psi,plan.near,chi,cutoff;direction=:ltr,timing=timing)...)
    if !isempty(plan.nnn_a)
        accum(apply_swap_layer!(psi,plan.swaps_a,chi,cutoff;direction=:ltr,timing=timing)...)
        accum(apply_contiguous_layer!(psi,plan.nnn_a,chi,cutoff;direction=:rtl,timing=timing)...)
        if !plan.fuse_a
            accum(apply_swap_layer!(psi,plan.swaps_a,chi,cutoff;direction=:ltr,timing=timing)...)
        else
            # Fused middle layer: restore immediately and finish step with reverse near.
            accum(apply_swap_layer!(psi,plan.swaps_a,chi,cutoff;direction=:ltr,timing=timing)...)
        end
    end
    if !isempty(plan.nnn_b)
        accum(apply_swap_layer!(psi,plan.swaps_b,chi,cutoff;direction=:ltr,timing=timing)...)
        accum(apply_contiguous_layer!(psi,plan.nnn_b,chi,cutoff;direction=:rtl,timing=timing)...)
        if plan.fuse_b
            accum(apply_swap_layer!(psi,plan.swaps_b,chi,cutoff;direction=:ltr,timing=timing)...)
        else
            accum(apply_swap_layer!(psi,plan.swaps_b,chi,cutoff;direction=:ltr,timing=timing)...)
        end
    end
    if !isempty(plan.long)
        for gate in plan.long
            accum(apply_long_gate!(psi,gate,chi,cutoff;timing=timing)...)
        end
        for gate in reverse(plan.long)
            accum(apply_long_gate!(psi,gate,chi,cutoff;timing=timing)...)
        end
    end
    # Backward half-sweep (reverse order for strict 2nd-order symmetry)
    if !isempty(plan.nnn_b) && !plan.fuse_b
        accum(apply_swap_layer!(psi,plan.swaps_b,chi,cutoff;direction=:rtl,timing=timing)...)
        accum(apply_contiguous_layer!(psi,plan.nnn_b,chi,cutoff;direction=:ltr,timing=timing)...)
        accum(apply_swap_layer!(psi,plan.swaps_b,chi,cutoff;direction=:rtl,timing=timing)...)
    end
    if !isempty(plan.nnn_a) && !plan.fuse_a
        accum(apply_swap_layer!(psi,plan.swaps_a,chi,cutoff;direction=:rtl,timing=timing)...)
        accum(apply_contiguous_layer!(psi,plan.nnn_a,chi,cutoff;direction=:ltr,timing=timing)...)
        accum(apply_swap_layer!(psi,plan.swaps_a,chi,cutoff;direction=:rtl,timing=timing)...)
    end
    !isempty(plan.near) && accum(apply_contiguous_layer!(psi,plan.near,chi,cutoff;direction=:rtl,timing=timing)...)
    return log_delta,maxdiscard,cumulative,consistency,maxbond
end

function one_run(payload,sites,H,observables,step_factor,chi,cutoff,run,versions;measure_samples=false)
    parameters=payload.parameters;dims=Int.(payload.local_dimensions)
    betas=sort(unique(Float64.(parameters.betas)))
    charge=get(payload,:charge_symmetry,nothing)
    real_only=get(payload,:arithmetic,"complex")=="real";T=real_only ? Float64 : ComplexF64
    state=read_checkpoint(payload,run,versions)
    resumed_steps=0
    if isnothing(state)
        psi=(!isnothing(charge) && charge.ensemble=="fixed_charge") ?
            canonical_bell(charge,sites,dims;element_type=T) : bell_product(sites,dims;element_type=T)
        state=Dict{String,Any}("psi"=>psi,"sites"=>sites,"lognorm"=>0.,"maxdiscard"=>0.,
            "cumulative"=>0.,"norm_consistency"=>0.,"maxbond"=>maxlinkdim(psi),
            "rows"=>Dict{Float64,Any}(),"steps_done"=>0,"beta_index"=>1,"interval_done"=>0,
            "complete"=>false,"rng"=>copy(Random.default_rng()),
            "timing"=>Dict(key=>0. for key in ("gate_build","site_moves","local_contraction","factorization","measurement","checkpoint")))
        write_checkpoint(payload,run,state,versions)
    else
        validate_checkpoint(state,payload,run,chi,step_factor,sites)
        copy!(Random.default_rng(),state["rng"]);resumed_steps=state["steps_done"]
    end
    psi=state["psi"];rows=state["rows"];timing=state["timing"]
    lognorm=state["lognorm"];maxdiscard=state["maxdiscard"];cumulative=state["cumulative"]
    norm_consistency=state["norm_consistency"];maxbond=state["maxbond"];steps_done=state["steps_done"]
    function save(beta_index,interval_done;complete=false)
        merge!(state,Dict("psi"=>psi,"lognorm"=>lognorm,"maxdiscard"=>maxdiscard,"cumulative"=>cumulative,
            "norm_consistency"=>norm_consistency,"maxbond"=>maxbond,"steps_done"=>steps_done,
            "beta_index"=>beta_index,"interval_done"=>interval_done,"complete"=>complete))
        started=time_ns();write_checkpoint(payload,run,state,versions)
        timing["checkpoint"]+=(time_ns()-started)/1e9
    end
    backend=String(get(parameters,:backend,"gate"))
    start_index=state["beta_index"]
    for beta_index in start_index:length(betas)
        beta=betas[beta_index];previous=beta_index==1 ? 0. : betas[beta_index-1]
        already=beta_index==start_index ? state["interval_done"] : 0
        if beta>previous
            if backend=="tdvp"
                # Imaginary time tau=beta/2: exp(-tau H) via TDVP.  The initial
                # thermal state is a product state (bond dimension 1), which
                # cannot represent the cross-chain long-range bond of a periodic
                # cluster: two-site TDVP then suffers tangent-space projection
                # starvation.  A few gate steps first grow the bond dimension,
                # after which TDVP converges (verified in e2e/verify_tdvp.py).
                tau=(beta-previous)/2
                steps=max(1,ceil(Int,tau/Float64(parameters.beta_step)))
                delta_beta=(beta-previous)/steps
                # Only the product initial state (bond dimension 1) needs the
                # gate warm-up; once the MPS is entangled, TDVP can take over.
                warmup=maxlinkdim(psi)==1 ? min(Int(get(parameters,:tdvp_warmup_steps,2)), max(0,steps-1)) : 0
                if warmup>0
                    plan=build_step_plan(payload.terms,sites,dims,delta_beta,charge;real_only=real_only)
                    for _ in 1:warmup
                        dl,discard,discarded_sum,consistency,step_bond=evolve_step!(psi,plan,chi,cutoff)
                        lognorm+=dl
                        maxdiscard=max(maxdiscard,discard);cumulative+=discarded_sum
                        norm_consistency=max(norm_consistency,consistency)
                        maxbond=max(maxbond,step_bond)
                    end
                end
                remaining=steps-warmup
                if remaining>0
                    psi=tdvp(H,-(remaining*delta_beta/2),psi;
                             time_step=-delta_beta/2,maxdim=chi,cutoff=cutoff,nsite=2)
                    # Mirror the gate path bookkeeping: the log partition
                    # function accumulates the log of the unnormalized norm^2.
                    lognorm+=2*log(norm(psi))
                    normalize!(psi)
                end
                maxbond=max(maxbond,maxlinkdim(psi))
                steps_done+=steps
            else
            coarse_steps=max(1,ceil(Int,(beta-previous)/Float64(parameters.beta_step)))
            steps=coarse_steps*step_factor;delta=(beta-previous)/steps
            started=time_ns()
            plan=build_step_plan(payload.terms,sites,dims,delta,charge;real_only=real_only)
            timing["gate_build"]+=(time_ns()-started)/1e9
            for step_index in (already+1):steps
                dl,discard,discarded_sum,consistency,step_bond=evolve_step!(psi,plan,chi,cutoff;timing=timing)
                lognorm+=dl
                maxdiscard=max(maxdiscard,discard);cumulative+=discarded_sum
                norm_consistency=max(norm_consistency,consistency)
                maxbond=max(maxbond,step_bond)
                steps_done+=1
                if !isnothing(checkpoint_path(payload,run)) && steps_done%Int(payload.runtime.checkpoint_interval)==0
                    save(beta_index,step_index)
                end
            end
            end
        end
        started=time_ns()
        energy=real(inner(psi',H,psi));second=real(inner(H,psi,H,psi))
        variance=second-energy^2
        roundoff=64*eps(Float64)*(abs(second)+energy^2)
        variance>=-roundoff || error("negative thermal energy variance beyond contraction roundoff")
        heat=beta^2*max(0.,variance)
        logz=Float64(payload.log_hilbert_dimension)+lognorm
        row=Dict("beta"=>beta,"energy_centered"=>energy,"heat_capacity"=>heat,
            "entropy"=>logz+beta*energy,"log_partition_function_centered"=>logz,
            "observables"=>Dict(name=>complex_record(inner(psi',operator,psi)) for (name,operator) in observables),
            "maximum_relative_discarded_norm"=>maxdiscard,"cumulative_relative_discarded_norm"=>cumulative,
            "maximum_norm_consistency_error"=>norm_consistency,"maximum_bond_dimension"=>maxbond,
            "moment_roundoff_bound"=>beta^2*roundoff,"tensor_storage"=>tensor_storage(psi,H),
            "state_element_types"=>sort(unique(string(eltype(t)) for t in psi)),
            "hamiltonian_element_types"=>sort(unique(string(eltype(t)) for t in H)))
        if real_only
            all(eltype(t)<:Real for t in psi) && all(eltype(t)<:Real for t in H) ||
                error("real arithmetic path unexpectedly allocated complex state/H tensors")
        end
        if measure_samples && Int(parameters.basis_samples)>0
            draws=[]
            orthogonalize!(psi,1)
            for _ in 1:Int(parameters.basis_samples)
                fused=sample(psi)
                push!(draws,[div(fused[i]-1,dims[i]) for i in eachindex(dims)])
            end
            row["basis_samples"]=draws
        end
        for key in ("energy_centered","heat_capacity","entropy","log_partition_function_centered")
            isfinite(row[key]) || error("nonfinite thermal moment; energy/temperature exceeds numerical range")
        end
        rows[beta]=row
        timing["measurement"]+=(time_ns()-started)/1e9
        save(beta_index+1,0;complete=beta_index==length(betas))
    end
    return Dict("parameters"=>Dict("beta_step_factor"=>step_factor,"maxdim"=>chi,"cutoff"=>cutoff,"steps"=>steps_done),
        "grid"=>[rows[Float64(beta)] for beta in parameters.betas],
        "execution"=>Dict("new_steps"=>steps_done-resumed_steps,"resumed_steps"=>resumed_steps,"cumulative_seconds"=>timing))
end

function calculate_locked(payload)
    Random.seed!(Int(payload.parameters.seed));dims=Int.(payload.local_dimensions)
    charge=get(payload,:charge_symmetry,nothing);versions=backend_versions()
    parameters=payload.parameters;chi=Int(parameters.maxdim);cutoff=Float64(parameters.cutoff)
    first_state=read_checkpoint(payload,1,versions)
    if isnothing(first_state)
        for i in 2:3
            p=checkpoint_path(payload,i)
            !isnothing(p) && isfile(p) && error("missing predecessor checkpoint")
        end
        sites=isnothing(charge) ? [Index(d*d,"Site,ThermalPurified,n=$(i)") for (i,d) in enumerate(dims)] :
            charge_sites(charge,dims,"ThermalPurified";purified=true)
    else
        validate_checkpoint(first_state,payload,1,chi,1)
        sites=first_state["sites"];first_state=nothing
    end
    H=build_mpo(payload.terms,sites,dims;real_only=get(payload,:arithmetic,"complex")=="real")
    observables=Dict(String(name)=>build_mpo(record.terms,sites,dims) for (name,record) in pairs(payload.observables))
    runs=[]
    for (run,(factor,bond,threshold,samples)) in enumerate(((1,chi,cutoff,false),(2,chi,cutoff,false),
        (2,Int(parameters.refined_maxdim),cutoff/10,true)))
        println(stderr,"purification: beta step /",factor,", maxdim=",bond,", cutoff=",threshold)
        push!(runs,one_run(payload,sites,H,observables,factor,bond,threshold,run,versions;measure_samples=samples))
    end
    return Dict("runs"=>runs,"versions"=>versions,"execution"=>Dict(
        "new_steps"=>sum(r["execution"]["new_steps"] for r in runs),
        "resumed_steps"=>sum(r["execution"]["resumed_steps"] for r in runs),
        "runs"=>[r["execution"] for r in runs],"checkpoint_dir"=>get(get(payload,:runtime,Dict()),:checkpoint_dir,nothing),
        "timing_scope"=>"cumulative measured backend regions, including prior checkpoints; regions exclude Julia startup and do not sum to process wall time"))
end

calculate(payload)=with_worker_lock(()->calculate_locked(payload),payload)

if abspath(PROGRAM_FILE)==@__FILE__
    payload=JSON3.read(read(ARGS[1],String))
    result=haskey(payload,:batch) ? [calculate(item) for item in payload.batch] : calculate(payload)
    println(JSON3.write(result))
end
