import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1]+'/scripts')
import quantum.sse_driver as driver
from quantum.tests.helpers import chain_model
from common.canonical_hamiltonian import compile_canonical_hamiltonian
model=compile_canonical_hamiltonian(chain_model())
request={'spin':1.,'supercell_shapes':[[2,1,1],[4,1,1]],'temperatures':[1.],
 'burn_in':2,'sweeps':4,'chains':2,'checkpoint_interval':1,
 'checkpoint_dir':str(Path(sys.argv[1])/'partial-sizes')}
original=driver.solve_sse
def interrupt(model,settings):
 if settings['supercell_shape']==[4,1,1]:raise RuntimeError('interruption before second size starts')
 return original(model,settings)
driver.solve_sse=interrupt
try:driver.solve_sse_finite_size(model,request)
except Exception as exc:print('INTERRUPT',type(exc).__name__,str(exc))
driver.solve_sse=original
try:
 result=driver.solve_sse_finite_size(model,{**request,'resume':True})
 print('RESUME_RETURNED',result['status'])
except Exception as exc:print('RESUME_FAILED',type(exc).__name__,str(exc))
print('DIRS',[p.name for p in Path(request['checkpoint_dir']).iterdir()])

