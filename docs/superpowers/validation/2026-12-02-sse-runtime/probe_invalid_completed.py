import sys,json,numpy as np
from pathlib import Path
sys.path.insert(0,sys.argv[1]+'/scripts')
from quantum.tests.test_sse_runtime import problem
from quantum.sse_driver import compile_sse
from quantum.sse_runtime import ChainCheckpoint
from quantum.sse_multilevel import sample_multilevel_chain
model,req=problem()
plan=compile_sse(model,{**req,'temperatures':[1.]})
path=Path(sys.argv[1])/'completed-invalid-string.npz'
cp=ChainCheckpoint(path,'probe',1,False,10**7)
before,diag=sample_multilevel_chain(plan,1.,burn_in=3,sweeps=8,interval=1,seed=31,checkpoint=cp)
state=ChainCheckpoint(path,'probe',1,True,10**7).load()
state['string'][0]=len(plan['kernels'])+17
state['expansion_order']=int(np.count_nonzero(state['string']>=0))
cp.save(state)
try:
 result,after=sample_multilevel_chain(plan,1.,burn_in=3,sweeps=8,interval=1,seed=31,
   checkpoint=ChainCheckpoint(path,'probe',1,True,10**7))
 print(json.dumps({'accepted_invalid_completed_checkpoint':True,'bad_bond':int(state['string'][0]),
  'kernel_count':len(plan['kernels']),'trace_verified':after['trace_verified'],
  'same_samples':bool(np.array_equal(before,result))}))
except Exception as exc:print(type(exc).__name__,str(exc))

