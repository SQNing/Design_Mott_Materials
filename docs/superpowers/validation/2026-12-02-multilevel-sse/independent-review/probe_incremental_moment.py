from decimal import Decimal, localcontext
import sys, json, hashlib
from pathlib import Path
import numpy as np
sys.path.insert(0,sys.argv[1]+'/scripts')
from quantum.sse_multilevel import _measurement, vertex_weight
values=np.array([[-1e16,0.,1e16],[1.,2.,3.]])
states=[(2,0),(0,2),(1,1)]
kernel_matrix=np.eye(9)
kernel_matrix[np.ix_([2,4,6],[2,4,6])]+=1.
kernel={'sites':[0,1],'matrix':kernel_matrix,'dimensions':[3,3],'charges':[[0,1,2],[0,1,2]]}
plan={'moment_values':values,'moment_offsets':np.zeros(2),'order_phases':np.ones(2,complex),
 'correlation_pairs':[],'beta':1.}
rows=[]
for cut in range(3):
 cycle=states[cut:]+states[:cut]
 codes=np.array([cycle[i]+cycle[(i+1)%3] for i in range(3)])
 assert all(vertex_weight(kernel,c)>0 for c in codes)
 assert all(sum(c[:2])==sum(c[2:]) for c in codes)
 observed=_measurement(np.array(cycle[0]),codes,np.zeros(3,int),[kernel],plan)
 with localcontext() as ctx:
  ctx.prec=100
  exact=[sum(Decimal.from_float(values[i,digit]) for i,digit in enumerate(s)) for s in cycle]
  expected=sum(exact)/Decimal(len(exact))
 rows.append({'cut':cut,'codes':codes.tolist(),'exact_moments':list(map(str,exact)),
  'expected_mean':str(expected),'observed_mean':float(observed[2])})
print(json.dumps({'source_sha256':hashlib.sha256((Path(sys.argv[1])/'scripts/quantum/sse_multilevel.py').read_bytes()).hexdigest(),
 'all_vertices_positive_and_charge_legal':True,'trace_closed':True,'cycles':rows},indent=2))

