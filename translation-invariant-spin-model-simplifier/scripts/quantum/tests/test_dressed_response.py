"""Dressed response uses the logical anchor and every ordered pair matrix."""
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from quantum.tests.test_dressed_observables import corrected_model,embed
from quantum.tests.test_retained_ed import canonical


def response_request(**extra):
    return {'observable_id':'moment','component':'b','momenta':[[.17,0,0],[.5,0,0]],
        'frequency_grid':np.linspace(-1,15,401).tolist(),'broadening':{'kind':'lorentzian','gamma':.19},**extra}


def exact_operator(bare,left,right,n,q,axis=1):
    return sum(np.exp(-2j*np.pi*q*i)*(embed(bare[axis],[i],n)+
        embed(left[axis],[i,(i+1)%n],n)+embed(right[axis],[(i-1)%n,i],n)) for i in range(n))/np.sqrt(n)


def test_dressed_fourier_action_preserves_anchors_and_all_pair_terms():
    from quantum.dynamical_response import prepare_dynamics,apply_fourier_observable
    raw,bare,left,right=corrected_model();n=4
    plan=prepare_dynamics(canonical(raw),{'supercell_shape':[n,1,1],'dynamics':response_request()},backend='ed',dimension=2**n)
    assert plan['measured_sites']==n
    rng=np.random.default_rng(71);psi=rng.normal(size=2**n)+1j*rng.normal(size=2**n)
    for q in plan['momenta']:
        np.testing.assert_allclose(apply_fourier_observable(plan,q,psi),exact_operator(bare,left,right,n,q[0])@psi,atol=2e-13)


def test_public_dressed_ed_response_matches_independent_lehmann(tmp_path):
    from quantum.tests.test_retained_ed import run_ed
    raw,bare,left,right=corrected_model();n=4;settings=response_request(lanczos_steps=16)
    h=sum(embed(bare[0],[i],n)+embed(np.kron(bare[1],bare[1]),[i,(i+1)%n],n) for i in range(n))
    energies,states=np.linalg.eigh(h);ground=states[:,0]
    result,_=run_ed(tmp_path,raw,supercell_shape=[n,1,1],eigenvalues=1,observables=False,dynamics=settings)
    assert result['scientific_status']=='usable_within_scope',result
    response=result['calculation']['observables']['dynamic']['response']
    for point in response['q_points']:
        acted=exact_operator(bare,left,right,n,point['q'][0])@ground
        seed=acted-np.vdot(ground,acted)*ground
        weights=abs(states.conj().T@seed)**2;grid=np.asarray(settings['frequency_grid']);gamma=settings['broadening']['gamma']
        spectrum=np.sum(weights[:,None]*gamma/np.pi/((grid[None,:]-(energies-energies[0])[:,None])**2+gamma**2),axis=0)
        np.testing.assert_allclose(point['spectral_density'],spectrum,atol=2e-11)
        assert point['sum_rule']['equal_time_connected']==pytest.approx(weights.sum(),abs=2e-12)


def test_dressed_dynamic_workspace_rejects_before_pair_expansion(monkeypatch):
    import common.physical_observables as physical
    from quantum.dynamical_response import prepare_dynamics
    raw,*_=corrected_model();model=canonical(raw)
    def forbidden(*args,**kwargs):pytest.fail('pair matrices expanded before memory refusal')
    monkeypatch.setattr(physical,'physical_local_terms',forbidden)
    with pytest.raises(ValueError,match='workspace'):
        prepare_dynamics(model,{'supercell_shape':[16,1,1],'max_memory_mb':.005,'dynamics':response_request()},backend='ed',dimension=65536)


def test_connected_dressed_response_keeps_weak_weight_under_large_identity():
    from quantum.dynamical_response import prepare_dynamics,ed_dynamical_response
    from quantum.tests.test_retained_ed import encoded
    raw,bare,left,right=corrected_model();n=4
    h=sum(embed(bare[0],[i],n)+embed(np.kron(bare[1],bare[1]),[i,(i+1)%n],n) for i in range(n))
    energies,states=np.linalg.eigh(h)
    request={'supercell_shape':[n,1,1],'dynamics':response_request(lanczos_steps=16)}
    plain=ed_dynamical_response(prepare_dynamics(canonical(raw),request,backend='ed',dimension=16),h,states[:,0],energies[0],True)
    raw['physical_observables']['operators'][0]['matrices'][1]=encoded(bare[1]+1e14*np.eye(2))
    shifted=ed_dynamical_response(prepare_dynamics(canonical(raw),request,backend='ed',dimension=16),h,states[:,0],energies[0],True)
    for a,b in zip(plain['q_points'],shifted['q_points']):
        np.testing.assert_allclose(a['spectral_density'],b['spectral_density'],atol=1e-13)
        assert a['sum_rule']['equal_time_connected']==pytest.approx(b['sum_rule']['equal_time_connected'],abs=1e-13)


@pytest.mark.parametrize('backend',['ed','gswt','mps'])
@pytest.mark.parametrize('q,position',[(0.,0.),(1.,.25),(1.,.13)])
def test_reassembled_identity_does_not_create_weak_inelastic_weight(backend,q,position):
    from quantum.tests.test_retained_ed import pair_model,encoded
    from quantum.dynamical_response import prepare_dynamics,ed_dynamical_response
    from lswt.general_spectral_weights import general_spectral_weights
    x=np.array([[0.,1.],[1.,0.]]);epsilon=1e-4;theta=.31;n=4
    u=np.array([[np.cos(theta),-np.sin(theta)],[np.sin(theta),np.cos(theta)]])
    h=u@np.diag([0.,3.])@u.T
    block={'schema_version':'local-observables/v1','operators':[{'observable_id':'M','site':0,
        'basis_ref':'basis:retained_local','components':['x'],'units':'u','coordinate_frame':'input',
        'matrices':[encoded(np.diag([1e16,0.])+epsilon*x)],'bond_corrections':[
            {'source':0,'target':0,'translation':[1,0,0],'anchor':'source','order':2,
             'matrices':[encoded(np.kron(np.eye(2),np.diag([0.,1e16])))]}]}]}
    expected=epsilon**2*np.cos(2*theta)**2
    if backend in ('ed','mps'):
        raw=pair_model(2,[(0,h)],[],positions=[[position,0.,0.]]);raw['physical_observables']=block
        dynamics=response_request(observable_id='M',component='x',momenta=[[q,0.,0.]])
        if backend=='ed':
            psi=u[:,0]
            for _ in range(n-1):psi=np.kron(psi,u[:,0])
            psi/=np.linalg.norm(psi)
            dynamics['lanczos_steps']=16
            plan=prepare_dynamics(canonical(raw),{'supercell_shape':[n,1,1],'dynamics':dynamics},backend='ed',dimension=2**n)
            result=ed_dynamical_response(plan,sum(embed(h,[i],n) for i in range(n)),psi,0.,True)
        else:
            from quantum.dmrg_driver import solve_quantum_dmrg
            dynamics.update(time_step=.02,time_steps=30,maxdim=8,broadening={'kind':'lorentzian','gamma':8.},convergence_tolerance=.02)
            computed=solve_quantum_dmrg(canonical(raw),{'supercell_shape':[n,1,1],'observables':False,
                'dmrg_maxdim':8,'dmrg_sweeps':10,'dmrg_cutoff':1e-14,'seed':17,'dynamics':dynamics})
            assert computed['status']=='ok',computed
            result=computed['observables']['dynamic']['response']
        actual=result['q_points'][0]['sum_rule']['equal_time_connected']
        from research.contracts import restore_complex
        from common.accurate_sums import reciprocal_phase
        assert restore_complex(result['q_points'][0]['identity_offset'])==pytest.approx(2e16*reciprocal_phase([q,0,0],[position,0,0]),rel=1e-15)
    else:
        def serial(matrix):return [[{'real':float(z.real),'imag':float(z.imag)} for z in row] for row in np.asarray(matrix,complex)]
        payload={'payload_kind':'python_glswt_local_rays','local_dimension':2,'positions':[[position,0.,0.]],
            'supercell_shape':[1,1,1],'initial_local_rays':[{'cell':[0,0,0],'site':0,'vector':u[:,0].tolist()}],
            'onsite_terms':[{'site':0,'matrix':serial(h)}],'pair_couplings':[]}
        result=general_spectral_weights(payload,block,[[q,0.,0.]],{'spectral_weights':{'observable_id':'M'}})
        actual=sum(b['weight'] for b in result['q_points'][0]['bands'])
    assert result['status']=='ok',result
    assert actual==pytest.approx(expected,rel=1e-12,abs=1e-22)


def test_zero_corrected_fourier_mpo_returns_zero_response_live():
    from quantum.tests.test_retained_ed import pair_model,encoded
    from quantum.dmrg_driver import solve_quantum_dmrg
    raw=pair_model(2,[(0,np.diag([0.,1.]))],[])
    raw['physical_observables']={'schema_version':'local-observables/v1','operators':[{
        'observable_id':'M','site':0,'basis_ref':'basis:retained_local','components':['x'],'units':'u','coordinate_frame':'input',
        'matrices':[encoded(np.eye(2))],'bond_corrections':[{'source':0,'target':0,'translation':[1,0,0],
            'anchor':'source','order':2,'matrices':[encoded(np.eye(4))]}]}]}
    dynamics=response_request(observable_id='M',component='x',momenta=[[0.,0.,0.]],time_step=.02,time_steps=2,maxdim=4)
    result=solve_quantum_dmrg(canonical(raw),{'supercell_shape':[4,1,1],'observables':False,
        'dmrg_maxdim':4,'dmrg_sweeps':6,'seed':2,'dynamics':dynamics})
    assert result['status']=='ok',result
    point=result['observables']['dynamic']['response']['q_points'][0]
    assert point['sum_rule']['equal_time_connected']==0
    assert all(value==0 for value in point['spectral_density'])


def test_fourier_reduction_separates_new_complex_identity():
    from quantum.dynamical_response import fourier_decomposition
    from quantum.retained_operators import pack_matrix
    small=np.array([[0.,1e-4],[1e-4,0.]])
    matrices=[np.diag([1e16,0.])+small,np.diag([0.,1e16])]
    plan={'local_dimension':2,'measured_sites':1,'identity_terms':[],
        'local_operators':[{'sites':[0],'position':[.25,0.,0.],'matrix':pack_matrix(matrix)} for matrix in matrices]}
    terms,offset=fourier_decomposition(plan,[1.,0.,0.]);phase=np.exp(-.5j*np.pi)
    assert offset==-1j*1e16
    assert len(terms)==1
    np.testing.assert_allclose(terms[0][1],phase*small,atol=1e-22)


def test_reciprocal_phase_preserves_basis_positions_and_nonzero_small_q():
    from common.accurate_sums import reciprocal_phase
    for position in (.25,.13):
        expected=reciprocal_phase([1.,0.,0.],[position,0.,0.])
        for cell in (-12345,-1,0,1,12345):
            assert reciprocal_phase([1.,0.,0.],[position,0.,0.],cell=[cell,0,0])==expected
    assert reciprocal_phase([1e-20,0.,0.],[1.,0.,0.]).imag==pytest.approx(-2*np.pi*1e-20,rel=1e-15,abs=0.)
    for cell in (2**53+1,-2**53-1,np.int64(2**53+1)):
        assert reciprocal_phase([.5,0.,0.],[0.,0.,0.],cell=[cell,0,0])==-1
    assert reciprocal_phase([-1e-30,0.,0.],[1.,0.,0.]).imag==pytest.approx(2*np.pi*1e-30,rel=1e-15,abs=0.)


def test_dressed_mps_time_correlations_match_full_ed_live():
    from quantum.dmrg_driver import solve_quantum_dmrg
    from research.contracts import restore_complex
    raw,bare,left,right=corrected_model();n=4
    h=sum(embed(bare[0],[i],n)+embed(np.kron(bare[1],bare[1]),[i,(i+1)%n],n) for i in range(n))
    energies,states=np.linalg.eigh(h);ground=states[:,0]
    dynamics=response_request(time_step=.02,time_steps=50,maxdim=16,cutoff=1e-13,
        convergence_tolerance=.005,broadening={'kind':'lorentzian','gamma':8.})
    result=solve_quantum_dmrg(canonical(raw),{'supercell_shape':[n,1,1],'dmrg_sweeps':14,'dmrg_maxdim':16,
        'dmrg_cutoff':1e-14,'dmrg_variance_tol':1e-12,'dmrg_energy_tol':1e-13,
        'observables':False,'mps_order':[2,0,3,1],'seed':13,'dynamics':dynamics})
    assert result['status']=='ok',result
    assert result['energy']==pytest.approx(energies[0],abs=1e-9)
    response=result['observables']['dynamic']['response']
    for point in response['q_points']:
        acted=exact_operator(bare,left,right,n,point['q'][0])@ground;seed=acted-np.vdot(ground,acted)*ground
        weights=abs(states.conj().T@seed)**2
        expected=np.sum(weights[:,None]*np.exp(-1j*(energies-energies[0])[:,None]*np.asarray(point['times'])),axis=0)
        np.testing.assert_allclose(restore_complex(point['correlation']),expected,atol=3e-4*weights.sum())
        assert point['sum_rule']['equal_time_connected']==pytest.approx(weights.sum(),abs=1e-9)


@pytest.mark.parametrize('magnetic_cells',[1,2,3])
@pytest.mark.parametrize('displacement',[1,-2])
@pytest.mark.parametrize('rotated',[False,True])
def test_dressed_harmonic_weights_match_finite_one_excitation_projection(magnetic_cells,displacement,rotated):
    from lswt.general_spectral_weights import general_spectral_weights
    from quantum.tests.test_retained_ed import encoded
    x=np.array([[0.,1.],[1.,0.]]);y=np.array([[0.,-1j],[1j,0.]]);z=np.diag([1.,-1.])
    bare=.4*x+.2*y
    left=.13*np.kron(x,z)+.07*np.kron(z,y)+.03*np.kron(x,x)
    right=-.11*np.kron(y,z)+.05*np.kron(z,x)
    pair=np.zeros((4,4));pair[1,2]=pair[2,1]=-.3
    u=np.array([[1.,1j],[1j,1.]])/np.sqrt(2) if rotated else np.eye(2)
    product=np.kron(u,u)
    def serialized(matrix):return [[{'real':float(z.real),'imag':float(z.imag)} for z in row] for row in np.asarray(matrix,complex)]
    payload={'payload_kind':'python_glswt_local_rays','local_dimension':2,'positions':[[0.,0.,0.]],
        'supercell_shape':[magnetic_cells,1,1],
        'initial_local_rays':[{'cell':[i,0,0],'site':0,'vector':[{'real':float(z.real),'imag':float(z.imag)} for z in u[:,0]]} for i in range(magnetic_cells)],
        'onsite_terms':[{'site':0,'matrix':serialized(u@np.diag([0.,3.])@u.conj().T)}],
        'pair_couplings':[{'source':0,'target':0,'R':[1,0,0],'pair_matrix':serialized(product@pair@product.conj().T)}]}
    block={'schema_version':'local-observables/v1','operators':[{'observable_id':'M','site':0,
        'components':['x'],'units':'u','coordinate_frame':'input','matrices':[encoded(u@bare@u.conj().T)],
        'bond_corrections':[{'source':0,'target':0,'translation':[displacement,0,0],'anchor':anchor,
            'order':2,'matrices':[encoded(product@matrix@product.conj().T)]} for anchor,matrix in [('source',left),('target',right)]]}]}
    length=12;q_values=[1/length,2/length,5/length,10/length]
    result=general_spectral_weights(payload,block,[[q,0,0] for q in q_values],{'spectral_weights':{'observable_id':'M'}})
    assert result['status']=='ok',result
    import json
    json.dumps(result,allow_nan=False)
    # Independent occupation enumeration of O(q)|000...>, projected onto
    # exactly one excitation. The X*X term has two-boson weight and is excluded.
    for q,point in zip(q_values,result['q_points']):
        seed=np.zeros(length,complex)
        for anchor in range(length):
            phase=np.exp(-2j*np.pi*q*anchor)/np.sqrt(length)
            seed[anchor]+=phase*bare[1,0]
            for sites,matrix in [((anchor,(anchor+displacement)%length),left),(((anchor-displacement)%length,anchor),right)]:
                for digits in ((1,0),(0,1)):
                    target=sites[digits.index(1)]
                    seed[target]+=phase*matrix[2*digits[0]+digits[1],0]
        expected=float(np.vdot(seed,seed).real)
        assert sum(b['weight'] for b in point['bands'])==pytest.approx(expected,abs=3e-13)
        assert sum(b['omega']*b['weight'] for b in point['bands'])==pytest.approx((3-.6*np.cos(2*np.pi*q))*expected,abs=2e-12)
