# Audit-only reader of immutable copies of this job's trusted local checkpoints.
# It never evolves a state, acquires the live worker lock, or writes a checkpoint.
using JSON3
source_root, input_path, snapshot_dir, output_path = ARGS
python = get(ENV,"SPINFORGE_AUDIT_PYTHON","python3")
validator = joinpath(@__DIR__,"validate_sources.py")
manifest = joinpath(dirname(Base.active_project()),"Manifest.toml")
identity = JSON3.read(read(`$python $validator $source_root $input_path --manifest $manifest`,String))
include(joinpath(source_root, "scripts", "quantum", "run_thermal_mps.jl"))
record = JSON3.read(read(input_path, String), Dict{String,Any})
record["runtime"]["checkpoint_dir"] = abspath(snapshot_dir)
record["runtime"]["resume"] = true
payload = JSON3.read(JSON3.write(record))
versions = backend_versions()
rows = Any[]
for run in 1:3
    path = checkpoint_path(payload, run)
    isfile(path) || continue
    state = read_checkpoint(payload, run, versions)
    factor = run == 1 ? 1 : 2
    chi = Int(run == 3 ? payload.parameters.refined_maxdim : payload.parameters.maxdim)
    validate_checkpoint(state, payload, run, chi, factor)
    push!(rows, Dict("run"=>run, "maxdim"=>chi, "beta_step_factor"=>factor,
        "complete"=>state["complete"], "steps_done"=>state["steps_done"],
        "next_beta_index"=>state["beta_index"], "interval_steps_done"=>state["interval_done"],
        "grid"=>[state["rows"][beta] for beta in sort(collect(keys(state["rows"])))],
        "maximum_relative_discarded_norm"=>state["maxdiscard"],
        "timing_seconds"=>state["timing"],
        "checkpoint_sha256"=>bytes2hex(open(sha256,path))))
end
result = Dict("scope"=>"Intermediate audit only; incomplete refinement sets cannot establish convergence.",
    "source_root"=>abspath(source_root), "input_path"=>abspath(input_path),
    "site_count"=>Int(payload.site_count), "energy_offset"=>payload.energy_offset,
    "source_validation"=>identity,
    "parameters"=>payload.parameters, "versions"=>versions, "runs"=>rows)
open(output_path,"w") do io
    JSON3.write(io,result)
end
println(JSON3.write(result))
