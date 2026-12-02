"""Snapshot probe: same RNG streams, compare before/after moment accumulation."""
import json
from pathlib import Path
import sys
import numpy as np

root=Path(sys.argv[1]);target=Path(sys.argv[2])
sys.path.insert(0,str(root/'translation-invariant-spin-model-simplifier/scripts'))
from quantum.tests.test_retained_ed import pair_model,canonical,encoded
from quantum.sse_driver import compile_sse
from quantum.sse_multilevel import sample_multilevel_chain

arrays={};diagnostics={}
for name,d in [('spin1',3),('spin3half',4),('su3',3)]:
    s=(d-1)/2;m=np.arange(d)-s;z=np.diag(m)
    p=np.diag(np.sqrt(s*(s+1)-m[:-1]*(m[:-1]+1)),-1)
    pair=np.kron(z,z)+.5*(np.kron(p,p.T)+np.kron(p.T,p))
    if name=='su3':pair=-np.eye(d*d).reshape(d,d,d,d).transpose(1,0,2,3).reshape(d*d,d*d)
    raw=pair_model(d,[],[(0,0,[1,0,0],pair)])
    raw['physical_observables']={'schema_version':'local-observables/v1','operators':[
        {'observable_id':'moment','site':0,'basis_ref':'basis:retained_local','components':['z'],
         'units':'dimensionless','coordinate_frame':'global_cartesian','matrices':[encoded(z)]}]}
    plan=compile_sse(canonical(raw),{'supercell_shape':[8,1,1],'temperatures':[1.],
         'observable_id':'moment','component':'z','correlation_pairs':[[0,1]]})
    arrays[name],diagnostics[name]=sample_multilevel_chain(plan,1.,burn_in=200,sweeps=1000,interval=1,seed=415)
np.savez(target,**arrays)
target.with_suffix('.json').write_text(json.dumps(diagnostics,indent=2)+'\n')
