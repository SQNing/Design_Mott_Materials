"""Explicit charge MPS keeps ensemble semantics and complete-matrix checks."""
import itertools
import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))


def test_general_charge_count_seed_and_normalization_without_full_basis():
    from quantum.mps_charges import prepare_mps_charges
    charge,terms=prepare_mps_charges([3]*6,[],[{'name':'Sz','local_values':[-1,0,1],'total':0}],
        fixed=True,memory_mb=16,seed=7)
    assert charge['sector_dimension']=='141'
    assert charge['original_totals']==[0]
    assert sum([-1,0,1][i] for i in charge['initial_digits'])==0
    assert charge['totals']==[6]
    assert terms==[]


def test_canonical_bell_state_has_only_the_requested_physical_charge():
    from quantum.mps_charges import prepare_mps_charges
    dims=[2,3,2];order=[2,0,1]
    record={'name':'N','values_by_site':[[0,1],[0,1,2],[0,1]],'total':2}
    charge,_=prepare_mps_charges(dims,[],[record],fixed=True,canonical=True,
        order=order,memory_mb=16)
    assert charge['sector_dimension']=='4'
    state=np.ones((1,1),complex)
    for site,entries in enumerate(charge['canonical_bell']['tensors']):
        d=dims[order[site]]
        left=len(charge['canonical_bell']['bond_charges'][site])
        right=len(charge['canonical_bell']['bond_charges'][site+1])
        tensor=np.zeros((left,d*d,right))
        for entry in entries:
            digit=entry['digit'];tensor[entry['left'],digit*d+digit,entry['right']]=entry['amplitude']
        state=np.tensordot(state,tensor,axes=([-1],[0])).reshape(-1,right)
    vector=state.ravel()
    expected=np.zeros_like(vector)
    for digits in itertools.product(*(range(dims[i]) for i in order)):
        if sum(digits)!=2:continue
        code=0
        for site,digit in enumerate(digits):
            d=dims[order[site]];code=code*d*d+digit*d+digit
        expected[code]=.5
    np.testing.assert_allclose(vector,expected,atol=2e-15)


def test_full_gibbs_charges_do_not_silently_fix_a_total():
    from quantum.mps_charges import prepare_mps_charges
    charge,_=prepare_mps_charges([3]*128,[],[{'name':'Sz','local_values':[-1,0,1]}],
        fixed=False,memory_mb=4)
    assert charge['ensemble']=='full_gibbs'
    assert charge['totals'] is None and charge['canonical_bell'] is None
    assert charge['sector_dimension'] is None
    with pytest.raises(ValueError,match='total'):
        prepare_mps_charges([3]*2,[],[{'name':'Sz','local_values':[-1,0,1],'total':0}],fixed=False)


def test_complete_hamiltonian_charge_certificate_handles_cancelled_onsite_parts():
    from quantum.mps_charges import prepare_mps_charges
    x=np.array([[0.,1.],[1.,0.]]);z=np.diag([1.,-1.])
    terms=[((0,1),np.kron(x,np.eye(2))+np.kron(z,z)),((0,),-x)]
    charge,projected=prepare_mps_charges([2,2],terms,[{'name':'N','local_values':[0,1],'total':1}],fixed=True)
    full=np.zeros((4,4),complex)
    for sites,matrix in projected:
        full+=matrix if len(sites)==2 else np.kron(matrix,np.eye(2))
    np.testing.assert_allclose(full,np.kron(z,z),atol=0.)
    assert charge['certificate']['status']=='conserved'
    with pytest.raises(ValueError,match='conserve'):
        prepare_mps_charges([2,2],terms+[((0,),1e-100*x)],
            [{'name':'N','local_values':[0,1],'total':1}],fixed=True)


def test_neutral_part_is_taken_after_forming_the_full_observable_product():
    from quantum.mps_charges import prepare_mps_charges,neutral_matrix
    x=np.array([[0.,1.],[1.,0.]])
    charge,_=prepare_mps_charges([2,2],[],[{'name':'N','local_values':[0,1],'total':1}],fixed=True)
    np.testing.assert_array_equal(neutral_matrix([0],x,charge),np.zeros((2,2)))
    pair=neutral_matrix([0,1],np.kron(x,x),charge)
    expected=np.zeros((4,4));expected[1,2]=expected[2,1]=1.
    np.testing.assert_array_equal(pair,expected)


def test_charge_inputs_and_workspace_are_explicit():
    from quantum.mps_charges import prepare_mps_charges
    with pytest.raises(ValueError,match='empty'):
        prepare_mps_charges([2]*3,[],[{'name':'Q','local_values':[0,2],'total':1}],fixed=True)
    with pytest.raises(ValueError,match='integer'):
        prepare_mps_charges([2],[],[{'name':'Q','local_values':[0,.5],'total':0}],fixed=True)
    with pytest.raises(ValueError,match='workspace|max_memory_mb'):
        prepare_mps_charges([3]*60,[],[{'name':'Q','local_values':[-1,0,1],'total':0}],fixed=True,memory_mb=.001)


def spin_one_chain():
    from quantum.tests.test_retained_ed import pair_model,canonical,encoded
    z=np.diag([-1.,0.,1.]);plus=np.sqrt(2.)*np.diag(np.ones(2),-1)
    pair=np.kron(z,z)+.5*(np.kron(plus,plus.T)+np.kron(plus.T,plus))
    raw=pair_model(3,[(0,.1*z*z)],[(0,0,[1,0,0],pair)])
    raw['physical_observables']={'schema_version':'local-observables/v1','operators':[
        {'observable_id':'spin','site':0,'basis_ref':'basis:retained_local','components':['x','z'],
         'units':'hbar','coordinate_frame':'input','matrices':[encoded((plus+plus.T)/2),encoded(z)]}]}
    return canonical(raw)


def test_retained_dmrg_compiles_explicit_qn_sector_and_neutral_products():
    from quantum.mpo_compiler import compile_retained_opsum
    from common.physical_observables import query_matrix
    model=spin_one_chain()
    spec=compile_retained_opsum(model,{'supercell_shape':[4,1,1],
        'charge_sectors':[{'name':'Sz','local_values':[-1,0,1],'total':0}],
        'observables':['physical_observables','physical_correlations'],
        'mps_order':[2,0,3,1],'dmrg_maxdim':16,'dmrg_noise':1e-5})
    assert spec['charge_symmetry']['original_totals']==[0]
    assert spec['charge_symmetry']['sector_dimension']=='19'
    plan=spec['physical_measurement']
    first=plan['linear_combinations'][plan['groups'][0]['mean_indices'][0][0]]
    assert all(not np.any(query_matrix(plan['queries'][i])) for i in first)
    assert any(len(q['sites'])==2 and np.any(query_matrix(q)-np.diag(query_matrix(q).diagonal()))
               for q in plan['queries'])


def test_purification_compiler_preserves_full_and_fixed_ensemble_semantics():
    from quantum.thermal_mps import prepare_local_purification
    dimensions=[2,3,2]
    definitions=[{'name':'N','values_by_site':[[0,1],[0,1,2],[0,1]]}]
    terms=[((i,),np.diag(np.arange(d)*.1)) for i,d in enumerate(dimensions)]
    full=prepare_local_purification(dimensions,terms,{'betas':[0.,1.],
        'conserved_charges':definitions,'mps_maxdim':8})
    fixed=prepare_local_purification(dimensions,terms,{'betas':[0.,1.],
        'charge_sectors':[{**definitions[0],'total':2}],'mps_maxdim':8})
    assert full['log_hilbert_dimension']==pytest.approx(np.log(12.))
    assert fixed['log_hilbert_dimension']==pytest.approx(np.log(4.))
    assert full['charge_symmetry']['ensemble']=='full_gibbs'
    assert fixed['charge_symmetry']['ensemble']=='fixed_charge'
    assert fixed['charge_symmetry']['canonical_bell'] is not None


def test_public_charge_auto_routes_to_mps_and_rejects_ignored_controls():
    from quantum.thermal_driver import prepare_thermal
    request={'supercell_shape':[4,1,1],'betas':[0.], 'mps_maxdim':16,
        'conserved_charges':[{'name':'Sz','values_by_basis':[[-1,0,1]]}]}
    plan=prepare_thermal(spin_one_chain(),request)
    assert plan['method']=='mps' and plan['selection']['requested']=='auto'
    assert plan['spec']['charge_symmetry']['ensemble']=='full_gibbs'
    for update in ({'charge_sectors':[]},{'conserved_charges':[]},{'conserved_charges':None},
                   {'quantum_method':'exact'},{'random_samples':3}):
        with pytest.raises(ValueError):prepare_thermal(spin_one_chain(),{**request,**update})


@pytest.mark.parametrize('field',['charge_sectors','conserved_charges'])
@pytest.mark.parametrize('legacy',[{'method':'ftlm'},{'samples':4}])
def test_legacy_spin_thermal_cannot_silently_ignore_charge_ensemble(field,legacy):
    from quantum.tests.helpers import chain_model
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from research.adapters import capability_for
    from three_dimensional.workflow import run_three_dimensional_workflow
    from quantum.thermal_driver import uses_generic_thermal
    record={'name':'N','local_values':[0,1]}
    if field=='charge_sectors':record['total']=0
    request={'spin':.5,'supercell_shape':[2,1,1],'temperatures':[1.],field:[record],**legacy}
    assert uses_generic_thermal(request)
    model=chain_model()
    cap=capability_for(compile_canonical_hamiltonian(model),'quantum_thermodynamics',request)
    assert cap['status']=='unsupported',cap
    result=run_three_dimensional_workflow(model,{**request,'task':'quantum_thermodynamics'})
    assert result['status']!='ok',result


@pytest.mark.parametrize('task',['quantum_ground_state_dmrg','quantum_ground_state_vmc'])
def test_spin_variational_rejects_thermal_only_charge_controls(task):
    from quantum.tests.helpers import kitaev_chain_model
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from research.adapters import capability_for
    from quantum.mpo_compiler import validate_spin_variational_request
    request={'spin':.5,'supercell_shape':[4,1,1],
        'conserved_charges':[{'name':'N','local_values':[0,1]}]}
    with pytest.raises(ValueError,match='conserved_charges'):
        validate_spin_variational_request(request)
    cap=capability_for(compile_canonical_hamiltonian(kitaev_chain_model()),task,request)
    assert cap['status']=='unsupported',cap


def test_retained_charge_dmrg_energy_density_and_correlations_live():
    from quantum.dmrg_driver import solve_quantum_dmrg
    from quantum.retained_operators import compile_retained_operators
    from quantum.thermal_hamiltonian import local_hamiltonian
    from research.contracts import restore_complex
    model=spin_one_chain()
    compiled=compile_retained_operators(model,[4,1,1])
    descriptor=local_hamiltonian([3]*4,compiled.terms)
    h=descriptor.operator@np.eye(81)+descriptor.energy_offset*np.eye(81)
    digits=np.array(list(itertools.product(range(3),repeat=4)))
    selected=np.flatnonzero(digits.sum(axis=1)==4)
    energy,vectors=np.linalg.eigh(h[np.ix_(selected,selected)])
    vector=np.zeros(81,complex);vector[selected]=vectors[:,0]
    result=solve_quantum_dmrg(model,{'supercell_shape':[4,1,1],
        'charge_sectors':[{'name':'Sz','local_values':[-1,0,1],'total':0}],
        'mps_order':[2,0,3,1],'dmrg_sweeps':8,'dmrg_maxdim':32,'dmrg_noise':1e-5,
        'observables':['physical_observables','physical_correlations','local_density_matrices']})
    assert result['status']=='ok',result
    assert result['energy']==pytest.approx(energy[0],abs=1e-9)
    assert result['tensor_storage']['has_qns'] is True
    for item in result['observables']['local_density_matrices']:
        matrix=np.array(item['matrix']['real'])+1j*np.array(item['matrix']['imag'])
        axis=item['site'];tensor=np.moveaxis(vector.reshape([3]*4),axis,0).reshape(3,-1)
        np.testing.assert_allclose(matrix,tensor@tensor.conj().T,atol=2e-8)
    spin=result['physical_observables']['operators'][0]
    plus=np.sqrt(2.)*np.diag(np.ones(2),-1);x=(plus+plus.T)/2
    correlation=np.asarray(restore_complex(spin['correlations']['tensor']))
    expected=np.vdot(vector,np.kron(np.kron(x,x),np.eye(9))@vector)
    assert correlation[0,0,1,0]==pytest.approx(expected,abs=2e-8)


def test_charged_mixed_level_gibbs_and_canonical_purifications_live(tmp_path):
    """Independent dense traces exercise exchanged charges and reordering."""
    import json,os,subprocess
    from scipy.linalg import expm
    from quantum.dmrg_driver import _julia_command
    from quantum.thermal_mps import prepare_local_purification,_summary
    dims=[2,3,2];basis=list(itertools.product(*(range(d) for d in dims)));lookup={s:i for i,s in enumerate(basis)}
    rng=np.random.default_rng(23)
    terms=[];h=np.zeros((12,12),complex)
    for sites in [(2,1),(0,1)]:
        local=list(itertools.product(*(range(dims[i]) for i in sites)))
        matrix=.08*(rng.normal(size=(6,6))+1j*rng.normal(size=(6,6)));matrix+=matrix.conj().T
        for r,a in enumerate(local):
            for c,b in enumerate(local):
                if sum(a)!=sum(b):matrix[r,c]=0.
        terms.append((sites,matrix))
        for col,state in enumerate(basis):
            b=local.index(tuple(state[i] for i in sites))
            for a,out in enumerate(local):
                dest=list(state)
                for i,digit in zip(sites,out):dest[i]=digit
                h[lookup[tuple(dest)],col]+=matrix[a,b]
    definition={'name':'N','values_by_site':[list(range(d)) for d in dims]}
    settings={'betas':[0.,.4],'mps_order':[2,0,1],'mps_maxdim':16,'mps_beta_step':.04,
        'mps_convergence_tolerance':1e-5,'basis_samples':24,'seed':17}
    x=np.array([[0.,1.],[1.,0.]])
    observables={'xx':[((0,2),np.kron(x,x))],'x':[((0,),x)]}
    specs=[prepare_local_purification(dims,terms,{**settings,**controls},observables=observables)
        for controls in ({},{'conserved_charges':[definition]},{'charge_sectors':[{**definition,'total':2}]})]
    path=tmp_path/'batch.json';path.write_text(json.dumps({'batch':specs}))
    prefix,extra,ok,detail=_julia_command();assert ok,detail
    script=Path(__file__).resolve().parents[1]/'run_thermal_mps.jl'
    completed=subprocess.run(prefix+[str(script),str(path)],env={**os.environ,**extra},capture_output=True,text=True)
    assert completed.returncode==0,completed.stderr
    raw=json.loads(completed.stdout.splitlines()[-1])
    results=[_summary(spec,result) for spec,result in zip(specs,raw)]
    xx=np.kron(np.kron(x,np.eye(3)),x)
    for index,result in enumerate(results):
        assert result['status']=='ok',result
        states=np.arange(12) if index<2 else np.flatnonzero([sum(b)==2 for b in basis])
        for row in result['grid']:
            beta=row['beta'];sector=h[np.ix_(states,states)];rho=expm(-beta*sector);z=np.trace(rho).real;rho/=z
            expected=np.trace(rho@sector).real
            assert row['energy']['value']==pytest.approx(expected,abs=1e-5)
            assert row['log_partition_function']['value']==pytest.approx(np.log(z),abs=1e-5)
            assert row['observables']['xx']['value']==pytest.approx(np.trace(rho@xx[np.ix_(states,states)]).real,abs=1e-5)
            assert row['observables']['x']['value']==pytest.approx(0.,abs=1e-10)
            assert row['diagnostics']['tensor_storage'][-1]['has_qns']==(index>0)
            if index==2:
                assert all(sum(s)==2 for s in row['basis_samples']['states'])
    assert results[1]['grid'][0]['entropy']['value']==pytest.approx(np.log(12))
    assert results[2]['grid'][0]['entropy']['value']==pytest.approx(np.log(4))


def test_two_charge_degenerate_local_labels_and_single_site_canonical_live():
    from quantum.thermal_mps import solve_local_purification
    from scipy.linalg import expm
    # Noncontiguous repeated first charge; both charges are needed to select
    # the one-site state. A separate degenerate example retains coherence.
    records=[{'name':'A','local_values':[0,1,0,1],'total':1},
             {'name':'B','local_values':[0,0,1,1],'total':0}]
    result=solve_local_purification([4],[((0,),np.diag([.2,.3,.4,.5]))],
        {'betas':[0.,1.],'charge_sectors':records,'mps_maxdim':4,'basis_samples':8})
    assert result['status']=='ok',result
    for row in result['grid']:
        assert row['energy']['value']==pytest.approx(.3,abs=1e-12)
        assert row['entropy']['value']==pytest.approx(0.,abs=1e-12)
        assert row['basis_samples']['states']==[[1]]*8
    h=np.array([[.2,0,.13j],[0,.9,0],[-.13j,0,-.3]])
    result=solve_local_purification([3],[((0,),h)],{'betas':[1.],
        'charge_sectors':[{'name':'Q','local_values':[0,1,0],'total':0}],'mps_maxdim':4},
        observables={'coherence':[((0,),np.array([[0,0,1j],[0,0,0],[-1j,0,0]]))]})
    assert result['status']=='ok',result
    rho=expm(-h[np.ix_([0,2],[0,2])]);rho/=np.trace(rho)
    assert result['grid'][0]['observables']['coherence']['value']==pytest.approx(
        np.trace(rho@np.array([[0,1j],[-1j,0]])).real,abs=1e-11)
