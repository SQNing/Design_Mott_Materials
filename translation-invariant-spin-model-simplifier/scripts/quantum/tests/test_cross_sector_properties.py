"""Outside-sector operator action is part of the observable, not an error."""
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from test_retained_ed import pair_model,canonical,encoded,run_ed
from test_product_sectors import exchange
from test_eigenstate_analysis import charge_model


def spin_pair_model():
    raw=pair_model(2,[],[(0,0,[1,0,0],exchange(2))])
    raw['physical_observables']=charge_model(np.zeros((2,2)))['physical_observables']
    return raw


def triplet_request():
    return {'supercell_shape':[2,1,1],'eigenvalues':'all',
        'charge_sectors':[{'name':'N','local_values':[0,1],'total':1}],
        'symmetry_sector':{'generators':[{'name':'swap','sites':[1,0]}],'characters':{'swap':1}},
        'eigenstate_analysis':{'charges':[{'name':'Mx','observable_id':'spin','component':'x'}]},
        'observables':['entanglement','physical_observables','physical_correlations','local_density_matrices']}


def test_triplet_variance_retains_action_outside_charge_and_irrep():
    from quantum.product_sectors import solve_product_ed
    result=solve_product_ed(canonical(spin_pair_model()),triplet_request())
    state=result['eigenstate_analysis']['states'][0]
    q=state['quantum_numbers']['Mx']
    assert q['expectation']==pytest.approx(0,abs=1e-12)
    assert q['variance']==pytest.approx(1.) and not q['sharp'] and q['value'] is None
    assert result['eigenstate_analysis']['operators']['Mx']['conservation']['status']=='conserved'
    assert state['properties']['entanglement']['von_neumann_entropy']==pytest.approx(1.)
    from research.contracts import restore_complex
    measured=state['physical_observables']['operators'][0]
    corr=np.asarray(restore_complex(measured['correlations']['tensor']))
    assert corr[0,0,0,0]==pytest.approx(.25) and corr[0,0,1,0]==pytest.approx(.25)


def test_large_empty_charge_basis_keeps_full_variance_without_full_hilbert():
    from quantum.product_sectors import solve_product_ed
    result=solve_product_ed(canonical(charge_model(np.eye(2))),{
        'supercell_shape':[80,1,1],'eigenvalues':1,'max_memory_mb':32,
        'charge_sectors':[{'name':'N','local_values':[0,1],'total':0}],
        'eigenstate_analysis':{'charges':[{'name':'Mx','observable_id':'spin','component':'x'}]}})
    assert result['sector']['sector_dimension']==1
    assert result['eigenstate_analysis']['states'][0]['quantum_numbers']['Mx']['variance']==pytest.approx(20.)


def transitions(target_total=2,target_eigenvalues='all'):
    return {'source_states':[0],
        'operators':[{'name':'raise_0','terms':[{'sites':[0],'matrix':encoded(np.array([[0,0],[1,0]]))}]}],
        'targets':[{'name':'target','charge_sectors':[{'name':'N','local_values':[0,1],'total':target_total}],
            'eigenvalues':target_eigenvalues}]}


def test_cross_charge_transition_matches_exact_triplet_sum_rule():
    from quantum.product_sectors import solve_product_ed
    result=solve_product_ed(canonical(spin_pair_model()),{**triplet_request(),'eigenstate_transitions':transitions()})
    response=result['eigenstate_transitions']
    entry=response['operators'][0]
    assert entry['total_strength']==pytest.approx([.5])
    assert entry['targets'][0]['resolved_strength']==pytest.approx([.5])
    assert entry['targets'][0]['unresolved_strength']==pytest.approx([0.],abs=1e-12)
    assert entry['targets'][0]['weights'][0]==pytest.approx([.5])
    assert entry['targets'][0]['energy_differences'][0]==pytest.approx([0.],abs=1e-12)
    assert response['status']=='ok'


@pytest.mark.parametrize('scale',[1.,1e-7,1e-100])
def test_wrong_target_retains_missing_spectral_weight(scale):
    from quantum.product_sectors import solve_product_ed
    plan=transitions(0)
    plan['operators'][0]['terms'][0]['matrix']=encoded(scale*np.array([[0,0],[1,0]]))
    result=solve_product_ed(canonical(spin_pair_model()),{**triplet_request(),'eigenstate_transitions':plan})
    target=result['eigenstate_transitions']['operators'][0]['targets'][0]
    assert target['resolved_strength']==pytest.approx([0.])
    assert target['unresolved_strength']==pytest.approx([.5*scale**2],rel=1e-12,abs=0.)
    assert target['relative_unresolved_norm']==pytest.approx([1.])
    assert not target['full_operator_weight_resolved']


def test_reachable_sparse_action_keeps_complex_interference_and_large_codes():
    from quantum.sector_properties import reachable_action
    n=70;states=np.zeros((1,n),int);codes=np.array([0],object)
    plus=np.array([[0,0],[1j,0]],complex)
    action=reachable_action([((0,),plus),((0,),-.5*plus)],states,codes,2,8)
    assert action.codes.tolist()==[2**69]
    np.testing.assert_allclose(action.matrix.toarray(),[[.5j]])
    assert action.outside_norm(np.ones(1))==pytest.approx(.5)


def test_public_cross_sector_properties_and_transition_report(tmp_path):
    result,_=run_ed(tmp_path,spin_pair_model(),**triplet_request(),eigenstate_transitions=transitions())
    assert result['scientific_status']=='usable_within_scope',result
    assert result['calculation']['eigenstate_transitions']['status']=='ok'


def test_transition_and_schmidt_memory_guards():
    from quantum.sector_properties import reachable_action,selected_entanglement
    states=np.indices((2,)*8).reshape(8,-1).T;codes=np.arange(256)
    with pytest.raises(ValueError,match='max_memory_mb'):
        reachable_action([((0,),np.ones((2,2)))],states,codes,2,.001)
    with pytest.raises(ValueError,match='max_memory_mb'):
        selected_entanglement(states,np.ones(256)/16,[0,1,2,3],2,.001)


def test_transition_between_irreps_retains_selection_rule_and_weight():
    from quantum.product_sectors import solve_product_ed
    request=triplet_request()
    request['symmetry_sector']['characters']['swap']=-1
    target={k:request[k] for k in ('charge_sectors','symmetry_sector')}
    target['symmetry_sector']={**target['symmetry_sector'],'characters':{'swap':1}}
    request['eigenstate_transitions']={'operators':[{'name':'local_z','terms':[
        {'sites':[0],'matrix':encoded(np.diag([-.5,.5]))}]}],
        'targets':[{'name':'triplet',**target,'eigenvalues':'all'}]}
    result=solve_product_ed(canonical(spin_pair_model()),request)
    response=result['eigenstate_transitions']['operators'][0]
    assert response['total_strength']==pytest.approx([.25])
    assert response['targets'][0]['resolved_strength']==pytest.approx([.25])
    assert response['targets'][0]['unresolved_strength']==pytest.approx([0.],abs=1e-12)
    assert response['targets'][0]['energy_differences'][0][0]>0


def test_ordinary_spin_mixed_irrep_properties_use_full_spin_action():
    from helpers import chain_model
    from three_dimensional.workflow import run_three_dimensional_workflow
    result=run_three_dimensional_workflow(chain_model(),{'task':'quantum_low_energy',
        'spin':.5,'supercell_shape':[2,1,1],'eigenvalues':'all',
        'symmetry_sector':{'generators':[{'name':'h','local_unitary':
            (np.array([[1,1],[1,-1]])/np.sqrt(2)).tolist()}],'characters':{'h':1}},
        'eigenstate_analysis':True,'observables':['correlations','structure_factor','entanglement']})
    assert result['status']=='ok',result
    calculation=result['calculation']
    for state in calculation['eigenstate_analysis']['states']:
        number=state['quantum_numbers']['total_spin_squared']
        assert number['good_quantum_number'] and number['spin']==pytest.approx(1.)
        np.testing.assert_allclose(state['properties']['correlations']['matrix'],[[.75,.25],[.25,.75]],atol=1e-12)
    # The h-even triplet row is not invariant under Sz. A zero projected
    # eigenvalue must not erase its physical variance outside that irrep.
    assert any(s['quantum_numbers']['total_sz']['variance']>.1 for s in calculation['eigenstate_analysis']['states'])


def test_block_specific_conservation_does_not_overwrite_full_cluster_certificate():
    from helpers import spin_bond_model
    from three_dimensional.workflow import run_three_dimensional_workflow
    model=spin_bond_model(np.eye(3),[[0,0,0]],[(0,0,[1,0,0],np.diag([0.,0.,1.]))])
    calculation=run_three_dimensional_workflow(model,{'task':'quantum_low_energy','spin':.5,
        'supercell_shape':[4,1,1],'eigenvalues':'all','eigenstate_analysis':True,
        'symmetry_sector':{'generators':[{'name':'T','sites':[1,2,3,0]}]}})['calculation']
    full=calculation['eigenstate_analysis']['operators']['total_spin_squared']['conservation']
    assert full['scope']=='full_cluster' and full['status']=='not_verified'
    statuses={b['operator_diagnostics']['total_spin_squared']['conservation']['status'] for b in calculation['blocks']}
    assert statuses=={'conserved','not_conserved'}
    for state in calculation['eigenstate_analysis']['states']:
        certificate=calculation['blocks'][state['block']]['operator_diagnostics']['total_spin_squared']['conservation']
        if certificate['status']=='not_conserved':
            assert not state['quantum_numbers']['total_spin_squared']['good_quantum_number']


def test_all_blocks_vector_retention_is_charged_before_eigensolver():
    from quantum.product_sectors import prepare_product_ed
    model=canonical(pair_model(2,[(0,np.diag([0.,1.]))],[]))
    request={'supercell_shape':[8,1,1],'eigenvalues':4,'observables':['gaps'],
        'symmetry_sector':{'generators':[{'name':'T','sites':list(range(1,8))+[0]}]}}
    gaps=prepare_product_ed(model,request)
    retained=prepare_product_ed(model,request,_return_state_data=True)
    assert not gaps['retain_vectors'] and retained['retain_vectors']
    vectors=64*len(retained['states'])*sum(min(4,q.shape[1]) for _,q in retained['blocks'])
    assert retained['estimated_workspace_bytes']>=retained['resident_bytes']+vectors
    assert retained['estimated_workspace_bytes']>gaps['estimated_workspace_bytes']


@pytest.mark.parametrize('explicit_source',[False,True])
def test_source_numerical_failure_keeps_structured_transition_status(monkeypatch,explicit_source):
    import quantum.product_sectors as module
    from scipy.sparse.linalg import ArpackError
    def fail(*args,**kwargs):raise ArpackError(-9999)
    monkeypatch.setattr(module,'_lowest_eigenpairs',fail)
    plan={'operators':[{'name':'x','terms':[{'sites':[0],'matrix':encoded(np.eye(2))}]}],
        'targets':[{'name':'full','eigenvalues':'all'}]}
    if explicit_source:plan['source_states']=[0]
    result=module.solve_product_ed(canonical(pair_model(2,[(0,np.array([[0,1],[1,0]]))],[])),
        {'supercell_shape':[1,1,1],'eigenvalues':1,'eigenstate_transitions':plan})
    assert result['status']=='inconclusive' and result['blocks'][0]['numerical_issue']
    assert result['eigenstate_transitions']['status']=='inconclusive'


def test_automatic_and_fixed_operator_names_cannot_be_overwritten():
    from helpers import chain_model
    from three_dimensional.workflow import run_three_dimensional_workflow
    result=run_three_dimensional_workflow(chain_model(),{'task':'quantum_low_energy','spin':.5,
        'supercell_shape':[2,1,1],'eigenvalues':'all',
        'symmetry_sector':{'generators':[{'name':'T','sites':[1,0]}]},
        'eigenstate_analysis':{'permutations':[{'name':'total_sz','sites':[1,0]}]}})
    assert result['status']!='ok' and 'names must be distinct' in str(result)
    from quantum.product_sectors import solve_product_ed
    request=triplet_request()
    request['eigenstate_analysis']={'permutations':[{'name':'N','sites':[1,0]}]}
    with pytest.raises(ValueError,match='names must be distinct'):
        solve_product_ed(canonical(spin_pair_model()),request)


@pytest.mark.parametrize('task',['classical_ground_state','quantum_ground_state_dmrg','quantum_thermodynamics'])
def test_transition_requests_cannot_be_silently_ignored_by_other_tasks(task):
    from research.adapters import capability_for
    from helpers import chain_model
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from three_dimensional.workflow import run_three_dimensional_workflow
    settings={'supercell_shape':[2,1,1],'spin':.5,'eigenstate_transitions':transitions()}
    capability=capability_for(compile_canonical_hamiltonian(chain_model()),task,settings)
    assert capability['status']=='unsupported' and 'eigenstate_transitions' in capability['blocker']
    result=run_three_dimensional_workflow(chain_model(),{'task':task,**settings})
    assert result['status']!='ok' and 'eigenstate_transitions' in str(result)
