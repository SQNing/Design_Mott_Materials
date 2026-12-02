import json, numpy as np
from quantum.tests.test_retained_ed import pair_model,canonical,encoded
from quantum.tests.test_dressed_observables import embed
from quantum.dynamical_response import prepare_dynamics,ed_dynamical_response,fourier_terms
from lswt.general_spectral_weights import general_spectral_weights
x=np.array([[0.,1.],[1.,0.]])
a=np.diag([1e16,0.]);b=np.diag([0.,1e16]);epsilon=1e-4;theta=.31
u=np.array([[np.cos(theta),-np.sin(theta)],[np.sin(theta),np.cos(theta)]])
h=u@np.diag([0.,3.])@u.T
def block(large):
 return {"schema_version":"local-observables/v1","operators":[{"observable_id":"M","site":0,
  "basis_ref":"basis:retained_local","components":["x"],"units":"u","coordinate_frame":"input",
  "matrices":[encoded(epsilon*x+(a if large else 0))],
  "bond_corrections":[{"source":0,"target":0,"translation":[1,0,0],"anchor":"source","order":2,
                       "matrices":[encoded(np.kron(np.eye(2),b) if large else np.zeros((4,4)))]}]}]}
n=4;psi=u[:,0]
for _ in range(n-1):psi=np.kron(psi,u[:,0])
psi=psi/np.linalg.norm(psi)
H=sum(embed(h,[i],n) for i in range(n))
response={"observable_id":"M","component":"x","momenta":[[1.,0.,0.]],"frequency_grid":np.linspace(-1.,6.,101).tolist(),
 "broadening":{"kind":"lorentzian","gamma":.2},"lanczos_steps":16}
results=[]
for large in (False,True):
 raw=pair_model(2,[(0,h)],[],positions=[[.13,0.,0.]]);raw["physical_observables"]=block(large)
 plan=prepare_dynamics(canonical(raw),{"supercell_shape":[n,1,1],"dynamics":response},backend="ed",dimension=2**n)
 out=ed_dynamical_response(plan,H,psi,0.,True)
 results.append({"large":large,"identity_terms":plan["identity_terms"],"status":out["status"],
  "pole_weight":out["q_points"][0]["pole_weight_sum"],"sum_rule":out["q_points"][0]["sum_rule"]})
print("ED",json.dumps(results))
def ser(m):return [[{"real":float(z.real),"imag":float(z.imag)} for z in row] for row in np.asarray(m,complex)]
payload={"payload_kind":"python_glswt_local_rays","local_dimension":2,"positions":[[.13,0.,0.]],"supercell_shape":[1,1,1],
 "initial_local_rays":[{"cell":[0,0,0],"site":0,"vector":[{"real":float(z),"imag":0.} for z in u[:,0]]}],
 "onsite_terms":[{"site":0,"matrix":ser(h)}],"pair_couplings":[]}
for large in (False,True):
 out=general_spectral_weights(payload,block(large),[[1.,0.,0.]],{"spectral_weights":{"observable_id":"M"}})
 json.dumps(out)
 print("GSWT",json.dumps({"large":large,"status":out["status"],"weight":sum(v["weight"] for v in out["q_points"][0]["bands"])}))
print("ANALYTIC_WEIGHT",epsilon**2*np.cos(2*theta)**2)
