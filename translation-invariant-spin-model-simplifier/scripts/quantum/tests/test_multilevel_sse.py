"""Multivalued SSE vertices: balance, trace closure and independent spectra."""
import itertools
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))


def spin_one_pair():
    z=np.diag([-1.,0.,1.]);p=np.sqrt(2.)*np.diag(np.ones(2),-1)
    return np.kron(z,z)+.5*(np.kron(p,p.T)+np.kron(p.T,p))


def test_multilevel_scattering_obeys_pairwise_detailed_balance():
    from quantum.sse_multilevel import scattering_options,vertex_weight
    d=3;h=spin_one_pair();h[~np.eye(9,dtype=bool)]*=-1
    k=4*np.eye(9)-h
    kernel={'sites':[0,1],'matrix':k,'dimensions':[d,d],
            'charges':[[0,1,2],[0,1,2]]}
    for digits in itertools.product(range(d),repeat=4):
        weight=vertex_weight(kernel,digits)
        if not weight:continue
        for entrance in range(4):
            for new in range(d):
                if new==digits[entrance]:continue
                intermediate=list(digits);intermediate[entrance]=new
                options=scattering_options(kernel,intermediate)
                assert sum(option['probability'] for option in options)==pytest.approx(1.)
                for option in options:
                    final=intermediate.copy();final[option['leg']]=option['digit']
                    reverse=[o for o in scattering_options(kernel,intermediate)
                             if o['leg']==entrance and o['digit']==digits[entrance]]
                    assert len(reverse)==1
                    assert weight*option['probability']==pytest.approx(
                        vertex_weight(kernel,final)*reverse[0]['probability'],abs=1e-13)


def test_local_sign_gauge_reproduces_complete_multilevel_matrix():
    from quantum.sse_multilevel import prepare_multilevel_operators
    from quantum.retained_operators import compile_retained_operators
    from quantum.tests.test_retained_ed import canonical,pair_model,dense_reference
    h=spin_one_pair()
    model=canonical(pair_model(3,[(0,np.diag([.2,0,.2]))],[(0,0,[1,0,0],h)]))
    operators=compile_retained_operators(model,[2,1,1])
    spec=prepare_multilevel_operators(operators,{},512*1024**2)
    rebuilt=spec['constant_offset']*np.eye(9)
    for kernel in spec['kernels']:
        matrix=kernel['matrix'];sites=kernel['sites']
        if len(sites)==1:matrix=np.kron(matrix,np.eye(3)) if sites[0]==0 else np.kron(np.eye(3),matrix)
        rebuilt-=matrix
    g=np.diag(np.kron(*spec['gauge']))
    original=dense_reference(3,[2,1,1],1,[(0,np.diag([.2,0,.2]))],[(0,0,[1,0,0],h)])
    np.testing.assert_allclose(rebuilt,g@original@g,atol=1e-14)
    assert all(np.min(k['matrix'])>=0 for k in spec['kernels'])
    assert spec['charge_certificate']['status']=='conserved'


def test_multilevel_compiler_and_explicit_relabelled_charge():
    from quantum.sse_driver import compile_sse
    from quantum.tests.test_retained_ed import canonical,pair_model
    order=[1,0,2];u=np.eye(3)[order];h=np.kron(u,u)@spin_one_pair()@np.kron(u,u).T
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],h)]))
    with pytest.raises(ValueError,match='charge|conserv'):
        compile_sse(model,{'supercell_shape':[4,1,1],'temperatures':[1.]})
    plan=compile_sse(model,{'supercell_shape':[4,1,1],'temperatures':[1.],
        'sse_charges':[{'name':'ordered_m','local_values':[0,-1,1]}]})
    assert plan['algorithm']=='multilevel_directed_loop' and plan['local_dimension']==3


def test_multilevel_sse_refuses_unsupported_charge_and_sign_classes():
    from quantum.sse_driver import compile_sse
    from quantum.tests.test_retained_ed import canonical,pair_model
    h=spin_one_pair();base={'supercell_shape':[3,1,1],'temperatures':[1.]}
    with pytest.raises(ValueError,match='sign'):
        compile_sse(canonical(pair_model(3,[],[(0,0,[1,0,0],h)])),base)
    with pytest.raises(ValueError,match='nondegenerate|distinct'):
        compile_sse(canonical(pair_model(3,[],[(0,0,[1,0,0],h)])),
                    {**base,'sse_charges':[{'name':'bad','local_values':[0,0,0]}]})
    x=np.array([[0,1,0],[1,0,0],[0,0,0.]])
    with pytest.raises(ValueError,match='conserv'):
        compile_sse(canonical(pair_model(3,[(0,x)],[])),base)


def test_three_level_permutation_worldlines_sample_all_colors_and_close():
    from quantum.sse_multilevel import sample_multilevel_chain
    # H=-P on one bond. Symmetric/antisymmetric multiplicities are 6 and 3.
    d=3;swap=np.eye(9).reshape(3,3,3,3).transpose(1,0,2,3).reshape(9,9)
    kernel={'sites':[0,1],'matrix':2*np.eye(9)+swap,'dimensions':[d,d],
            'charges':[list(range(d)),list(range(d))]}
    plan={'site_count':2,'local_dimension':3,'kernels':[kernel],'string_length':32,
        'loop_updates':2,'moment_offsets':np.zeros(2),'moment_values':np.tile([-1.,0.,1.],(2,1)),
        'scattering_cache_budget_bytes':1024**2}
    beta=.8
    samples,diagnostics=sample_multilevel_chain(plan,beta,burn_in=500,sweeps=12000,interval=1,seed=31)
    other,_=sample_multilevel_chain(plan,beta,burn_in=500,sweeps=12000,interval=1,seed=32)
    from common.mc_statistics import independent_blocks,jackknife_blocks
    blocks,stats=independent_blocks([samples[:,:2],other[:,:2]])
    observed,error=jackknife_blocks(blocks,lambda m:np.array([2-m[0]/beta]))
    exact=-(6*np.exp(beta)-3*np.exp(-beta))/(6*np.exp(beta)+3*np.exp(-beta))
    assert stats['passed'],stats
    assert abs(observed[0]-exact)<6*error[0]
    assert diagnostics['trace_verified'] and diagnostics['offdiagonal_visits']>0
    assert all(count>0 for count in diagnostics['local_digit_visits'])
    assert np.mean(samples[:,6])==pytest.approx(beta*np.mean(samples[:,3]),abs=1e-12)


def test_spin_one_ordinary_public_compilation():
    from quantum.tests.helpers import chain_model
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from quantum.sse_driver import compile_sse
    plan=compile_sse(compile_canonical_hamiltonian(chain_model()),
        {'spin':1.,'supercell_shape':[4,1,1],'temperatures':[1.]})
    assert plan['local_dimension']==3 and plan['physical_definition']['observable_id']=='spin'
    np.testing.assert_array_equal(plan['moment_values'],np.tile([1.,0.,-1.],(4,1)))


def test_sse_charge_labels_do_not_inherit_itensor_integer_storage_limit():
    from quantum.sse_driver import compile_sse
    from quantum.tests.test_retained_ed import canonical,pair_model
    h=-np.eye(9).reshape(3,3,3,3).transpose(1,0,2,3).reshape(9,9)
    plan=compile_sse(canonical(pair_model(3,[],[(0,0,[1,0,0],h)])),
        {'supercell_shape':[2,1,1],'temperatures':[1.],
         'sse_charges':[{'name':'Q','local_values':[0,10**30,10**30+1]}]})
    assert plan['loop_charge']['normalized_local_values'][0]==[0,10**30,10**30+1]


def test_multilevel_controls_budgets_and_other_task_routing():
    from quantum.tests.helpers import chain_model
    from quantum.tests.test_retained_ed import canonical,pair_model
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from quantum.sse_driver import compile_sse
    from research.adapters import capability_for
    from three_dimensional.workflow import run_three_dimensional_workflow
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],spin_one_pair())]))
    settings={'supercell_shape':[4,1,1],'temperatures':[1.]}
    for invalid in ({'max_memory_mb':.01},{'sse_charges':None},
        {'sse_charges':[{'name':'Q','local_values':[0,1,2],'total':2}]}):
        with pytest.raises(ValueError):compile_sse(model,{**settings,**invalid})
    request={'supercell_shape':[2,1,1],'spin':.5,'sse_charges':[{'name':'N','local_values':[0,1]}]}
    for task in ['quantum_low_energy','quantum_ground_state_dmrg','quantum_ground_state_vmc']:
        cap=capability_for(compile_canonical_hamiltonian(chain_model()),task,request)
        assert cap['status']=='unsupported' and 'sse_charges' in cap['blocker']
        assert run_three_dimensional_workflow(chain_model(),{**request,'task':task})['status']!='ok'


def test_charge_memory_preflight_precedes_default_label_allocation(monkeypatch):
    from types import SimpleNamespace
    import quantum.sse_multilevel as module
    def forbidden_range(*args):
        raise AssertionError('charge labels allocated before budget check')
    monkeypatch.setattr(module,'range',forbidden_range,raising=False)
    operators=SimpleNamespace(site_count=1,local_dimension=10**12,terms=[],basis_count=1)
    for request in ({},{'sse_charges':[{'name':'Q','local_values':[0]}]}):
        with pytest.raises(ValueError,match='memory|workspace'):
            module.prepare_multilevel_operators(operators,request,1024**2)


def test_physical_input_copy_budget_is_checked_before_decoding(monkeypatch):
    import quantum.sse_driver as module
    from quantum.tests.test_retained_ed import canonical,pair_model
    from quantum.tests.test_sse_qmc import measured
    raw=measured(pair_model(3,[],[]),np.diag([-1.,0.,1.]))
    model=canonical(raw);op=model['physical_observables']['operators'][0]
    op['components']=['c'+str(i) for i in range(10000)]
    op['matrices']=[op['matrices'][0]]*10000
    def forbidden_decode(*args):raise AssertionError('physical block copied before budget check')
    monkeypatch.setattr(module,'validate_physical_observables',forbidden_decode)
    with pytest.raises(ValueError,match='memory|workspace'):
        module.compile_sse(model,{'supercell_shape':[1,1,1],'temperatures':[1.],
            'observable_id':'moment','component':'c0','max_memory_mb':4,
            'sweeps':4,'burn_in':0,'chains':2})


def test_auto_thermal_accepts_verified_multilevel_vertices():
    from quantum.thermal_driver import prepare_thermal
    from quantum.tests.test_retained_ed import canonical,pair_model
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],spin_one_pair())]))
    plan=prepare_thermal(model,{'supercell_shape':[8,1,1],'temperatures':[1.],
        'thermal_exact_threshold':1,'max_memory_mb':256})
    assert plan['method']=='sse' and plan['selection']['sse_eligible']


@pytest.mark.parametrize('legacy',[{'method':'ftlm'},{'samples':4}])
def test_legacy_thermal_cannot_silently_ignore_sse_charge_controls(legacy):
    from quantum.thermal_driver import uses_generic_thermal
    from quantum.tests.helpers import chain_model
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from research.adapters import capability_for
    request={'spin':.5,'supercell_shape':[4,1,1],'temperatures':[1.],**legacy,
             'sse_settings':{'sse_charges':[{'name':'bad','local_values':[0,0]}]}}
    assert uses_generic_thermal(request)
    capability=capability_for(compile_canonical_hamiltonian(chain_model()),'quantum_thermodynamics',request)
    assert capability['status']=='unsupported',capability


@pytest.mark.parametrize('kind',['spin_one','permutation','nonconserved_moment','spin_three_halves'])
def test_public_multilevel_sse_thermal_estimators_against_independent_ed(kind):
    from quantum.sse_driver import solve_sse
    from quantum.tests.test_retained_ed import canonical,pair_model,dense_reference
    from quantum.tests.test_sse_qmc import measured,thermal_reference
    d=3;n=4;beta=.8;h=spin_one_pair();onsite=np.diag([.11,0,-.11]);moment=np.diag([-1.,0.,1.])
    if kind=='spin_three_halves':
        d=4;m=np.arange(d)-1.5;p=np.diag(np.sqrt(1.5*2.5-m[:-1]*(m[:-1]+1)),-1)
        moment=np.diag(m);h=np.kron(moment,moment)+.5*(np.kron(p,p.T)+np.kron(p.T,p))
        onsite=-.11*moment
    if kind=='permutation':
        h=-np.eye(9).reshape(3,3,3,3).transpose(1,0,2,3).reshape(9,9)
    if kind=='nonconserved_moment':moment=np.diag([1.,-.3,1.])
    raw=measured(pair_model(d,[(0,onsite)],[(0,0,[1,0,0],h)]),moment)
    full=dense_reference(d,[n,1,1],1,[(0,onsite)],[(0,0,[1,0,0],h)])
    local=moment.diagonal()[np.array(list(itertools.product(range(d),repeat=n)))]
    expected=thermal_reference(full,beta,local)
    result=solve_sse(canonical(raw),{'supercell_shape':[n,1,1],'temperatures':[1/beta],
        'quantum_method':'sse','observable_id':'moment','component':'z','correlation_pairs':[[0,1]],
        'burn_in':1000,'sweeps':8000,'chains':4,'seed':412})
    row=result['grid'][0]
    assert result['status']=='ok',row['diagnostics']
    for name,value in expected.items():
        observed=row['correlations'][0] if name=='correlation' else row[name]
        assert observed['stderr'] is not None and observed['stderr']>0,(name,observed)
        assert abs(observed['value']-value)<max(.01,6*observed['stderr']),(name,value,observed)
    assert all(run['trace_verified'] and min(run['local_digit_visits'])>0 for run in row['chains'])


def test_cache_budget_does_not_change_multilevel_markov_chain():
    from quantum.sse_multilevel import sample_multilevel_chain
    from quantum.sse_driver import compile_sse
    from quantum.tests.test_retained_ed import canonical,pair_model
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],spin_one_pair())]))
    plan=compile_sse(model,{'supercell_shape':[4,1,1],'temperatures':[1.]})
    settings={'burn_in':10,'sweeps':30,'interval':1,'seed':51}
    cached,first=sample_multilevel_chain(plan,1.,**settings)
    uncached,second=sample_multilevel_chain({**plan,'scattering_cache_budget_bytes':0},1.,**settings)
    np.testing.assert_array_equal(cached,uncached)
    assert first['scattering_cache_entries']>0 and second['scattering_cache_entries']==0


def test_order_moments_preserve_cancelled_large_scalar_offsets():
    from quantum.sse_multilevel import _measurement,constant_columns
    plan={'moment_values':np.array([[0.,2.,-2.],[0.,0.,0.],[0.,0.,0.]]),
          'moment_offsets':np.array([1e16,1.,-1e16]),'order_phases':np.ones(3,complex),
          'beta':.7,'kernels':[],'correlation_pairs':[]}
    for digit,expected in enumerate([1.,3.,-1.]):
        row=_measurement(np.array([digit,0,0]),np.empty((0,4),int),[],[],plan)
        assert row[7]==expected**2 and row[8]==expected**4
    assert not {7,8}&constant_columns(plan)


def test_time_averaged_moment_is_stable_under_a_worldline_cut_change():
    from quantum.sse_multilevel import _measurement
    plan={'moment_values':np.array([[-1e16,0.,1e16],[1.,2.,3.]]),
          'moment_offsets':np.zeros(2),'order_phases':np.ones(2,complex),
          'beta':.7,'correlation_pairs':[]}
    states=[(2,0),(0,2),(1,1)];matrix=np.zeros((9,9));matrix[np.ix_([2,4,6],[2,4,6])]=1.
    kernel={'sites':[0,1],'matrix':matrix,'dimensions':[3,3],'charges':[[0,1,2],[0,1,2]]}
    values=[]
    for cut in range(3):
        path=states[cut:]+states[:cut]
        codes=np.array([list(path[i])+list(path[(i+1)%3]) for i in range(3)])
        values.append(_measurement(np.array(path[0]),codes,[0,0,0],[kernel],plan))
    assert all(row[2]==2. for row in values),values
    for row in values[1:]:np.testing.assert_allclose(row[2:9],values[0][2:9],rtol=1e-15,atol=0)


def test_averaged_power_keeps_representable_subnormal_moment():
    from quantum.sse_multilevel import _measurement
    count=4096;scale=1e-80
    plan={'moment_values':np.full((1,3),scale),'moment_offsets':np.zeros(1),
          'order_phases':np.ones(1,complex),'beta':1.,'correlation_pairs':[]}
    kernel={'sites':[0],'matrix':np.eye(3),'dimensions':[3],'charges':[[0,1,2]]}
    row=_measurement(np.array([0]),np.zeros((count,4),int),np.zeros(count,int),[kernel],plan)
    assert row[4]==scale**4 and row[8]==scale**4
    assert 1-row[8]/(3*row[7]*row[7])==pytest.approx(2/3)


def test_cancelling_input_terms_cannot_hide_a_broken_charge():
    from quantum.sse_driver import compile_sse
    from quantum.retained_operators import compile_retained_operators
    from quantum.tests.test_retained_ed import canonical,pair_model
    x=np.zeros((3,3));x[0,1]=x[1,0]=1.
    model=canonical(pair_model(3,[(0,scale*x) for scale in [1e16,1e-20,-1e16]],[]))
    finite=compile_retained_operators(model,[1,1,1])
    np.testing.assert_array_equal(finite.terms[0][1],1e-20*x)
    with pytest.raises(ValueError,match='conserv'):
        compile_sse(model,{'supercell_shape':[1,1,1],'temperatures':[1.]})


@pytest.mark.parametrize('ordinary',[True,False])
def test_multilevel_public_research_workflow(tmp_path,ordinary):
    from quantum.tests.helpers import chain_model
    from quantum.tests.test_retained_ed import pair_model
    from quantum.tests.test_sse_qmc import measured
    from research.examples import request_for
    from research.workflow import prepare_research_task,execute_research_action
    settings={'quantum_method':'sse','supercell_shape':[4,1,1],'temperatures':[1.],
              'burn_in':500,'sweeps':4000,'chains':4,'seed':17}
    if ordinary:
        raw=chain_model();settings['spin']=1.
    else:
        u=np.eye(3)[[1,0,2]];h=np.kron(u,u)@spin_one_pair()@np.kron(u,u).T
        raw=measured(pair_model(3,[],[(0,0,[1,0,0],h)]),np.diag([0.,-1.,1.]))
        settings.update(observable_id='moment',component='z',
                        sse_charges=[{'name':'Q','local_values':[0,-1,1]}])
    run=tmp_path/'multilevel'
    view=prepare_research_task(request_for(raw,'Compute supplied multilevel thermal model.',
                                          ['quantum_thermodynamics']),run)
    assert view['status']=='ready',view
    response=execute_research_action(run,{'action_id':'sse','type':'calculate',
        'task':'quantum_thermodynamics','reason':'Measure the supplied Hamiltonian.',
        'settings':settings},wait=True)
    result=response['calculation']
    assert result['method']=='quantum-sse-multilevel_directed_loop'
    assert result['compilation']['charge_certificate']['status']=='conserved'
    assert result['grid'][0]['energy_per_site']['value'] is not None
