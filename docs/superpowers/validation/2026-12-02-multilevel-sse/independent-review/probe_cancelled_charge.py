import sys,json,numpy as np
sys.path.insert(0,sys.argv[1]+'/scripts')
from quantum.sse_driver import compile_sse
from quantum.tests.test_retained_ed import canonical,pair_model
x=np.array([[0.,1.,0.],[1.,0.,0.],[0.,0.,0.]])
model=canonical(pair_model(3,[(0,1e16*x),(0,1e-20*x),(0,-1e16*x)],[]))
print('source_terms',len(model['terms']))
try:
 plan=compile_sse(model,{'supercell_shape':[1,1,1],'temperatures':[1.],'sweeps':4,'chains':2})
 print('ACCEPTED',plan['charge_certificate'],'kernels',len(plan['kernels']),'offset',plan['constant_offset'])
except Exception as exc:print(type(exc).__name__,str(exc))

