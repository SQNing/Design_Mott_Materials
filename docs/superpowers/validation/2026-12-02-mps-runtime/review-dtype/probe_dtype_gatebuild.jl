include(joinpath(@__DIR__,"scripts/quantum/run_thermal_mps.jl"))
function old_gate(psi,gate,chi,cutoff)
 maxdiscard=0.; cumulative=0.; consistency=0.
 function check_norm(expected,observed)
  discard=max(0.,(expected-observed)/expected)
  maxdiscard=max(maxdiscard,discard); cumulative+=discard
  consistency=max(consistency,max(0.,(observed-expected)/expected))
 end
 indices=gate.indices;separated=length(indices)==2 && indices[2]-indices[1]>1
 if separated
  before=norm(psi)^2
  psi=ITensorMPS.movesites(psi,[indices[2]],[indices[1]+1];cutoff=cutoff,maxdim=chi)
  check_norm(before,norm(psi)^2)
  active=[indices[1],indices[1]+1]
 else;active=indices;end
 orthogonalize!(psi,first(active));phi=psi[first(active)]
 for i in active[2:end];phi*=psi[i];end
 evolved=apply(gate.gate,phi);expected=norm(evolved)^2
 psi=apply(gate.gate,psi;cutoff=cutoff,maxdim=chi)
 check_norm(expected,norm(psi)^2)
 if separated
  before=norm(psi)^2
  psi=ITensorMPS.movesites(psi,[indices[1]+1],[indices[2]];cutoff=cutoff,maxdim=chi)
  check_norm(before,norm(psi)^2)
 end
 return psi,maxdiscard,cumulative,consistency
end

p=JSON3.read(read(joinpath(@__DIR__,"case.json"),String))
dims=Int.(p.local_dimensions);charge=p.charge_symmetry
sites=charge_sites(charge,dims,"ThermalPurified";purified=true)
initial=bell_product(sites,dims;element_type=Float64)
gates=[make_gate(term,sites,dims,.1,charge;real_only=true) for term in p.terms]
complex_gates=[make_gate(term,sites,dims,.1,charge;real_only=false) for term in p.terms]
complex_sequence=vcat(complex_gates,reverse(complex_gates))
println("MAX_GATE_DIFFERENCE ",maximum(norm(a.gate-b.gate) for (a,b) in zip(gates,complex_gates)))
H=build_mpo(p.terms,sites,dims;real_only=true)
results=[]
for chi in (16,64,128)
 a=deepcopy(initial);b=complex(deepcopy(initial));c=deepcopy(b)
 maxoldnew=0.;maxrealcomplex=0.;firstdifference=nothing;maxdiscard=[0.,0.]
 for (opnumber,g) in enumerate(repeat(vcat(gates,reverse(gates)),10))
  before=deepcopy(a)
  gc=complex_sequence[mod(opnumber-1,length(complex_sequence))+1]
  a,ad,ac,ae=checked_gate(a,g,chi,1e-12)
  b,bd,bc,be=checked_gate(b,gc,chi,1e-12)
  c,cd,cc,ce=old_gate(c,gc,chi,1e-12)
  normalize!(a);normalize!(b);normalize!(c)
  error=norm(prod(a)-prod(b));maxrealcomplex=max(maxrealcomplex,error)
  maxoldnew=max(maxoldnew,norm(prod(b)-prod(c)))
  maxdiscard=max.(maxdiscard,[ad,bd])
  if isnothing(firstdifference) && error>1e-9
   exact=apply(g.gate,prod(before));exact/=norm(exact)
   spectra=Dict{String,Any}()
   for cut in 1:3
    s=svdvals(reshape(Array(exact,sites...),prod(dim.(sites[1:cut])),:))
    if chi<length(s)
     spectra[string(cut)]=s[max(1,chi-2):min(length(s),chi+3)]
    end
   end
   firstdifference=Dict("operation"=>opnumber,"gate_indices"=>g.indices,
       "state_distance"=>error,"exact_pretruncation_singular_values_near_rank_chi"=>spectra)
  end
 end
 push!(results,Dict("chi"=>chi,"maximum_old_new_complex_distance"=>maxoldnew,
  "maximum_real_complex_distance"=>maxrealcomplex,"final_real_complex_distance"=>norm(prod(a)-prod(b)),
  "maximum_discarded_norm_real_complex"=>maxdiscard,"first_difference"=>firstdifference,
  "energy_real"=>real(inner(a',H,a)),"energy_complex"=>real(inner(b',H,b))))
end
println(JSON3.write(results))
