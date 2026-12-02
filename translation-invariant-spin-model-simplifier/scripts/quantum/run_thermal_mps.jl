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

function make_gate(term,sites,dims,delta,charge;real_only=false)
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
    # Each half sweep evolves beta/4. Local anchors prevent exponential
    # overflow; their exact scalar factors enter log normalization below.
    # Exponentiate each exact charge block separately. A dense degenerate
    # eigensolver can otherwise introduce forbidden roundoff matrix elements.
    matrix=zeros(eltype(h),size(h))
    for (rows,spectrum) in blocks
        matrix[rows,rows]=spectrum.vectors*Diagonal(exp.(-delta/4*(spectrum.values.-anchor)))*spectrum.vectors'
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
    return (gate=tensor,indices=sort(indices),log_scale=-delta*anchor/2)
end

function checked_gate(psi,gate,chi,cutoff;timing=nothing)
    maxdiscard=0.;cumulative=0.;consistency=0.
    function check_norm(expected,observed)
        expected>0 && isfinite(expected) || error("invalid pre-truncation norm; reduce mps_beta_step")
        observed>0 && isfinite(observed) || error("invalid truncated norm; refine step or bond controls")
        discard=max(0.,(expected-observed)/expected)
        maxdiscard=max(maxdiscard,discard);cumulative+=discard
        consistency=max(consistency,max(0.,(observed-expected)/expected))
    end
    indices=gate.indices
    separated=length(indices)==2 && indices[2]-indices[1]>1
    if separated
        started=time_ns()
        before=norm(psi)^2
        psi=ITensorMPS.movesites(psi,[indices[2]],[indices[1]+1];cutoff=cutoff,maxdim=chi)
        check_norm(before,norm(psi)^2)
        active=[indices[1],indices[1]+1]
        !isnothing(timing) && (timing["site_moves"]+=(time_ns()-started)/1e9)
    else
        active=indices
    end
    # The gate is now contiguous. Its exact physical norm change is computed
    # before any SVD; only the subsequent norm loss is truncation.
    started=time_ns();orthogonalize!(psi,first(active));phi=psi[first(active)]
    for i in active[2:end];phi*=psi[i];end
    evolved=apply(gate.gate,phi);expected=norm(evolved)^2
    !isnothing(timing) && (timing["local_contraction"]+=(time_ns()-started)/1e9)
    started=time_ns()
    if length(active)==1
        psi[first(active)]=evolved
    else
        replacebond!(psi,first(active),evolved;cutoff=cutoff,maxdim=chi,ortho="left",normalize=false)
    end
    check_norm(expected,norm(psi)^2)
    !isnothing(timing) && (timing["factorization"]+=(time_ns()-started)/1e9)
    if separated
        started=time_ns()
        before=norm(psi)^2
        psi=ITensorMPS.movesites(psi,[indices[1]+1],[indices[2]];cutoff=cutoff,maxdim=chi)
        check_norm(before,norm(psi)^2)
        !isnothing(timing) && (timing["site_moves"]+=(time_ns()-started)/1e9)
    end
    return psi,maxdiscard,cumulative,consistency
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
    start_index=state["beta_index"]
    for beta_index in start_index:length(betas)
        beta=betas[beta_index];previous=beta_index==1 ? 0. : betas[beta_index-1]
        already=beta_index==start_index ? state["interval_done"] : 0
        if beta>previous
            coarse_steps=max(1,ceil(Int,(beta-previous)/Float64(parameters.beta_step)))
            steps=coarse_steps*step_factor;delta=(beta-previous)/steps
            started=time_ns()
            gates=[make_gate(term,sites,dims,delta,charge;real_only=real_only) for term in payload.terms]
            sequence=vcat(gates,reverse(gates))
            timing["gate_build"]+=(time_ns()-started)/1e9
            for step_index in (already+1):steps
                for gate in sequence
                    psi,discard,discarded_sum,consistency=checked_gate(psi,gate,chi,cutoff;timing=timing)
                    observed=norm(psi)^2
                    maxdiscard=max(maxdiscard,discard);cumulative+=discarded_sum
                    norm_consistency=max(norm_consistency,consistency)
                    lognorm+=log(observed)+gate.log_scale
                    normalize!(psi);maxbond=max(maxbond,maxlinkdim(psi))
                end
                steps_done+=1
                if !isnothing(checkpoint_path(payload,run)) && steps_done%Int(payload.runtime.checkpoint_interval)==0
                    save(beta_index,step_index)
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
