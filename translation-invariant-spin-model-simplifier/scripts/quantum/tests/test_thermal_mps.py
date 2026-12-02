"""Purification must reproduce a Gibbs trace without a full-space vector."""
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from test_retained_ed import pair_model,canonical


def test_large_local_space_preflight_uses_mps_storage():
    from quantum.thermal_mps import prepare_local_purification
    x=np.array([[0,1],[1,0]],complex)
    spec=prepare_local_purification([2]*60,[((i,),.1*x) for i in range(60)],
        {'betas':[0.,1.],'mps_maxdim':8,'max_memory_mb':128})
    assert spec['site_count']==60 and spec['estimated_workspace_bytes']<128*1024**2
    assert spec['parameters']['maxdim']==8
    assert spec['parameters']['refined_maxdim']==16


def test_public_mps_route_and_automatic_fallback_precede_hilbert_allocation():
    from quantum.thermal_driver import prepare_thermal
    model=canonical(pair_model(3,[(0,np.diag([0.,1.,2.]))],[]))
    # Multilevel SSE now supports this diagonal Hamiltonian. Request a Gibbs
    # basis sample, which SSE does not supply, to exercise MPS fallback.
    settings={'supercell_shape':[40,1,1],'temperatures':[1.],'max_memory_mb':256,'mps_maxdim':8,'basis_samples':4}
    explicit=prepare_thermal(model,{**settings,'quantum_method':'mps'})
    auto=prepare_thermal(model,{**settings,'quantum_method':'auto'})
    assert explicit['method']==auto['method']=='mps'
    assert explicit['spec']['local_dimensions']==[3]*40


def test_purification_checks_full_matrices_and_resources():
    from quantum.thermal_mps import prepare_local_purification
    with pytest.raises(ValueError,match='Hermitian'):
        prepare_local_purification([2],[((0,),[[0,1],[0,0]])],{'betas':[1.]})
    with pytest.raises(ValueError,match='max_memory_mb'):
        prepare_local_purification([3]*20,[((i,i+1),np.eye(9)) for i in range(19)],
            {'betas':[1.],'mps_maxdim':256,'max_memory_mb':.01})
    with pytest.raises(ValueError,match='max_dimension'):
        prepare_local_purification([2]*6,[],{'betas':[1.],'max_dimension':32})
    with pytest.raises(ValueError,match='onsite|pair'):
        prepare_local_purification([2]*3,[((0,1,2),np.eye(8))],{'betas':[1.]})
    rng=np.random.default_rng(143);pair=rng.normal(size=(4,4))+1j*rng.normal(size=(4,4));pair+=pair.conj().T
    with pytest.raises(ValueError,match='max_memory_mb'):
        prepare_local_purification([2]*30,[((i,i+15),pair) for i in range(15)],
            {'betas':[1.],'mps_maxdim':64,'max_memory_mb':512})


def test_mps_order_preserves_tensor_factor_order_and_mixed_dimensions():
    from quantum.thermal_mps import prepare_local_purification
    a=np.arange(36).reshape(6,6);a=a+a.T
    spec=prepare_local_purification([2,3,2],[((2,1),a)],
        {'betas':[1.],'mps_order':[1,2,0]})
    assert spec['local_dimensions']==[3,2,2]
    assert spec['terms'][0]['sites']==[1,0]
    assert spec['mps_order']==[1,2,0]


@pytest.mark.parametrize('key,value',[('random_samples',2),('krylov_steps',3),('krylov_tolerance',1e-14),
    ('thermal_exact_threshold',3),('sse_settings',{'chains':2})])
def test_explicit_mps_rejects_controls_for_other_methods(key,value):
    from quantum.thermal_driver import prepare_thermal
    with pytest.raises(ValueError,match='does not use.*TPQ/SSE'):
        prepare_thermal(canonical(pair_model(2,[(0,np.eye(2))],[])),
            {'supercell_shape':[1,1,1],'betas':[1.],'quantum_method':'mps',key:value})


def test_infinite_temperature_and_uncoupled_mixed_levels_live():
    from quantum.thermal_mps import solve_local_purification
    from scipy.linalg import expm
    a=np.array([[.2,.13+.17j],[.13-.17j,-.3]])
    b=np.array([[1.,.2j,.1],[-.2j,-.4,.3],[.1,.3,.2]])
    result=solve_local_purification([2,3],[((0,),a),((1,),b)],
        {'betas':[0.,.5,2.],'mps_maxdim':4,'mps_beta_step':.25,'mps_convergence_tolerance':1e-9,
         'basis_samples':40,'seed':11},observables={'a':[((0,),a)],
            'large_complex':[((0,),1e14*np.eye(2)+1j*np.array([[0,1],[1,0]]))]})
    assert result['status']=='ok',result
    h=np.kron(a,np.eye(3))+np.kron(np.eye(2),b)
    for row in result['grid']:
        beta=row['beta'];rho=expm(-beta*h);z=np.trace(rho).real;rho/=z
        e=np.trace(rho@h).real;var=np.trace(rho@h@h).real-e*e
        assert row['energy']['value']==pytest.approx(e,abs=1e-10)
        assert row['heat_capacity']['value']==pytest.approx(beta*beta*var,abs=1e-10)
        assert row['entropy']['value']==pytest.approx(np.log(z)+beta*e,abs=1e-10)
        assert row['log_partition_function']['value']==pytest.approx(np.log(z),abs=1e-10)
        assert row['observables']['a']['value']==pytest.approx(np.trace(rho@np.kron(a,np.eye(3))).real,abs=1e-10)
        value=row['observables']['large_complex']['value']
        assert value['kind']=='complex' and value['re']==1e14
        assert value['im']==pytest.approx(np.trace(rho@np.kron(np.array([[0,1],[1,0]]),np.eye(3))).real,abs=1e-10)
        samples=np.asarray(row['basis_samples']['states'])
        assert samples.shape==(40,2) and np.all(samples[:,0]<2) and np.all(samples[:,1]<3)
    assert result['grid'][0]['entropy']['value']==pytest.approx(np.log(6))
    assert result['grid'][0]['free_energy'] is None


def test_public_complex_multiplet_gibbs_observables_live(tmp_path):
    from test_physical_observables import attach
    from test_retained_ed import dense_reference
    from research.examples import request_for
    from research.workflow import prepare_research_task,execute_research_action
    from research.contracts import restore_complex
    from scipy.linalg import expm
    rng=np.random.default_rng(19)
    a=rng.normal(size=(3,3))+1j*rng.normal(size=(3,3));a=.1*(a+a.conj().T)
    b=rng.normal(size=(9,9))+1j*rng.normal(size=(9,9));b=.03*(b+b.conj().T)
    raw,operators=attach(pair_model(3,[(0,a)],[(0,0,[1,0,0],b)]))
    run=tmp_path/'thermal'
    prepare_research_task(request_for(raw,'Compute complete thermal multiplet observables.',['quantum_thermodynamics']),run)
    response=execute_research_action(run,{'action_id':'mps','type':'calculate','task':'quantum_thermodynamics',
        'reason':'Validate complex complete pair matrices and physical operators.',
        'settings':{'supercell_shape':[3,1,1],'betas':[.7],'quantum_method':'mps',
            'mps_beta_step':.05,'mps_maxdim':16,'mps_convergence_tolerance':1e-5,'max_memory_mb':2048,
            'mps_order':[2,0,1],'observables':['physical_observables','physical_correlations']}},wait=True)
    assert response['scientific_status']=='usable_within_scope',response
    result=response['calculation'];assert result['method']=='mps-purification'
    row=result['grid'][0]
    h=dense_reference(3,[3,1,1],1,[(0,a)],[(0,0,[1,0,0],b)])
    rho=expm(-.7*h);rho/=np.trace(rho)
    assert row['energy']['value']==pytest.approx(np.trace(rho@h).real,abs=1e-5)
    measured=row['physical_observables']['operators'][0]
    assert measured['units']=='mu_B'
    corr=np.asarray(restore_complex(measured['correlations']['tensor']))
    for axis,matrix in enumerate(operators):
        expected=np.trace(rho@np.kron(matrix,np.eye(9)))
        assert measured['expectations'][0][axis]==pytest.approx(expected,abs=1e-5)
    expected=np.trace(rho@np.kron(operators[0]@operators[1],np.eye(9)))
    assert corr[0,0,0,1]==pytest.approx(expected,abs=1e-5)


def test_unresolved_refinement_is_not_reported_converged():
    from quantum.thermal_mps import prepare_local_purification,_summary
    spec=prepare_local_purification([2],[],{'betas':[1.]})
    row={'energy_centered':0.,'heat_capacity':0.,'entropy':.6,'log_partition_function_centered':.6,
        'observables':{},'maximum_relative_discarded_norm':0.,'cumulative_relative_discarded_norm':0.,
        'maximum_norm_consistency_error':0.,'maximum_bond_dimension':1,'moment_roundoff_bound':0.}
    raw={'runs':[{'parameters':{},'grid':[{**row,'energy_centered':energy}]} for energy in (0.,.1,.1)]}
    result=_summary(spec,raw)
    assert result['status']=='inconclusive' and not result['grid'][0]['converged']


def test_mixed_nonadjacent_pair_and_scalar_offset_live():
    from quantum.thermal_mps import solve_local_purification
    from scipy.linalg import expm
    import itertools
    dims=[2,3,2];basis=list(itertools.product(*(range(d) for d in dims)));lookup={s:i for i,s in enumerate(basis)}
    rng=np.random.default_rng(83)
    a=rng.normal(size=(6,6))+1j*rng.normal(size=(6,6));a=.04*(a+a.conj().T)
    b=rng.normal(size=(6,6))+1j*rng.normal(size=(6,6));b=.04*(b+b.conj().T)
    terms=[((2,1),a),((0,1),b)];h=np.zeros((12,12),complex)
    for sites,matrix in terms:
        for column,state in enumerate(basis):
            local_column=state[sites[0]]*dims[sites[1]]+state[sites[1]]
            for i,j in itertools.product(range(dims[sites[0]]),range(dims[sites[1]])):
                target=list(state);target[sites[0]]=i;target[sites[1]]=j
                h[lookup[tuple(target)],column]+=matrix[i*dims[sites[1]]+j,local_column]
    result=solve_local_purification(dims,terms,{'betas':[0.,.4,1.2],
        'mps_order':[1,2,0],'mps_maxdim':16,'mps_beta_step':.04,'mps_convergence_tolerance':1e-5},energy_offset=1e12)
    assert result['status']=='ok',result
    for row in result['grid']:
        beta=row['beta'];rho=expm(-beta*h);z=np.trace(rho).real;rho/=z
        energy=np.trace(rho@h).real
        # Compare centered quantities and entropy without subtracting two
        # 1e12 totals, whose precision cannot resolve the small thermal signal.
        exact_shift=float(a[0,0].real+b[0,0].real)
        assert row['energy_centered']['value']==pytest.approx(energy-exact_shift,abs=1e-5)
        assert row['entropy']['value']==pytest.approx(np.log(z)+beta*energy,abs=1e-5)
        assert row['log_partition_function_centered']['value']==pytest.approx(np.log(z)+beta*exact_shift,abs=1e-5)


def test_single_site_nonhermitian_observable_keeps_small_complex_response_live():
    from quantum.thermal_mps import solve_local_purification
    x=np.array([[0.,1.],[1.,0.]])
    result=solve_local_purification([2],[((0,),-x)],
        {'betas':[0.,1.],'mps_beta_step':.5,'mps_maxdim':2,'mps_convergence_tolerance':1e-9},
        observables={'O':[((0,),1e14*np.eye(2)+1j*x)]})
    assert result['status']=='ok',result
    value=result['grid'][1]['observables']['O']
    assert value['value']['re']==1e14 and value['value']['im']==pytest.approx(np.tanh(1.),abs=1e-10)
    assert value['centered_value']['im']==pytest.approx(np.tanh(1.),abs=1e-10)
    assert value['refinement_difference']<1e-10
