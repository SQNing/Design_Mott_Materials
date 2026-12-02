import sys,json,hashlib,numpy as np
from pathlib import Path
from contextlib import contextmanager
sys.path.insert(0,sys.argv[1]+'/scripts')
import quantum.sse_runtime as runtime
import quantum.sse_driver as driver
from quantum.tests.test_sse_runtime import problem
from quantum.tests.helpers import chain_model
from common.canonical_hamiltonian import compile_canonical_hamiltonian
root=Path(sys.argv[1])
model,settings=problem()
plan=driver.compile_sse(model,settings)
identity=runtime._identity(plan)
read_bytes=Path.read_bytes
def changed(p):return read_bytes(p)+(b'\n# dependency change\n' if p.name=='mc_statistics.py' else b'')
Path.read_bytes=changed
assert runtime._identity(plan)!=identity
Path.read_bytes=read_bytes
print('STATISTICS_SOURCE_CHANGE_REJECTABLE',True)
cp=runtime.ChainCheckpoint(root/'integrity.npz','integrity',1,False,10**6)
cp.save({'samples':np.array([[1.,2.]]),'next_sweep':1})
with np.load(cp.path,allow_pickle=False) as archive:content={k:archive[k] for k in archive.files}
content['samples'][0,0]=2.
corrupted=root/'integrity-rewritten.npz'
np.savez(corrupted,**content)
try:runtime.ChainCheckpoint(corrupted,'integrity',1,True,10**6).load()
except ValueError as exc:print('REWRITTEN_CONTENT_REJECTED',str(exc))
else:raise AssertionError('rewritten content accepted')
model=compile_canonical_hamiltonian(chain_model())
base={'spin':1.,'supercell_shapes':[[2,1,1],[4,1,1]],'temperatures':[1.],
 'burn_in':2,'sweeps':4,'chains':2,'checkpoint_interval':1}
request={**base,'checkpoint_dir':str(root/'partial-sizes')}
resumed=driver.solve_sse_finite_size(model,{**request,'resume':True})
expected=driver.solve_sse_finite_size(model,{k:v for k,v in base.items() if k!='checkpoint_interval'})
assert [x['grid'] for x in resumed['sizes']]==[x['grid'] for x in expected['sizes']]
print('RESUMED_SIZE_GRIDS_EQUAL_UNINTERRUPTED',True)
try:driver.solve_sse_finite_size(model,{**request,'resume':True,'supercell_shapes':[[2,1,1],[6,1,1]]})
except ValueError as exc:print('CHANGED_SIZE_LIST_REJECTED',str(exc))
else:raise AssertionError('size list mismatch accepted')
newreq={**base,'checkpoint_dir':str(root/'interrupted-initialization')}
old_lock=runtime._directory_lock
@contextmanager
def interrupted_lock(directory,identity,resume):
 if Path(directory).name=='size-4x1x1':
  raise RuntimeError('interrupted before second child manifest creation')
 with old_lock(directory,identity,resume):yield
runtime._directory_lock=interrupted_lock
try:driver.solve_sse_finite_size(model,newreq)
except RuntimeError as exc:print('INITIALIZATION_INTERRUPT',str(exc))
runtime._directory_lock=old_lock
assert not (Path(newreq['checkpoint_dir'])/'size-4x1x1').exists()
result=driver.solve_sse_finite_size(model,{**newreq,'resume':True})
assert [x['grid'] for x in result['sizes']]==[x['grid'] for x in expected['sizes']]
print('UNSTARTED_CHILD_INITIALIZED_ON_RESUME',True)
files=['quantum/sse_runtime.py','quantum/sse_driver.py','quantum/sse_multilevel.py','quantum/sse_qmc.py','common/mc_statistics.py','common/accurate_sums.py']
(root/'source-hashes.json').write_text(json.dumps({p:hashlib.sha256((root/'scripts'/p).read_bytes()).hexdigest() for p in files},indent=2))

