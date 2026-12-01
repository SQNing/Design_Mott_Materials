import json,numpy as np
from common.model_analysis import _complex_payload
from lswt.python_glswt_driver import run_python_glswt_driver
x=np.array([[0.,1.],[1.,0.]]);z=np.diag([1.,-1.])
for seed in range(8):
    rng=np.random.default_rng(seed);ray=rng.normal(size=2)+1j*rng.normal(size=2);ray/=np.linalg.norm(ray)
    payload={"payload_kind":"python_glswt_local_rays","local_dimension":2,"positions":[[0,0,0]],"supercell_shape":[1,1,1],"q_path":[[0,0,0]],"initial_local_rays":[{"cell":[0,0,0],"site":0,"vector":_complex_payload(ray)}],"pair_couplings":[],"onsite_terms":[{"site":0,"matrix":a.tolist()} for a in [x,z,-(x+z)]]}
    r=run_python_glswt_driver(payload);k=r["dispersion"][0]["numerical_diagnostics"]
    print(json.dumps({"seed":seed,"status":r["status"],"stationary":r["diagnostics"]["stationarity"]["is_stationary"],"minimum":k["minimum_hessian_eigenvalue"],"bounds":k["hessian_roundoff_bounds"],"bands":k["bands"]}))
