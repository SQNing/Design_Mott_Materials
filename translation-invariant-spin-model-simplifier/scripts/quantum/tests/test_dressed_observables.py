"""Bond-dressed observables are measured as local sums, including overlaps."""
import copy
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from quantum.tests.test_retained_ed import pair_model, canonical, encoded
from common.physical_observables import prepare_physical_measurement, measure_state_vector
from research.contracts import restore_complex


def corrected_model():
    x=np.array([[0.,1.],[1.,0.]])
    y=np.array([[0.,-1j],[1j,0.]])
    z=np.diag([1.,-1.])
    bare=[z,x]
    left=[.13*np.kron(x,z),.07*np.kron(y,x)]
    right=[.05*np.kron(z,y),-.09*np.kron(x,z)]
    raw=pair_model(2,[(0,z)],[(0,0,[1,0,0],np.kron(x,x))])
    raw['physical_observables']={'schema_version':'local-observables/v1','operators':[
        {'observable_id':'moment','site':0,'basis_ref':'basis:retained_local',
         'components':['a','b'],'units':'mu_B','coordinate_frame':'input',
         'matrices':[encoded(m) for m in bare],
         'projection':{'kind':'second_order_schrieffer_wolff'},
         'bond_corrections':[{'source':0,'target':0,'translation':[1,0,0],
             'anchor':anchor,'matrices':[encoded(m) for m in matrices],'order':2}
             for anchor,matrices in [('source',left),('target',right)]]}]}
    return raw,bare,left,right


def embed(matrix,sites,n):
    """Independent full-space digit enumeration (test sizes only)."""
    basis=list(np.ndindex(*([2]*n)))
    result=np.zeros((2**n,2**n),complex)
    outside=set(range(n))-set(sites)
    for i,row in enumerate(basis):
        for j,col in enumerate(basis):
            if all(row[k]==col[k] for k in outside):
                a=sum(row[k]*2**(len(sites)-s-1) for s,k in enumerate(sites))
                b=sum(col[k]*2**(len(sites)-s-1) for s,k in enumerate(sites))
                result[i,j]=matrix[a,b]
    return result


def test_dressed_means_overlapping_correlations_and_four_site_products():
    raw,bare,left,right=corrected_model();n=4
    plan=prepare_physical_measurement(canonical(raw),{'supercell_shape':[n,1,1],
        'observables':['physical_observables','physical_correlations'],'observable_momenta':[[.17,0,0]]})
    rng=np.random.default_rng(54);psi=rng.normal(size=2**n)+1j*rng.normal(size=2**n)
    psi/=np.linalg.norm(psi)
    operators=[[embed(bare[a],[i],n)+embed(left[a],[i,(i+1)%n],n)
                +embed(right[a],[(i-1)%n,i],n) for a in range(2)] for i in range(n)]
    result=measure_state_vector(plan,psi)['operators'][0]
    expected=[[np.vdot(psi,o@psi).real for o in row] for row in operators]
    np.testing.assert_allclose(result['expectations'],expected,atol=2e-13)
    reference=np.array([[[[np.vdot(psi,operators[i][a]@operators[j][b]@psi)
        for b in range(2)] for j in range(n)] for a in range(2)] for i in range(n)])
    np.testing.assert_allclose(restore_complex(result['correlations']['tensor']),reference,atol=3e-13)
    assert any(len(q['sites'])==4 for q in plan['queries'])


def test_basis_change_transforms_the_ordered_pair_corrections():
    from research.reductions import transform_model
    raw,_,_,_=corrected_model()
    u=np.array([[1.,1j],[1j,1.]])/np.sqrt(2)
    original=canonical(raw)
    changed,_=transform_model(original,{'kind':'change_local_basis','unitary':u.tolist()})
    first=original['physical_observables']['operators'][0]['bond_corrections']
    second=changed['physical_observables']['operators'][0]['bond_corrections']
    pair=np.kron(u,u)
    for left,right in zip(first,second):
        for a,b in zip(left['matrices'],right['matrices']):
            np.testing.assert_allclose(restore_complex(b),pair.conj().T@np.asarray(restore_complex(a))@pair,atol=1e-14)


@pytest.mark.parametrize('change',[{'anchor':'missing'},{'source':9},{'translation':[.5,0,0]},
                                  {'matrices':[[[0.,1.],[1.,0.]]]*2}])
def test_invalid_pair_correction_is_not_silently_ignored(change):
    raw,_,_,_=corrected_model()
    raw['physical_observables']['operators'][0]['bond_corrections'][0].update(change)
    with pytest.raises(ValueError,match='correction|pair|anchor'):
        canonical(raw)


def test_wrapped_self_pair_and_unaffordable_correlation_workspace_are_rejected():
    raw,_,_,_=corrected_model()
    with pytest.raises(ValueError,match='distinct|self'):
        prepare_physical_measurement(canonical(raw),{'supercell_shape':[1,1,1],
            'observables':['physical_observables']})
    with pytest.raises(ValueError,match='workspace'):
        prepare_physical_measurement(canonical(raw),{'supercell_shape':[20,1,1],
            'observables':['physical_correlations'],'max_memory_mb':.01})


def test_eigenstate_charge_uses_bond_corrections_in_the_actual_state_action():
    from types import SimpleNamespace
    from quantum.eigenstate_operators import retained_state_operators
    raw,bare,left,right=corrected_model();n=4
    cluster=SimpleNamespace(local_dimension=2,site_count=n,shape=(n,1,1),basis_count=1,
        terms=[((i,),bare[0]) for i in range(n)])
    options={'charges':[{'name':'total','observable_id':'moment','component':'a'}],
        'tolerance':1e-10,'permutations':[]}
    op=retained_state_operators(canonical(raw),cluster,options)[0]
    expected=sum(embed(bare[0],[i],n)+embed(left[0],[i,(i+1)%n],n)
                 +embed(right[0],[(i-1)%n,i],n) for i in range(n))
    np.testing.assert_allclose(op.apply(np.eye(2**n))+op.identity_offset*np.eye(2**n),expected,atol=1e-14)
    assert op.conservation['status']=='not_verified'


def test_unconnected_response_estimators_refuse_to_drop_pair_corrections():
    from quantum.dynamical_response import prepare_dynamics
    from lswt.general_spectral_weights import spectral_selection
    from quantum.sse_driver import compile_sse
    raw,_,_,_=corrected_model();model=canonical(raw)
    with pytest.raises(ValueError,match='bond-corrected'):
        prepare_dynamics(model,{'dynamics':{'observable_id':'moment'}},backend='ed',dimension=16)
    with pytest.raises(ValueError,match='bond-corrected'):
        spectral_selection(model['physical_observables'],{'observable_id':'moment'},2,1)
    h=np.diag([.25,-.25,-.25,.25]);h[1,2]=h[2,1]=-.5
    supported=pair_model(2,[(0,np.zeros((2,2)))],[(0,0,[1,0,0],h)])
    supported['physical_observables']=raw['physical_observables']
    with pytest.raises(ValueError,match='bond-corrected'):
        compile_sse(canonical(supported),{'supercell_shape':[4,1,1],'temperatures':[1.],
            'observable_id':'moment','component':'a'})


@pytest.mark.parametrize('sector',[False,True])
def test_dressed_eigenstate_charge_budget_precedes_expansion(monkeypatch,sector):
    import common.physical_observables as operators
    from quantum.retained_ed import prepare_retained_ed
    from quantum.product_sectors import prepare_product_ed
    raw,_,_,_=corrected_model()
    record=raw['physical_observables']['operators'][0];template=record['bond_corrections'][0]
    record['bond_corrections']=[{**copy.deepcopy(template),'translation':[4*k+1,0,0]} for k in range(1000)]
    model=canonical(raw)
    def reject_expansion(*args,**kwargs):pytest.fail('dressed charge expanded before workspace refusal')
    monkeypatch.setattr(operators,'physical_local_terms',reject_expansion)
    request={'supercell_shape':[4,1,1],'observables':False,'max_memory_mb':.3,
        'eigenstate_analysis':{'charges':[{'name':'total','observable_id':'moment','component':'a'}]}}
    with pytest.raises(ValueError,match='workspace|max_memory_mb'):
        (prepare_product_ed if sector else prepare_retained_ed)(model,request)


def test_physical_plan_budget_precedes_decoding_matrix_copies(monkeypatch):
    import common.physical_observables as operators
    raw,_,_,_=corrected_model();model=canonical(raw)
    def reject_decoding(*args,**kwargs):pytest.fail('physical matrices decoded before budget refusal')
    monkeypatch.setattr(operators,'validate_physical_observables',reject_decoding)
    with pytest.raises(ValueError,match='workspace'):
        prepare_physical_measurement(model,{'supercell_shape':[4,1,1],
            'observables':['physical_correlations'],'max_memory_mb':.001})


def test_bare_scalar_split_is_included_in_correlation_query_budget():
    raw=pair_model(2,[(0,np.zeros((2,2)))],[])
    raw['physical_observables']={'schema_version':'local-observables/v1','operators':[
        {'observable_id':'test','site':0,'basis_ref':'basis:retained_local','components':['a'],
         'units':'one','coordinate_frame':'input','matrices':[encoded(np.array([[1.,.1],[.1,1.]]))]}]}
    with pytest.raises(ValueError,match='workspace'):
        prepare_physical_measurement(canonical(raw),{'supercell_shape':[12,1,1],
            'observables':['physical_observables','physical_correlations'],'max_memory_mb':.3})


@pytest.mark.parametrize('matrix',[np.eye(2),np.array([[0.,1j],[-1j,0.]])])
def test_large_cancelling_bond_terms_preserve_weak_means_correlations_and_charges(matrix):
    from types import SimpleNamespace
    from quantum.eigenstate_operators import retained_state_operators
    raw=pair_model(2,[(0,matrix)],[])
    raw['physical_observables']={'schema_version':'local-observables/v1','operators':[
        {'observable_id':'test','site':0,'basis_ref':'basis:retained_local','components':['a'],
         'units':'one','coordinate_frame':'input','matrices':[encoded(matrix)],
         'bond_corrections':[{'source':0,'target':0,'translation':[1,0,0],
            'anchor':anchor,'order':2,'matrices':[encoded(operator)]}
            for anchor,operator in [('source',1e16*np.kron(matrix,np.eye(2))),
                                    ('target',-1e16*np.kron(np.eye(2),matrix))]]}]}
    model=canonical(raw);n=2
    plan=prepare_physical_measurement(model,{'supercell_shape':[2,1,1],
        'observables':['physical_observables','physical_correlations']})
    psi=np.array([1.,2j,.7j,-.2]);psi/=np.linalg.norm(psi)
    measured=measure_state_vector(plan,psi)['operators'][0]
    exact=[embed(matrix,[i],n) for i in range(n)]
    np.testing.assert_allclose(np.asarray(measured['expectations']).ravel(),
        [np.vdot(psi,o@psi).real for o in exact],atol=1e-14)
    np.testing.assert_allclose(np.asarray(restore_complex(measured['correlations']['tensor'])).reshape(n,n),
        [[np.vdot(psi,a@b@psi) for b in exact] for a in exact],atol=1e-14)
    cluster=SimpleNamespace(local_dimension=2,site_count=n,shape=(n,1,1),basis_count=1,
        terms=[((i,),matrix) for i in range(n)])
    charge=retained_state_operators(model,cluster,{'charges':[{'name':'total',
        'observable_id':'test','component':'a'}],'permutations':[],'tolerance':1e-10})[0]
    np.testing.assert_allclose(charge.apply(np.eye(4))+charge.identity_offset*np.eye(4),sum(exact),atol=1e-14)


@pytest.mark.parametrize('pair',[False,True])
def test_small_diagonal_entries_survive_operator_sum_simplification(pair):
    raw=pair_model(2,[(0,np.zeros((2,2)))],[])
    op={'observable_id':'weak','site':0,'basis_ref':'basis:retained_local','components':['a'],
        'units':'one','coordinate_frame':'input','matrices':[encoded(np.diag([1.,1e-20]))]}
    if pair:
        op['matrices']=[encoded(np.zeros((2,2)))]
        op['bond_corrections']=[{'source':0,'target':0,'translation':[1,0,0],
            'anchor':'source','order':2,'matrices':[encoded(np.diag([1.,0.,0.,1e-20]))]}]
    raw['physical_observables']={'schema_version':'local-observables/v1','operators':[op]}
    plan=prepare_physical_measurement(canonical(raw),{'supercell_shape':[2,1,1],
        'observables':['physical_observables','physical_correlations']})
    measured=measure_state_vector(plan,np.array([0.,0.,0.,1.]))['operators'][0]
    np.testing.assert_allclose(measured['expectations'],1e-20,rtol=1e-13,atol=0.)
    np.testing.assert_allclose(restore_complex(measured['correlations']['tensor']),1e-40,rtol=1e-13,atol=0.)


@pytest.mark.parametrize('backend',['dmrg','vmc'])
def test_dressed_physical_observables_in_real_backends(tmp_path,backend):
    from research.examples import request_for
    from research.workflow import prepare_research_task,execute_research_action
    raw,bare,left,right=corrected_model();n=4
    # One component still has overlapping and four-site pair products.
    record=raw['physical_observables']['operators'][0]
    record['components']=record['components'][:1];record['matrices']=record['matrices'][:1]
    for correction in record['bond_corrections']:correction['matrices']=correction['matrices'][:1]
    x=np.array([[0.,1.],[1.,0.]])
    h=sum(embed(bare[0],[i],n)+embed(np.kron(x,x),[i,(i+1)%n],n) for i in range(n))
    _,vectors=np.linalg.eigh(h);psi=vectors[:,0]
    operators=[embed(bare[0],[i],n)+embed(left[0],[i,(i+1)%n],n)
        +embed(right[0],[(i-1)%n,i],n) for i in range(n)]
    task='quantum_ground_state_'+backend;run=tmp_path/backend
    request=request_for(raw,'Validate dressed measurements.',[task])
    request['budget'].pop('max_wall_time_seconds',None)
    assert prepare_research_task(request,run)['status']=='ready'
    settings={'supercell_shape':[n,1,1],'max_memory_mb':2048,'seed':7,
        'observables':['physical_observables','physical_correlations']}
    settings.update({'dmrg_sweeps':8,'dmrg_maxdim':16} if backend=='dmrg' else
        {'vmc_sampler':'full_sum','vmc_n_iter':600,'vmc_learning_rate':.03,'vmc_variance_tol':1e-5})
    result=execute_research_action(run,{'action_id':'dressed','type':'calculate','task':task,
        'reason':'Compare anchored pair corrections with an electronic-basis-independent dense oracle.',
        'settings':settings},wait=True)
    assert result['scientific_status']=='usable_within_scope',result
    measured=result['calculation']['physical_observables']['operators'][0]
    tolerance=1e-8 if backend=='dmrg' else .004
    np.testing.assert_allclose(np.asarray(measured['expectations']).ravel(),
        [np.vdot(psi,o@psi).real for o in operators],atol=tolerance)
    corr=np.asarray(restore_complex(measured['correlations']['tensor'])).reshape(n,n)
    np.testing.assert_allclose(corr,[[np.vdot(psi,a@b@psi) for b in operators] for a in operators],atol=tolerance)


def test_four_site_thermal_observable_with_mixed_dimensions_live():
    from quantum.thermal_mps import solve_local_purification
    from scipy.linalg import expm
    dims=[2,3,2,2]
    locals=[np.diag(np.arange(d)*.2)+.07*np.ones((d,d)) for d in dims]
    # Deliberately non-Hermitian, and reversed ordered factors.
    rng=np.random.default_rng(78);matrix=rng.normal(size=(24,24))+1j*rng.normal(size=(24,24))
    order=[3,1,0,2]
    result=solve_local_purification(dims,[((i,),h) for i,h in enumerate(locals)],
        {'betas':[.7],'mps_maxdim':2,'mps_beta_step':.35,'mps_order':[2,0,3,1],
         'max_memory_mb':2048,'mps_convergence_tolerance':1e-9},
        observables={'four':[(order,matrix)]})
    assert result['status']=='ok',result
    rho=np.ones((1,1),complex)
    for site in order:
        density=expm(-.7*locals[site]);density/=np.trace(density)
        rho=np.kron(rho,density)
    got=restore_complex(result['grid'][0]['observables']['four']['value'])
    assert got==pytest.approx(np.trace(rho@matrix),abs=2e-12)
