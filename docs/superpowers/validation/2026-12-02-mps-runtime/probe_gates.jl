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
results=[]
for record in JSON3.read(read(joinpath(@__DIR__,"gate_cases.json"),String))
 p=record.payload;dims=Int.(p.local_dimensions);charge=p.charge_symmetry
 real_only=p.arithmetic=="real";T=real_only ? Float64 : ComplexF64
 sites=isnothing(charge) ? [Index(d*d,"Site,ThermalPurified,n=$i") for (i,d) in enumerate(dims)] : charge_sites(charge,dims,"ThermalPurified";purified=true)
 initial=!isnothing(charge) && charge.ensemble=="fixed_charge" ? canonical_bell(charge,sites,dims;element_type=T) : bell_product(sites,dims;element_type=T)
 gates=[make_gate(term,sites,dims,.071,charge;real_only=real_only) for term in p.terms]
 for chi in (4,32)
  a=deepcopy(initial);b=deepcopy(initial);maxerror=0.;maxdiag=0.
  for gate in vcat(gates,reverse(gates),gates)
   a,ad,ac,ae=old_gate(a,gate,chi,1e-12)
   b,bd,bc,be=checked_gate(b,gate,chi,1e-12)
   maxerror=max(maxerror,norm(prod(a)-prod(b))/max(norm(a),norm(b)))
   maxdiag=max(maxdiag,abs(ad-bd),abs(ac-bc),abs(ae-be))
   normalize!(a);normalize!(b)
  end
  push!(results,Dict("case"=>record.name,"chi"=>chi,"maximum_relative_state_error"=>maxerror,"maximum_diagnostic_difference"=>maxdiag,"arithmetic"=>string(eltype(b[1]))))
  @assert maxerror<1e-10
  @assert maxdiag<1e-10
 end
end
println(JSON3.write(results))
