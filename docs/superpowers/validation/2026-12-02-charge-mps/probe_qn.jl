# API probe only: execute on studio2 with the installed ITensor environment.
using ITensors, ITensorMPS, LinearAlgebra, JSON3
include(ARGS[1]) # frozen local_matrix_products.jl
const OPERATORS=Dict{String,Matrix{ComplexF64}}()
function ITensors.op(::OpName{name},::SiteType"ChargeProbe",s::Index) where {name}
    haskey(OPERATORS,String(name)) || return nothing
    return op(OPERATORS[String(name)],s)
end
sites=[Index([QN("q1",q)=>1 for q in (-1,0,1)];tags="Site,ChargeProbe,n=$i") for i in 1:4]
z=diagm([-1.,0.,1.]);plus=sqrt(2.)*diagm(-1=>ones(2));minus=plus'
pair=kron(z,z)+.5*(kron(plus,minus)+kron(minus,plus))
os=OpSum();count=Ref(0)
for edge in 1:3
    local_matrix_products(pair,[3,3]) do factors
        count[]+=1;args=Any[1.]
        for (k,factor) in enumerate(factors)
            name="P_$(count[])_$(k)";OPERATORS[name]=factor
            append!(args,[name,edge+k-1])
        end
        add!(os,Tuple(args))
    end
end
h=MPO(os,sites;cutoff=0.)
psi=MPS(sites,[1,3,1,3])
sweeps=Sweeps(4);maxdim!(sweeps,12);cutoff!(sweeps,1e-13)
energy,psi=dmrg(h,psi,sweeps;outputlevel=0)
println(JSON3.write(Dict("energy"=>energy,"charge"=>string(flux(psi)),
    "max_bond"=>maxlinkdim(psi),"tensor_bytes"=>sum(Base.summarysize(t) for t in psi),
    "has_qns"=>hasqns(psi),"nonzero_blocks"=>[nnzblocks(t) for t in psi])))
