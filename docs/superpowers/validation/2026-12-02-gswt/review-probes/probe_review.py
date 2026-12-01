import json, sys, numpy as np
from lswt.semidefinite_spectrum import bosonic_spectrum
from lswt.python_glswt_driver import run_python_glswt_driver
payload={"payload_kind":"python_glswt_local_rays","local_dimension":2,"positions":[[0,0,0]],"supercell_shape":[1,1,1],"q_path":[[0,0,0]],"initial_local_rays":[{"cell":[0,0,0],"site":0,"vector":[1,0]}],"pair_couplings":[],"onsite_terms":[{"site":0,"matrix":[[0,1],[1,1]]}]}
r=run_python_glswt_driver(payload)
print(json.dumps({"case":"nonstationary_driver","status":r["status"],"stationarity":r["diagnostics"]["stationarity"],"bands":r["dispersion"][0]["bands"]}))
rng=np.random.default_rng(129)
a=rng.normal(size=(4,4))+1j*rng.normal(size=(4,4));h=a.conj().T@a+np.eye(4)
for scale in [1.,1e160]:
    r=bosonic_spectrum(scale*h)
    print(json.dumps({"case":"large_finite_units","scale":scale,"status_stable":r["stable"],"bands":r["bands"],"bounds":r["hessian_roundoff_bounds"]}))
sys.path.insert(0,"scripts/quantum/tests")
from test_retained_ed import pair_model,canonical
from research.adapters import _retained_run
x=np.array([[0,1],[1,0]])/2;y=np.array([[0,-1j],[1j,0]])/2;z=np.diag([.5,-.5])
dot=sum(np.kron(o,o) for o in [x,y,z])
rays=[{"cell":list(cell),"site":0,"vector":[1,0] if sum(cell)%2==0 else [0,1]} for cell in np.ndindex(2,2,2)]
ref={"calculation":{"classical_state":{"schema_version":1,"state_kind":"local_rays","manifold":"CP^(N-1)","supercell_shape":[2,2,2],"local_rays":rays}}}
for scale in [1.,1e8,1e10]:
    model=canonical(pair_model(2,[],[(0,0,v,scale*dot) for v in [[1,0,0],[0,1,0],[0,0,1]]]))
    r=_retained_run(model,"spin_wave_spectrum",{"reduced_momenta":[[0,0,0]],"stability_tolerance":1e-7},ref)
    c=r["calculation"]
    print(json.dumps({"case":"retained_AF_unit_scale","scale":scale,"status":r["status"],"stability":c["stability"],"kernel_PSD":c["diagnostics"]["bogoliubov"]["all_hessian_positive_semidefinite"]}))
