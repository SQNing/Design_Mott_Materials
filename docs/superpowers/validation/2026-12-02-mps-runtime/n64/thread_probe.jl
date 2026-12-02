# Audit-only microbenchmark on an immutable copy of the completed N64 state.
# Changing thread counts here does not relax the production restart contract.
using JSON3
source_root, input_path, snapshot_dir, output_path = ARGS
python=get(ENV,"SPINFORGE_AUDIT_PYTHON","python3")
validator=joinpath(@__DIR__,"validate_sources.py")
manifest=joinpath(dirname(Base.active_project()),"Manifest.toml")
identity=JSON3.read(read(`$python $validator $source_root $input_path --manifest $manifest`,String))
include(joinpath(source_root,"scripts","quantum","run_thermal_mps.jl"))
record=JSON3.read(read(input_path,String),Dict{String,Any})
record["runtime"]["checkpoint_dir"]=abspath(snapshot_dir)
record["runtime"]["resume"]=true
payload=JSON3.read(JSON3.write(record))
path=checkpoint_path(payload,1)
header=open(path,"r") do io
    JSON3.read(String(read(io,CHECKPOINT_HEADER_BYTES)),Dict{String,Any})
end
actual=backend_versions()
for (key,value) in header["versions"]
    key in ("threads","blas_threads") && continue
    actual[key]==value || error("incompatible non-thread environment: $key")
end
state=read_checkpoint(payload,1,header["versions"])
chi=Int(payload.parameters.maxdim)
validate_checkpoint(state,payload,1,chi,1)
state["complete"] || error("probe requires an immutable complete first run")
original=state["psi"];sites=state["sites"];dims=Int.(payload.local_dimensions)
term_ids=[12,20,44,52]
gates=[make_gate(payload.terms[i],sites,dims,Float64(payload.parameters.beta_step)/2,
    payload.charge_symmetry;real_only=true) for i in term_ids]
H=build_mpo(payload.terms,sites,dims;real_only=true)
ITensors.Strided.disable_threads()

function configure(name)
    blocks=startswith(name,"blocks")
    BLAS.set_num_threads(blocks ? 1 : parse(Int,split(name,"-")[2]))
    ITensors.enable_threaded_blocksparse(blocks)
end

function evolve(original,gates,chi,cutoff)
    psi=deepcopy(original)
    timing=Dict(key=>0. for key in ("site_moves","local_contraction","factorization"))
    discarded=0.;consistency=0.
    started=time_ns()
    for gate in gates
        psi,loss,_,error=checked_gate(psi,gate,chi,cutoff;timing=timing)
        discarded=max(discarded,loss);consistency=max(consistency,error)
        normalize!(psi)
    end
    return psi,(time_ns()-started)/1e9,timing,discarded,consistency
end

names=["blas-4","blas-1","blas-8","blas-2","blocks-8"]
Threads.nthreads()==8 || error("run this probe with eight Julia threads")
rows=Any[]
result=Dict("scope"=>"Four fixed nonadjacent gates on the same completed N64 chi512 state; "*
    "excludes Julia startup, state loading/copy, warmups and energy measurements; "*
    "shared host load; not an end-to-end speedup or thermodynamic convergence test.",
    "checkpoint_sha256"=>bytes2hex(open(sha256,path)),"source_validation"=>identity,
    "original_versions"=>header["versions"],
    "probe_versions_at_load"=>actual,"term_ids_one_based"=>term_ids,
    "gate_sites_zero_based"=>[Int.(payload.terms[i].sites) for i in term_ids],
    "delta_beta"=>Float64(payload.parameters.beta_step)/2,"cutoff"=>Float64(payload.parameters.cutoff),
    "maxdim"=>chi,"strided_threads"=>1,"trials"=>rows)

# Warm all variants before measuring; rotate their order across three rounds.
for name in names
    configure(name);evolve(original,gates,chi,Float64(payload.parameters.cutoff))
end
reference=nothing;reference_energy=nothing
for round in 1:3
    order=circshift(names,round-1)
    for name in order
        configure(name);GC.gc()
        psi,seconds,timing,discarded,consistency=evolve(original,gates,chi,Float64(payload.parameters.cutoff))
        energy=real(inner(psi',H,psi))
        if isnothing(reference)
            global reference=deepcopy(psi)
            global reference_energy=energy
        end
        overlap=inner(reference,psi)
        push!(rows,Dict("round"=>round,"mode"=>name,"seconds"=>seconds,
            "regions_seconds"=>timing,"energy_per_site"=>(energy+Float64(payload.energy_offset))/length(dims),
            "energy_difference_per_site"=>abs(energy-reference_energy)/length(dims),
            "overlap_real"=>real(overlap),"overlap_imag"=>imag(overlap),
            "maximum_relative_discarded_norm"=>discarded,"maximum_norm_consistency_error"=>consistency,
            "blas_threads"=>BLAS.get_num_threads(),"blocksparse_threaded"=>ITensors.using_threaded_blocksparse()))
        atomic_json(output_path,result)
        println(JSON3.write(rows[end]));flush(stdout)
    end
end
