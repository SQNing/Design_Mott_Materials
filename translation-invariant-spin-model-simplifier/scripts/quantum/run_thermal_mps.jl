# Complete-matrix thermal purification. Physical-major, ancilla-minor sites.
using ITensors, ITensorMPS, JSON3, LinearAlgebra, Random
const THERMAL_OPERATORS = Dict{String,Matrix{ComplexF64}}()
function ITensors.op(::OpName{name}, ::SiteType"ThermalPurified", s::Index) where {name}
    key=String(name)
    haskey(THERMAL_OPERATORS,key) || return nothing
    return op(THERMAL_OPERATORS[key],s)
end

decode_matrix(record)=ComplexF64[record.real[i][j]+im*record.imag[i][j]
    for i in eachindex(record.real),j in eachindex(record.real[1])]
complex_record(z)=Dict("real"=>real(z),"imag"=>imag(z))

function build_mpo(terms,sites,dims)
    empty!(THERMAL_OPERATORS)
    os=OpSum();count=0
    for (k,term) in enumerate(terms)
        indices=Int.(term.sites).+1
        matrix=decode_matrix(term.matrix)
        i=indices[1];di=dims[i]
        if length(indices)==1
            name="Local_$(k)";THERMAL_OPERATORS[name]=kron(matrix,Matrix{ComplexF64}(I,di,di))
            os+=1.,name,i;count+=1
        else
            j=indices[2];dj=dims[j]
            for a in 1:di,c in 1:di
                block=matrix[((a-1)*dj+1):(a*dj),((c-1)*dj+1):(c*dj)]
                all(iszero,block) && continue
                e=zeros(ComplexF64,di,di);e[a,c]=1
                left="L_$(k)_$(a)_$(c)";right="R_$(k)_$(a)_$(c)"
                THERMAL_OPERATORS[left]=kron(e,Matrix{ComplexF64}(I,di,di))
                THERMAL_OPERATORS[right]=kron(block,Matrix{ComplexF64}(I,dj,dj))
                os+=1.,left,i,right,j;count+=1
            end
        end
    end
    if count==0
        THERMAL_OPERATORS["Zero"]=zeros(ComplexF64,dims[1]^2,dims[1]^2)
        os+=1.,"Zero",1
    end
    result=MPO(os,sites;cutoff=0.)
    empty!(THERMAL_OPERATORS)
    return result
end

function bell_product(sites,dims)
    psi=MPS(sites,fill(1,length(sites)))
    for i in eachindex(sites)
        indices=collect(inds(psi[i]));tensor=ITensor(ComplexF64,indices...)
        for a in 1:dims[i]
            coordinates=[index=>(index==sites[i] ? (a-1)*dims[i]+a : 1) for index in indices]
            tensor[coordinates...]=1/sqrt(dims[i])
        end
        psi[i]=tensor
    end
    normalize!(psi)
    return psi
end

function make_gate(term,sites,dims,delta)
    indices=Int.(term.sites).+1
    h=decode_matrix(term.matrix)
    spectrum=eigen(Hermitian(h));anchor=minimum(spectrum.values)
    # Each half sweep evolves beta/4. Local anchors prevent exponential
    # overflow; their exact scalar factors enter log normalization below.
    matrix=spectrum.vectors*Diagonal(exp.(-delta/4*(spectrum.values.-anchor)))*spectrum.vectors'
    tensor_indices=vcat([prime(sites[i]) for i in indices],[dag(sites[i]) for i in indices])
    tensor=ITensor(ComplexF64,tensor_indices...)
    physical_dims=dims[indices];shape=Tuple(vcat(physical_dims,physical_dims))
    for coordinates in CartesianIndices(shape)
        digits=Tuple(coordinates);count=length(indices)
        row=1;col=1
        for k in 1:count
            row=(row-1)*physical_dims[k]+digits[k]
            col=(col-1)*physical_dims[k]+digits[count+k]
        end
        for ancilla in CartesianIndices(Tuple(physical_dims))
            values=vcat([(digits[k]-1)*physical_dims[k]+ancilla[k] for k in 1:count],
                [(digits[count+k]-1)*physical_dims[k]+ancilla[k] for k in 1:count])
            tensor[(tensor_indices[k]=>values[k] for k in eachindex(values))...]=matrix[row,col]
        end
    end
    return (gate=tensor,indices=sort(indices),log_scale=-delta*anchor/2)
end

function checked_gate(psi,gate,chi,cutoff)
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
        before=norm(psi)^2
        psi=ITensorMPS.movesites(psi,[indices[2]],[indices[1]+1];cutoff=cutoff,maxdim=chi)
        check_norm(before,norm(psi)^2)
        active=[indices[1],indices[1]+1]
    else
        active=indices
    end
    # The gate is now contiguous. Its exact physical norm change is computed
    # before any SVD; only the subsequent norm loss is truncation.
    orthogonalize!(psi,first(active));phi=psi[first(active)]
    for i in active[2:end];phi*=psi[i];end
    expected=norm(apply(gate.gate,phi))^2
    psi=apply(gate.gate,psi;cutoff=cutoff,maxdim=chi)
    check_norm(expected,norm(psi)^2)
    if separated
        before=norm(psi)^2
        psi=ITensorMPS.movesites(psi,[indices[1]+1],[indices[2]];cutoff=cutoff,maxdim=chi)
        check_norm(before,norm(psi)^2)
    end
    return psi,maxdiscard,cumulative,consistency
end

function one_run(payload,sites,H,observables,step_factor,chi,cutoff;measure_samples=false)
    parameters=payload.parameters;dims=Int.(payload.local_dimensions)
    betas=sort(unique(Float64.(parameters.betas)))
    psi=bell_product(sites,dims);lognorm=0.;previous=0.
    maxdiscard=0.;cumulative=0.;norm_consistency=0.;maxbond=maxlinkdim(psi)
    rows=Dict{Float64,Any}();steps_done=0
    for beta in betas
        if beta>previous
            coarse_steps=max(1,ceil(Int,(beta-previous)/Float64(parameters.beta_step)))
            steps=coarse_steps*step_factor;delta=(beta-previous)/steps
            gates=[make_gate(term,sites,dims,delta) for term in payload.terms]
            sequence=vcat(gates,reverse(gates))
            for _ in 1:steps
                for gate in sequence
                    psi,discard,discarded_sum,consistency=checked_gate(psi,gate,chi,cutoff)
                    observed=norm(psi)^2
                    maxdiscard=max(maxdiscard,discard);cumulative+=discarded_sum
                    norm_consistency=max(norm_consistency,consistency)
                    lognorm+=log(observed)+gate.log_scale
                    normalize!(psi);maxbond=max(maxbond,maxlinkdim(psi))
                end
                steps_done+=1
            end
        end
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
            "moment_roundoff_bound"=>beta^2*roundoff)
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
        rows[beta]=row;previous=beta
    end
    return Dict("parameters"=>Dict("beta_step_factor"=>step_factor,"maxdim"=>chi,"cutoff"=>cutoff,"steps"=>steps_done),
        "grid"=>[rows[Float64(beta)] for beta in parameters.betas])
end

function calculate(payload)
    Random.seed!(Int(payload.parameters.seed));dims=Int.(payload.local_dimensions)
    sites=[Index(d*d,"Site,ThermalPurified,n=$(i)") for (i,d) in enumerate(dims)]
    H=build_mpo(payload.terms,sites,dims)
    observables=Dict(String(name)=>build_mpo(record.terms,sites,dims) for (name,record) in pairs(payload.observables))
    parameters=payload.parameters;chi=Int(parameters.maxdim);cutoff=Float64(parameters.cutoff)
    runs=[]
    for (factor,bond,threshold,samples) in ((1,chi,cutoff,false),(2,chi,cutoff,false),
        (2,Int(parameters.refined_maxdim),cutoff/10,true))
        println(stderr,"purification: beta step /",factor,", maxdim=",bond,", cutoff=",threshold)
        push!(runs,one_run(payload,sites,H,observables,factor,bond,threshold;measure_samples=samples))
    end
    return Dict("runs"=>runs,"versions"=>Dict("Julia"=>string(VERSION),
        "ITensorMPS"=>string(pkgversion(ITensorMPS)),"ITensors"=>string(pkgversion(ITensors))))
end

payload=JSON3.read(read(ARGS[1],String))
result=haskey(payload,:batch) ? [calculate(item) for item in payload.batch] : calculate(payload)
println(JSON3.write(result))
