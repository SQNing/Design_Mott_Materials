import json,numpy as np
from common.model_analysis import _complex_payload
from lswt.python_glswt_driver import run_python_glswt_driver
from lswt.semidefinite_spectrum import bosonic_spectrum
rng=np.random.default_rng(73)
for d in [2,3,4]:
    ray=rng.normal(size=d)+1j*rng.normal(size=d);ray/=np.linalg.norm(ray)
    payload={"payload_kind":"python_glswt_local_rays","local_dimension":d,"positions":[[0,0,0]],"supercell_shape":[1,1,1],"q_path":[[0,0,0]],"initial_local_rays":[{"cell":[0,0,0],"site":0,"vector":_complex_payload(ray)}],"pair_couplings":[],"onsite_terms":[{"site":0,"matrix":np.eye(d).tolist()}]}
    r=run_python_glswt_driver(payload)
    print(json.dumps({"case":"onsite_scalar_identity","d":d,"status":r["status"],"stationary":r["diagnostics"]["stationarity"]["is_stationary"],"numerical":r["dispersion"][0]["numerical_diagnostics"]}))
a=rng.normal(size=(4,4))+1j*rng.normal(size=(4,4));h=a.conj().T@a+np.eye(4)
r=bosonic_spectrum(1e200*h)
print(json.dumps({"case":"huge_finite_scale","stable":r["stable"],"bands":r["bands"],"bounds":r["hessian_roundoff_bounds"]}))
