import sys,json,itertools,numpy as np
sys.path.insert(0,sys.argv[1]+'/scripts')
from quantum.sse_driver import compile_sse
from quantum.sse_multilevel import _measurement,constant_columns
from quantum.tests.test_retained_ed import canonical,pair_model,encoded
raw=pair_model(3,[],[],positions=[[0,0,0],[.2,0,0],[.4,0,0]])
matrices=[np.diag([1e16,1e16+2,1e16-2]),np.eye(3),-1e16*np.eye(3)]
raw['physical_observables']={'schema_version':'local-observables/v1','operators':[
 {'observable_id':'moment','site':i,'basis_ref':'basis:retained_local','components':['z'],
  'units':'test','coordinate_frame':'global_cartesian','matrices':[encoded(m)]} for i,m in enumerate(matrices)]}
p=compile_sse(canonical(raw),{'supercell_shape':[1,1,1],'temperatures':[1.],
 'observable_id':'moment','component':'z','sweeps':4,'chains':2})
p['beta']=1.
rows=[]
for digit in range(3):
 samples=_measurement(np.array([digit,0,0]),np.zeros((0,4),int),np.array([],int),[],p)
 rows.append(samples)
print(json.dumps({'offsets':p['moment_offsets'].tolist(),'centered_local':p['moment_values'].tolist(),
 'measured_order2':[r[7] for r in rows],'exact_order2':[1.,9.,1.],
 'measured_order4':[r[8] for r in rows],'exact_order4':[1.,81.,1.],
 'mean_order2':float(np.mean(rows,0)[7]),'exact_mean_order2':11/3},indent=2))

