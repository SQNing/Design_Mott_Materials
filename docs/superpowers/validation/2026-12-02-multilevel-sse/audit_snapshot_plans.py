"""Run on studio2 with one snapshot path; compare exact compiled SSE plans."""
import hashlib
import json
from pathlib import Path
import sys
import numpy as np

root=Path(sys.argv[1]);sys.path.insert(0,str(root/'translation-invariant-spin-model-simplifier/scripts'))
from quantum.tests.test_retained_ed import pair_model,canonical,encoded
from quantum.sse_driver import compile_sse
from research.contracts import json_safe

output={}
for name,d,shape in [('spin1-chain6',3,[6,1,1]),('spin3half-chain4',4,[4,1,1]),
                     ('spin1-chain64',3,[64,1,1]),('spin1-square256',3,[16,16,1]),
                     ('su3-chain256',3,[256,1,1])]:
    spin=(d-1)/2;m=np.arange(d)-spin;z=np.diag(m)
    p=np.diag(np.sqrt(spin*(spin+1)-m[:-1]*(m[:-1]+1)),-1)
    pair=np.kron(z,z)+.5*(np.kron(p,p.T)+np.kron(p.T,p))
    su3=name.startswith('su3')
    if su3:pair=-np.eye(d*d).reshape(d,d,d,d).transpose(1,0,2,3).reshape(d*d,d*d)
    raw=pair_model(d,[],[(0,0,np.eye(3,dtype=int)[a].tolist(),pair) for a,s in enumerate(shape) if s>1])
    raw['physical_observables']={'schema_version':'local-observables/v1','operators':[
        {'observable_id':'moment','site':0,'basis_ref':'basis:retained_local','components':['z'],
         'units':'dimensionless' if su3 else 'hbar','coordinate_frame':'global_cartesian','matrices':[encoded(z)]}]}
    plan=compile_sse(canonical(raw),{'supercell_shape':shape,'temperatures':[1.,2.],
         'quantum_method':'sse','observable_id':'moment','component':'z','burn_in':1000,
         'sweeps':8000,'chains':4,'seed':41031,'max_memory_mb':4096,'correlation_pairs':[[0,1]]})
    output[name]=hashlib.sha256(json.dumps(json_safe(plan),sort_keys=True).encode()).hexdigest()
print(json.dumps(output,indent=2))
