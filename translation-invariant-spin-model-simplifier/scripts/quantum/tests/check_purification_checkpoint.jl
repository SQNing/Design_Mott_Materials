# Executed by test_mps_runtime.py in an isolated, explicitly owned job.
using Test
include(joinpath(@__DIR__,"..","run_thermal_mps.jl"))
records=JSON3.read(read(ARGS[1],String),Vector{Dict{String,Any}})
@testset "completed purification state invariants" begin
    for raw in records
        payload=JSON3.read(JSON3.write(raw));calculate(payload)
        raw["runtime"]["resume"]=true;payload=JSON3.read(JSON3.write(raw));versions=backend_versions()
        run=3;chi=Int(payload.parameters.refined_maxdim)
        original=read_checkpoint(payload,run,versions)
        @test validate_checkpoint(original,payload,run,chi,2)===original
        beta=last(sort(collect(keys(original["rows"]))))
        for key in ("maximum_relative_discarded_norm","maximum_norm_consistency_error","moment_roundoff_bound")
            bad=deepcopy(original);bad["rows"][beta][key]=-1.
            write_checkpoint(payload,run,bad,versions)
            @test_throws ErrorException validate_checkpoint(read_checkpoint(payload,run,versions),payload,run,chi,2)
        end
        bad=deepcopy(original);bad["rows"][beta]["observables"]["unexpected"]=Dict("real"=>0.,"imag"=>NaN)
        @test_throws ErrorException validate_checkpoint(bad,payload,run,chi,2)
        if payload.charge_symmetry.ensemble=="fixed_charge"
            bad=deepcopy(original);bad["rows"][beta]["basis_samples"]=[zeros(Int,length(payload.local_dimensions)) for _ in 1:Int(payload.parameters.basis_samples)]
            write_checkpoint(payload,run,bad,versions)
            @test_throws ErrorException calculate(payload)
        else
            original["maxdiscard"]>0 || error("fixture must actually truncate")
            bad=deepcopy(original);bad["rows"][beta]["maximum_relative_discarded_norm"]=0.
            bad["rows"][beta]["maximum_norm_consistency_error"]=0.
            write_checkpoint(payload,run,bad,versions)
            @test_throws ErrorException calculate(payload)
        end
        write_checkpoint(payload,run,original,versions)
        @test calculate(payload)["execution"]["new_steps"]==0
    end
end
