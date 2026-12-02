"""Runtime changes must preserve actual chains, not just their mean energy."""
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))


def problem(kind='multilevel'):
    from quantum.tests.test_retained_ed import canonical,pair_model
    from quantum.tests.test_multilevel_sse import spin_one_pair
    if kind=='multilevel':d=3;onsite=[];pair=spin_one_pair()
    else:
        d=2;x=np.array([[0.,1.],[1.,0.]]);z=np.diag([1.,-1.])
        onsite=[(0,-.7*x)] if kind=='ising' else []
        pair=-np.kron(z,z) if kind=='ising' else np.kron(z,z)+np.kron(x,x)+np.kron(np.array([[0,-1j],[1j,0]]),np.array([[0,-1j],[1j,0]]))
    return canonical(pair_model(d,onsite,[(0,0,[1,0,0],pair)])),{
        'supercell_shape':[4,1,1],'temperatures':[1.5,.9],
        'burn_in':20,'sweeps':120,'chains':2,'seed':13,'max_memory_mb':512}


@pytest.mark.parametrize('kind',['binary','ising','multilevel'])
def test_spawn_workers_preserve_every_statistic(kind):
    from quantum.sse_driver import solve_sse
    model,request=problem(kind)
    serial=solve_sse(model,{**request,'workers':1})
    parallel=solve_sse(model,{**request,'workers':2})
    assert serial['grid']==parallel['grid']
    assert parallel['execution']['workers']==2


@pytest.mark.parametrize('kind',['binary','ising','multilevel'])
def test_interrupted_closed_sweep_resumes_exactly(kind,tmp_path,monkeypatch):
    from quantum.sse_driver import compile_sse
    from quantum.sse_runtime import ChainCheckpoint
    from quantum.sse_qmc import sample_sse_chain
    from quantum.sse_multilevel import sample_multilevel_chain
    model,request=problem(kind);plan=compile_sse(model,request)
    sampler=sample_multilevel_chain if kind=='multilevel' else sample_sse_chain
    controls=dict(burn_in=20,sweeps=120,interval=3,seed=781)
    expected,diagnostics=sampler(plan,.7,**controls)
    checkpoint=ChainCheckpoint(tmp_path/'chain.npz','identity',7,False,10**7)
    original=checkpoint.save
    def interrupt(state):
        original(state)
        if state['next_sweep']>=35:raise RuntimeError('simulated interruption')
    monkeypatch.setattr(checkpoint,'save',interrupt)
    with pytest.raises(RuntimeError,match='simulated interruption'):
        sampler(plan,.7,checkpoint=checkpoint,**controls)
    resumed=ChainCheckpoint(tmp_path/'chain.npz','identity',7,True,10**7)
    actual,after=sampler(plan,.7,checkpoint=resumed,**controls)
    np.testing.assert_array_equal(actual,expected)
    assert after==diagnostics


def test_completed_resume_changes_workers_but_refuses_changed_physics(tmp_path,monkeypatch):
    import quantum.sse_runtime as runtime
    from quantum.sse_driver import solve_sse
    model,request=problem();settings={**request,'checkpoint_dir':str(tmp_path/'job'),'checkpoint_interval':17}
    first=solve_sse(model,{**settings,'workers':2})
    # A completed checkpoint must not sample another sweep.
    import quantum.sse_multilevel as multilevel
    monkeypatch.setattr(multilevel,'_linked',lambda *a:pytest.fail('reran a completed chain'))
    resumed=solve_sse(model,{**settings,'resume':True,'workers':1})
    assert first['grid']==resumed['grid']
    with pytest.raises(ValueError,match='identity|incompatible'):
        solve_sse(model,{**settings,'resume':True,'temperatures':[.4]})
    with pytest.raises(ValueError,match='exist|resume'):
        solve_sse(model,settings)


def test_corrupt_checkpoint_is_an_error_not_a_fresh_chain(tmp_path):
    from quantum.sse_runtime import ChainCheckpoint
    path=tmp_path/'chain.npz';path.write_bytes(b'incomplete checkpoint')
    with pytest.raises(ValueError,match='checkpoint'):
        ChainCheckpoint(path,'same',10,True,1024).load()


def test_checkpoint_header_budget_precedes_numpy_allocation(tmp_path,monkeypatch):
    import io,zipfile
    from quantum.sse_runtime import ChainCheckpoint
    header=io.BytesIO()
    np.lib.format.write_array_header_1_0(header,{'shape':(10**12,),
        'fortran_order':False,'descr':'<i8'})
    path=tmp_path/'bad-header.npz'
    with zipfile.ZipFile(path,'w') as archive:archive.writestr('spins.npy',header.getvalue())
    monkeypatch.setattr(np,'load',lambda *a,**k:pytest.fail('allocated before checking the NPY header'))
    with pytest.raises(ValueError,match='checkpoint'):
        ChainCheckpoint(path,'same',10,True,1024**2).load()


def test_runtime_preflight_rejects_invalid_controls_and_parallel_workspace():
    from quantum.sse_driver import compile_sse
    model,request=problem()
    for key,value in [('workers',True),('workers',0),('resume','yes'),('checkpoint_interval',0)]:
        with pytest.raises(ValueError):compile_sse(model,{**request,key:value})
    with pytest.raises(ValueError,match='checkpoint_dir'):
        compile_sse(model,{**request,'resume':True})
    estimate=compile_sse(model,request)['estimated_workspace_bytes']/1024**2
    with pytest.raises(ValueError,match='memory|workspace'):
        compile_sse(model,{**request,'max_memory_mb':estimate*1.05,'workers':2})


def test_generic_thermal_route_accepts_runtime_controls(tmp_path):
    from quantum.thermal_driver import prepare_thermal
    model,request=problem()
    result=prepare_thermal(model,{'quantum_method':'auto','thermal_exact_threshold':1,'supercell_shape':[4,1,1],
        'temperatures':[1.],'observables':False,'sse_settings':{'workers':2,
        'checkpoint_dir':str(tmp_path/'thermal'),'checkpoint_interval':20}})
    assert result['method']=='sse'


def test_runtime_settings_are_not_ignored_by_other_routes(tmp_path):
    from quantum.thermal_driver import prepare_thermal
    from quantum.mpo_compiler import validate_spin_variational_request
    from research.adapters import capability_for
    model,request=problem()
    with pytest.raises(ValueError,match='SSE.*runtime|runtime.*SSE'):
        prepare_thermal(model,{'quantum_method':'auto','supercell_shape':[4,1,1],
            'temperatures':[1.],'sse_settings':{'workers':2}})
    with pytest.raises(ValueError,match='SSE'):
        validate_spin_variational_request({'workers':2})
    answer=capability_for(model,'quantum_low_energy',{'backend':'ed','workers':2})
    assert answer['status']=='unsupported'


def test_finite_sizes_have_distinct_restart_directories(tmp_path):
    from quantum.sse_driver import prepare_sse_finite_size
    from quantum.tests.helpers import chain_model
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    requests=prepare_sse_finite_size(compile_canonical_hamiltonian(chain_model()),{
        'spin':1.,'supercell_shapes':[[4,1,1],[6,1,1]],'temperatures':[1.],
        'checkpoint_dir':str(tmp_path/'sizes'),'burn_in':10,'sweeps':100,'chains':2})
    paths=[r['checkpoint_dir'] for r in requests]
    assert len(set(paths))==2
    assert all(Path(p).parent==tmp_path/'sizes' for p in paths)


def test_directory_and_worker_lock_reject_concurrent_writers(tmp_path):
    from quantum.sse_driver import compile_sse
    from quantum.sse_runtime import SSERuntime,_chain_lock,_run_chain
    model,request=problem();request.update(checkpoint_dir=str(tmp_path/'locked'))
    plan=compile_sse(model,request)
    with SSERuntime(plan) as runtime:
        with pytest.raises(ValueError,match='active writer'):
            with SSERuntime(compile_sse(model,{**request,'resume':True})):pass
        path=tmp_path/'locked'/'temperature-0-chain-0.npz'
        with _chain_lock(path):
            with pytest.raises(ValueError,match='active writer'):
                _run_chain((plan,0,0,runtime.identity))


def test_public_research_runs_and_resumes_parallel_sse(tmp_path):
    from quantum.tests.helpers import chain_model
    from research.examples import request_for
    from research.workflow import prepare_research_task,execute_research_action
    run=tmp_path/'research';checkpoint=tmp_path/'checkpoints'
    view=prepare_research_task(request_for(chain_model(),'Compute thermal energy.',
        ['quantum_thermodynamics']),run)
    assert view['status']=='ready',view
    settings={'quantum_method':'sse','spin':1.,'supercell_shape':[4,1,1],
        'temperatures':[1.],'burn_in':20,'sweeps':120,'chains':2,'workers':2,
        'checkpoint_dir':str(checkpoint),'checkpoint_interval':10}
    def execute(name,options):
        response=execute_research_action(run,{'action_id':name,'type':'calculate',
            'task':'quantum_thermodynamics','reason':'Measure supplied model.',
            'settings':options},wait=True)
        return response['calculation']
    first=execute('initial',settings)
    resumed=execute('resumed',{**settings,'resume':True,'workers':1})
    assert first['execution']['workers']==2
    assert first['grid']==resumed['grid']
    assert len(list(checkpoint.glob('*.npz')))==2


@pytest.mark.parametrize('damage',['kernel','output','trace','counter','digits','cache'])
def test_completed_resume_verifies_worldline_and_diagnostics(tmp_path,monkeypatch,damage):
    from quantum.sse_driver import solve_sse
    from quantum.sse_runtime import ChainCheckpoint
    model,request=problem();request.update(temperatures=[1.],checkpoint_dir=str(tmp_path/'completed'))
    solve_sse(model,request)
    original=ChainCheckpoint.load
    def damaged(self):
        state=original(self)
        if damage=='kernel':
            state['string'][0]=21
            state['expansion_order']=int(np.count_nonzero(state['string']>=0))
        elif damage=='output':state['outputs'][0]=9
        elif damage=='trace':
            state['spins'][:]=[0,1,0,0];state['string'][:]=-1
            state['string'][0]=0;state['outputs'][:]=0;state['outputs'][0]=3
            state['expansion_order']=1
        elif damage=='counter':state['bounces']=state['visits']+1
        elif damage=='digits':state['digit_visits'][0]+=1
        else:state['cache_keys']=[[999,[0,0,0,0]]]
        return state
    monkeypatch.setattr(ChainCheckpoint,'load',damaged)
    with pytest.raises(ValueError,match='checkpoint'):
        solve_sse(model,{**request,'resume':True})


def test_partial_finite_size_job_resumes_unstarted_sizes(tmp_path,monkeypatch):
    import quantum.sse_driver as driver
    from quantum.tests.helpers import chain_model
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    model=compile_canonical_hamiltonian(chain_model())
    settings={'spin':1.,'supercell_shapes':[[4,1,1],[6,1,1]],'temperatures':[1.],
        'burn_in':10,'sweeps':120,'chains':2,'seed':9}
    expected=driver.solve_sse_finite_size(model,settings)
    original=driver.solve_sse
    def interrupted(model,request):
        if request['supercell_shape']==[6,1,1]:raise RuntimeError('before second size')
        return original(model,request)
    monkeypatch.setattr(driver,'solve_sse',interrupted)
    settings['checkpoint_dir']=str(tmp_path/'batch')
    with pytest.raises(RuntimeError,match='before second size'):
        driver.solve_sse_finite_size(model,settings)
    monkeypatch.setattr(driver,'solve_sse',original)
    resumed=driver.solve_sse_finite_size(model,{**settings,'resume':True})
    assert [r['grid'] for r in expected['sizes']]==[r['grid'] for r in resumed['sizes']]
    with pytest.raises(ValueError,match='incompatible'):
        driver.solve_sse_finite_size(model,{**settings,'resume':True,'supercell_shapes':[[4,1,1],[8,1,1]]})


@pytest.mark.parametrize('source',['mc_statistics.py','accurate_sums.py'])
def test_checkpoint_identity_covers_numerical_dependencies(monkeypatch,source):
    from quantum.sse_driver import compile_sse
    from quantum.sse_runtime import _identity
    model,request=problem();plan=compile_sse(model,request);before=_identity(plan)
    original=Path.read_bytes
    def changed(path):return original(path)+(b'\n' if path.name==source else b'')
    monkeypatch.setattr(Path,'read_bytes',changed)
    assert _identity(plan)!=before
