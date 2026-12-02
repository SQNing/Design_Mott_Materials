# Trusted local restart files, tied to the exact compiled job and environment.
# Serialization is not an interchange format or an untrusted-input decoder.
using Serialization, SHA
const CHECKPOINT_HEADER_BYTES=4096

function backend_versions()
    project=Base.active_project();manifest=joinpath(dirname(project),"Manifest.toml")
    return Dict("Julia"=>string(VERSION),"ITensorMPS"=>string(pkgversion(ITensorMPS)),
        "ITensors"=>string(pkgversion(ITensors)),"machine"=>Sys.MACHINE,
        "threads"=>Threads.nthreads(),"blas_threads"=>BLAS.get_num_threads(),
        "blas"=>sprint(show,BLAS.get_config()),"manifest_sha256"=>bytes2hex(open(sha256,manifest)))
end

function checkpoint_path(payload,run)
    runtime=get(payload,:runtime,nothing)
    isnothing(runtime) && return nothing
    directory=get(runtime,:checkpoint_dir,nothing)
    return isnothing(directory) ? nothing : joinpath(String(directory),"run-$(run).jls")
end

function with_worker_lock(f,payload)
    path=checkpoint_path(payload,1)
    isnothing(path) && return f()
    open(joinpath(dirname(path),".worker.lock"),"a+") do io
        ccall(:flock,Cint,(Cint,Cint),fd(io),2|4)==0 || error("MPS checkpoint worker already active")
        try;return f();finally;ccall(:flock,Cint,(Cint,Cint),fd(io),8);end
    end
end

function read_checkpoint(payload,run,versions)
    path=checkpoint_path(payload,run)
    (isnothing(path) || !isfile(path)) && return nothing
    get(payload.runtime,:resume,false) || error("checkpoint exists without resume")
    maxbytes=Int(payload.runtime.max_checkpoint_bytes)
    CHECKPOINT_HEADER_BYTES<filesize(path)<=maxbytes || error("checkpoint length outside budget")
    return open(path,"r") do io
        header=JSON3.read(String(read(io,CHECKPOINT_HEADER_BYTES)),Dict{String,Any})
        header["format"]=="spinforge-purification-state/v1" || error("checkpoint format mismatch")
        header["identity"]==String(payload.runtime.identity) || error("checkpoint identity mismatch")
        header["run"]==run && header["versions"]==versions || error("checkpoint environment/run mismatch")
        header["bytes"]==filesize(path)-CHECKPOINT_HEADER_BYTES || error("checkpoint length mismatch")
        bytes2hex(sha256(io))==header["sha256"] || error("checkpoint content digest mismatch")
        seek(io,CHECKPOINT_HEADER_BYTES)
        state=deserialize(io)
        eof(io) || error("checkpoint has trailing payload")
        return state
    end
end

function atomic_json(path,record)
    temporary,io=mktemp(dirname(path);cleanup=false)
    try
        write(io,JSON3.write(record));flush(io);ccall(:fsync,Cint,(Cint,),fd(io))==0 || error("checkpoint fsync failed")
    finally;close(io);end
    Base.Filesystem.rename(temporary,path)
end

function write_checkpoint(payload,run,state,versions)
    path=checkpoint_path(payload,run)
    isnothing(path) && return
    # File-name generation and I/O must not consume the numerical RNG stream.
    saved_rng=copy(Random.default_rng());state["rng"]=saved_rng
    try
        temporary,io=mktemp(dirname(path);cleanup=false)
        try
            write(io,repeat(" ",CHECKPOINT_HEADER_BYTES));serialize(io,state);flush(io)
            count=position(io)-CHECKPOINT_HEADER_BYTES
            count+CHECKPOINT_HEADER_BYTES<=Int(payload.runtime.max_checkpoint_bytes) || error("checkpoint exceeds memory/file budget")
            seek(io,CHECKPOINT_HEADER_BYTES);digest=bytes2hex(sha256(io))
            header=JSON3.write(Dict("format"=>"spinforge-purification-state/v1",
                "identity"=>String(payload.runtime.identity),"run"=>run,"versions"=>versions,"bytes"=>count,"sha256"=>digest))
            ncodeunits(header)<CHECKPOINT_HEADER_BYTES || error("checkpoint header too large")
            seekstart(io);write(io,header);write(io,repeat(" ",CHECKPOINT_HEADER_BYTES-ncodeunits(header)))
            flush(io);ccall(:fsync,Cint,(Cint,),fd(io))==0 || error("checkpoint fsync failed")
        finally;close(io);end
        Base.Filesystem.rename(temporary,path)
        atomic_json(joinpath(dirname(path),"progress.json"),Dict("pid"=>getpid(),"run"=>run,
            "steps"=>state["steps_done"],"next_beta_index"=>state["beta_index"],
            "interval_steps_done"=>state["interval_done"],"complete"=>state["complete"]))
    finally;copy!(Random.default_rng(),saved_rng);end
end

function validate_checkpoint(state,payload,run,chi,factor,sites=nothing)
    state isa Dict || error("invalid checkpoint state")
    dims=Int.(payload.local_dimensions);betas=sort(unique(Float64.(payload.parameters.betas)))
    psi=state["psi"];stored=state["sites"]
    psi isa MPS && length(psi)==length(dims)==length(stored) || error("invalid checkpoint MPS length")
    for i in eachindex(dims)
        dim(stored[i])==dims[i]^2 && siteind(psi,i)==stored[i] || error("invalid checkpoint physical indices")
        !isnothing(sites) && stored[i]!=sites[i] && error("incompatible checkpoint physical indices")
        isfinite(norm(psi[i])) || error("nonfinite checkpoint tensor")
    end
    maxlinkdim(psi)<=chi || error("checkpoint bond exceeds requested maxdim")
    charge=get(payload,:charge_symmetry,nothing)
    hasqns(psi)==!isnothing(charge) || error("checkpoint charge representation mismatch")
    if !isnothing(charge)
        target=charge.ensemble=="fixed_charge" ? Int.(charge.totals) : zeros(Int,length(charge.names))
        flux(psi)==explicit_qn(charge.backend_names,target) || error("checkpoint ensemble flux mismatch")
        expected_sites=charge_sites(charge,dims,"ThermalPurified";purified=true)
        all(space(stored[i])==space(expected_sites[i]) for i in eachindex(dims)) || error("checkpoint physical charge labels mismatch")
    end
    T=get(payload,:arithmetic,"complex")=="real" ? Float64 : ComplexF64
    all(eltype(t)==T for t in psi) || error("checkpoint arithmetic mismatch")
    abs(norm(psi)-1.)<=1e-8 || error("checkpoint state is not normalized")
    next=state["beta_index"];done=state["interval_done"]
    next isa Int && 1<=next<=length(betas)+1 || error("invalid checkpoint temperature index")
    done isa Int && done>=0 || error("invalid checkpoint interval progress")
    completed=next-1
    expected=0;previous=0.
    for beta in betas[1:completed]
        beta>previous && (expected+=max(1,ceil(Int,(beta-previous)/Float64(payload.parameters.beta_step)))*factor)
        previous=beta
    end
    steps=next<=length(betas) && betas[next]>previous ? max(1,ceil(Int,(betas[next]-previous)/Float64(payload.parameters.beta_step)))*factor : 0
    done<=steps && state["steps_done"]==expected+done || error("inconsistent checkpoint step count")
    state["complete"] isa Bool && state["complete"]==(next==length(betas)+1) || error("invalid checkpoint completion")
    sort(collect(keys(state["rows"])))==betas[1:completed] || error("checkpoint rows do not match completed temperatures")
    for key in ("lognorm","maxdiscard","cumulative","norm_consistency")
        isfinite(state[key]) || error("nonfinite checkpoint diagnostics")
        key!="lognorm" && state[key]<0 && error("negative checkpoint diagnostic")
    end
    state["maxbond"] isa Int && maxlinkdim(psi)<=state["maxbond"]<=chi || error("invalid checkpoint maximum bond")
    state["rng"] isa Xoshiro || error("invalid checkpoint RNG")
    oldmax=0.;oldsum=0.;oldconsistency=0.;oldbond=1
    for beta in betas[1:completed]
        row=state["rows"][beta]
        row["beta"]==beta || error("checkpoint row beta mismatch")
        for key in ("energy_centered","heat_capacity","entropy","log_partition_function_centered")
            isfinite(row[key]) || error("nonfinite checkpoint measurement")
        end
        row["heat_capacity"]>=0 || error("negative checkpoint heat capacity")
        isfinite(row["moment_roundoff_bound"]) && row["moment_roundoff_bound"]>=0 || error("invalid checkpoint roundoff diagnostic")
        a=row["maximum_relative_discarded_norm"];b=row["cumulative_relative_discarded_norm"]
        c=row["maximum_norm_consistency_error"];bond=row["maximum_bond_dimension"]
        all(isfinite,(a,b,c)) && oldmax<=a<=min(1.,state["maxdiscard"]) &&
            max(a,oldsum)<=b<=state["cumulative"] && oldconsistency<=c<=state["norm_consistency"] ||
            error("checkpoint row diagnostics disagree with saved evolution")
        bond isa Int && oldbond<=bond<=state["maxbond"] || error("invalid checkpoint row bond dimension")
        oldmax=a;oldsum=b;oldconsistency=c;oldbond=bond
        row["entropy"]==row["log_partition_function_centered"]+beta*row["energy_centered"] ||
            error("checkpoint thermodynamic identities disagree")
        Set(keys(row["observables"]))==Set(String(k) for k in keys(payload.observables)) || error("checkpoint observable names mismatch")
        for measured in values(row["observables"])
            Set(keys(measured))==Set(("real","imag")) && all(isfinite,values(measured)) || error("invalid checkpoint observable")
        end
        if run==3 && Int(payload.parameters.basis_samples)>0
            samples=row["basis_samples"]
            length(samples)==Int(payload.parameters.basis_samples) || error("checkpoint sample count mismatch")
            all(length(s)==length(dims) && all(s[i] isa Int && 0<=s[i]<dims[i] for i in eachindex(dims)) for s in samples) || error("invalid checkpoint sample")
            if !isnothing(charge) && charge.ensemble=="fixed_charge"
                all(all(sum(Int(charge.site_charges[i][sample[i]+1][q]) for i in eachindex(dims))==Int(charge.totals[q])
                    for q in eachindex(charge.names)) for sample in samples) || error("checkpoint sample violates fixed charge")
            end
        end
    end
    if completed>0 && done==0
        (oldmax,oldsum,oldconsistency,oldbond)==(state["maxdiscard"],state["cumulative"],state["norm_consistency"],state["maxbond"]) ||
            error("completed checkpoint diagnostics disagree with final state")
        state["rows"][betas[completed]]["log_partition_function_centered"]==Float64(payload.log_hilbert_dimension)+state["lognorm"] ||
            error("completed checkpoint normalization disagrees with cached logZ")
    end
    return state
end
