import sys,tracemalloc,json,numpy as np
sys.path.insert(0,sys.argv[1]+'/scripts')
from quantum.sse_driver import compile_sse
from quantum.tests.test_retained_ed import canonical,pair_model
model=canonical(pair_model(3,[],[]))
base=model['local_hilbert']['sites'][0]['basis_ref']
m=np.diag([-1.,0.,1.]).tolist()
model['physical_observables']={'schema_version':'local-observables/v1','operators':[
 {'observable_id':'moment','site':0,'basis_ref':base,'components':['c'+str(i) for i in range(10000)],
  'units':'test','coordinate_frame':'local','matrices':[m for i in range(10000)]}]}
request={'supercell_shape':[1,1,1],'temperatures':[1.],'sweeps':4,'burn_in':0,'chains':2,
 'observable_id':'moment','component':'c0','max_memory_mb':4}
tracemalloc.start()
try:
 p=compile_sse(model,request)
 print(json.dumps({'accepted':True,'estimated':p['estimated_workspace_bytes'],
  'budget':4*1024**2,'peak_new_allocations':tracemalloc.get_traced_memory()[1]}))
except Exception as exc:print(type(exc).__name__,str(exc))

