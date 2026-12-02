path=joinpath(@__DIR__,"scripts","quantum","run_dmrg_itensor.jl")
source=replace(read(path,String),r"\nmain\(\)\s*$"=>"\n")
include_string(Main,source,path)
data=JSON3.read(read(joinpath(@__DIR__,"payload.json"),String))
expected=decode_matrix(data.expected)
output=[]
for payload in data.specs
    n=Int(payload.site_count);d=Int(payload.local_dim);charge=get(payload,:charge_symmetry,nothing)
    sites=isnothing(charge) ? siteinds("Retained",n;dim=d) : charge_sites(charge,fill(d,n),"Retained")
    os=retained_opsum(payload,d);H=MPO(os,sites;cutoff=0.)
    full=H[1]
    for i in 2:n
        full*=H[i]
    end
    matrix=reshape(Array(full,reverse(prime.(sites))...,reverse(dag.(sites))...),d^n,d^n)
    push!(output,Dict("qn"=>!isnothing(charge),"frobenius_error"=>norm(matrix-expected),
        "maximum_entry_error"=>maximum(abs,matrix-expected),"ground_energy"=>minimum(eigvals(Hermitian(matrix))),
        "hermiticity_error"=>norm(matrix-matrix')))
end
println(JSON3.write(output))
