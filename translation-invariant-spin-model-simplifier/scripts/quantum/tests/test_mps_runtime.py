"""Purification restart and arithmetic must preserve the requested Gibbs state."""
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))


def _case(complex_h=False,fixed=False):
    x=np.array([[0.,1.],[1.,0.]]);y=np.array([[0.,-1j],[1j,0.]]);z=np.diag([1.,-1.])
    h=.3*(np.kron(x,x)+np.kron(y,y))
    if complex_h:h=h+.07*(np.kron(x,y)-np.kron(y,x))
    terms=[((0,1),h),((1,2),h),((0,),.2*z),((1,),.3*z)]
    settings={'betas':[0.,.2,.4],'mps_maxdim':8,'mps_beta_step':.05,
        'mps_convergence_tolerance':1e-3,'basis_samples':24,'seed':41,'max_memory_mb':256}
    if fixed:settings['charge_sectors']=[{'name':'Q','local_values':[0,1],'total':1}]
    else:settings['conserved_charges']=[{'name':'Q','local_values':[0,1]}]
    return [2]*3,terms,settings,{'complex':[ ((0,),x+1j*z) ]}


def test_restart_controls_are_validated_before_execution(tmp_path):
    from quantum.thermal_mps import prepare_local_purification
    dims,terms,request,obs=_case()
    spec=prepare_local_purification(dims,terms,{**request,'mps_checkpoint_dir':str(tmp_path/'run'),
        'mps_checkpoint_interval':2},observables=obs)
    assert spec['runtime']['checkpoint_interval']==2
    assert spec['runtime']['resume'] is False
    assert not (tmp_path/'run').exists()
    for controls in [{'mps_resume':True},{'mps_resume':'yes'},{'mps_checkpoint_interval':0},
                     {'mps_checkpoint_dir':''}]:
        with pytest.raises(ValueError):prepare_local_purification(dims,terms,{**request,**controls})


def test_real_arithmetic_requires_exactly_real_hamiltonian():
    from quantum.thermal_mps import prepare_local_purification
    h=np.diag([0.,1.]);o=np.array([[0.,1j],[1.,0.]])
    spec=prepare_local_purification([2],[((0,),h)],{'betas':[.2]},observables={'complex':[((0,),o)]})
    assert spec['arithmetic']=='real'
    tiny=h.astype(complex);tiny[0,1]=1e-30j;tiny[1,0]=-1e-30j
    other=prepare_local_purification([2],[((0,),tiny)],{'betas':[.2]})
    assert other['arithmetic']=='complex'


@pytest.mark.parametrize('complex_h,fixed',[(False,False),(True,True)])
def test_completed_purification_resume_preserves_samples_and_observables_live(tmp_path,complex_h,fixed):
    from quantum.thermal_mps import solve_local_purification
    dims,terms,request,observables=_case(complex_h,fixed)
    request.update(mps_checkpoint_dir=str(tmp_path/'job'),mps_checkpoint_interval=1)
    first=solve_local_purification(dims,terms,request,observables=observables)
    assert first['status'] in {'ok','inconclusive'},first
    second=solve_local_purification(dims,terms,{**request,'mps_resume':True},observables=observables)
    assert second['status']==first['status'],second
    assert second['execution']['new_steps']==0
    assert second['execution']['resumed_steps']>0
    assert second['backend']['state_arithmetic']==('complex' if complex_h else 'real')
    for a,b in zip(first['grid'],second['grid']):
        for key in ['energy','heat_capacity','entropy','log_partition_function']:
            assert a[key]['value']==pytest.approx(b[key]['value'],rel=0,abs=1e-12)
        assert a['basis_samples']['states']==b['basis_samples']['states']
        assert a['observables']==b['observables']
    with pytest.raises(ValueError,match='identity|incompatible'):
        solve_local_purification(dims,terms,{**request,'mps_resume':True,'mps_beta_step':.02},observables=observables)
    if not complex_h:
        import shutil
        corrupted=tmp_path/'corrupted';shutil.copytree(tmp_path/'job',corrupted)
        path=corrupted/'run-1.jls'
        with path.open('r+b') as handle:
            handle.seek(-1,2);byte=handle.read(1);handle.seek(-1,2);handle.write(bytes([byte[0]^1]))
        rejected=solve_local_purification(dims,terms,{**request,'mps_checkpoint_dir':str(corrupted),'mps_resume':True},observables=observables)
        assert rejected['status']=='error' and 'digest mismatch' in rejected['blocker'],rejected


@pytest.mark.parametrize('complex_h,fixed,target_run',[(False,False,1),(True,True,3)])
def test_actual_julia_interruption_recovers_next_complete_step_live(tmp_path,monkeypatch,complex_h,fixed,target_run):
    import json,subprocess,time
    import quantum.thermal_mps as backend
    dims,terms,request,obs=_case(complex_h,fixed)
    request.update(mps_checkpoint_dir=str(tmp_path/'interrupted'),mps_checkpoint_interval=1,mps_beta_step=.005)
    progress=tmp_path/'interrupted'/'progress.json'
    def interrupt_at_checkpoint(command,**kwargs):
        # Kill only this isolated test worker on a saved-step event, never on
        # a walltime deadline or an unrelated calculation.
        process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=kwargs['env'])
        stopped=False
        while process.poll() is None:
            if progress.exists():
                record=json.loads(progress.read_text())
                if record['pid']==process.pid and record['run']==target_run and record['steps']>=2 and not record['complete']:
                    process.kill();stopped=True;break
            time.sleep(.01)
        stdout,stderr=process.communicate()
        assert stopped,(stdout,stderr)
        return subprocess.CompletedProcess(command,process.returncode,stdout,stderr)
    with monkeypatch.context() as patch:
        patch.setattr(backend.subprocess,'run',interrupt_at_checkpoint)
        first=backend.solve_local_purification(dims,terms,request,observables=obs)
    assert first['status']=='error'
    resumed=backend.solve_local_purification(dims,terms,{**request,'mps_resume':True},observables=obs)
    reference=backend.solve_local_purification(dims,terms,{**request,'mps_checkpoint_dir':str(tmp_path/'reference')},observables=obs)
    assert resumed['status']==reference['status'] in {'ok','inconclusive'},(resumed,reference)
    assert resumed['execution']['resumed_steps']>=2
    assert 0<resumed['execution']['new_steps']<reference['execution']['new_steps']
    for a,b in zip(resumed['grid'],reference['grid']):
        for key in ('energy','heat_capacity','entropy','log_partition_function'):
            assert a[key]['value']==pytest.approx(b[key]['value'],abs=1e-12,rel=0)
        assert a['basis_samples']==b['basis_samples']
        for name in a['observables']:
            assert a['observables'][name]['value']==pytest.approx(b['observables'][name]['value'])


def test_runtime_controls_cannot_disappear_on_other_routes(tmp_path):
    from quantum.thermal_driver import prepare_thermal,uses_generic_thermal
    from quantum.mpo_compiler import validate_spin_variational_request
    from test_retained_ed import canonical,pair_model
    controls={'mps_checkpoint_dir':str(tmp_path/'job')}
    assert uses_generic_thermal({'method':'ftlm',**controls})
    with pytest.raises(ValueError,match='thermal MPS'):
        validate_spin_variational_request(controls)
    model=canonical(pair_model(2,[(0,np.diag([0.,1.]))],[]))
    with pytest.raises(ValueError,match='MPS'):
        prepare_thermal(model,{'supercell_shape':[2,1,1],'betas':[.2],'quantum_method':'auto',**controls})


def test_job_ownership_and_source_identity(tmp_path,monkeypatch):
    import quantum.mps_runtime as runtime
    from quantum.thermal_mps import prepare_local_purification
    manifest=tmp_path/'environment.toml';manifest.write_text('test environment')
    dims,terms,request,obs=_case()
    spec=prepare_local_purification(dims,terms,{**request,'mps_checkpoint_dir':str(tmp_path/'job')},observables=obs)
    with runtime.checkpoint_job(spec,manifest):
        with pytest.raises(ValueError,match='in use'):
            with runtime.checkpoint_job(spec,manifest):pass
    with pytest.raises(ValueError,match='not empty'):
        with runtime.checkpoint_job(spec,manifest):pass
    resumed={**spec,'runtime':{**spec['runtime'],'resume':True}}
    with runtime.checkpoint_job(resumed,manifest):pass
    manifest.write_text('changed environment')
    with pytest.raises(ValueError,match='identity'):
        with runtime.checkpoint_job(resumed,manifest):pass


def test_completed_state_semantic_checks_live(tmp_path):
    from contextlib import ExitStack
    import json,os,subprocess
    from quantum.thermal_mps import prepare_local_purification
    from quantum.mps_runtime import checkpoint_job
    from quantum.dmrg_driver import _julia_command,_DMRG_ENV
    with ExitStack() as stack:
        records=[]
        for fixed in (False,True):
            dims,terms,request,obs=_case(fixed=fixed)
            request.update(betas=[0.] if fixed else [.3],mps_maxdim=2 if fixed else 1,
                mps_cutoff=0.,mps_truncation_tolerance=1e-12,mps_checkpoint_dir=str(tmp_path/str(fixed)))
            spec=prepare_local_purification(dims,terms,request,observables=obs)
            records.append(stack.enter_context(checkpoint_job(spec,_DMRG_ENV/'Manifest.toml')))
        path=tmp_path/'cases.json';path.write_text(json.dumps(records))
        prefix,extra,available,_=_julia_command();assert available
        result=subprocess.run(prefix+[str(Path(__file__).with_name('check_purification_checkpoint.jl')),str(path)],
            capture_output=True,text=True,env={**os.environ,**extra})
        assert result.returncode==0,result.stdout+'\n'+result.stderr
