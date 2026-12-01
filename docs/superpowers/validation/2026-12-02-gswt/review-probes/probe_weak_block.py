import json,numpy as np
from lswt.python_glswt_driver import run_python_glswt_driver
for weak in [-1e-20,1e-20]:
    p={"payload_kind":"python_glswt_local_rays","local_dimension":3,"positions":[[0,0,0]],"supercell_shape":[1,1,1],"q_path":[[0,0,0]],"initial_local_rays":[{"cell":[0,0,0],"site":0,"vector":[1,0,0]}],"pair_couplings":[],"onsite_terms":[{"site":0,"matrix":np.diag([0.,weak,1.]).tolist()}]}
    r=run_python_glswt_driver(p);k=r["dispersion"][0]["numerical_diagnostics"]
    print(json.dumps({"weak":weak,"status":r["status"],"bands":k["bands"],"negative_curvature_count":k["negative_curvature_count"],"bounds":k["hessian_roundoff_bounds"]}))
