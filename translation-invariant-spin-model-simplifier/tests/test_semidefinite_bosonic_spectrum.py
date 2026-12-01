"""Goldstone roundoff and true instabilities must remain distinguishable."""
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))


def spectrum(h):
    from lswt.semidefinite_spectrum import bosonic_spectrum
    return bosonic_spectrum(h,stability_tolerance=1e-7)


@pytest.mark.parametrize('scale',[1e-16,1.,1e16])
def test_rotated_paired_goldstone_is_real_without_a_fictitious_gap(scale):
    rng=np.random.default_rng(84)
    u=np.linalg.qr(rng.normal(size=(3,3))+1j*rng.normal(size=(3,3)))[0]
    v=np.linalg.qr(rng.normal(size=(3,3))+1j*rng.normal(size=(3,3)))[0]
    w=np.block([[u,np.zeros((3,3))],[np.zeros((3,3)),v]])
    base=np.block([[np.eye(3),np.eye(3)],[np.eye(3),np.eye(3)]])
    result=spectrum(scale*w@base@w.conj().T)
    assert result['stable'] and result['method']=='hermitian-semidefinite-congruence'
    np.testing.assert_allclose(result['bands'],0.,atol=0.)
    assert result['maximum_imaginary_frequency']==0.
    assert result['zero_mode_count']==3


def test_resolvable_tiny_gaps_are_not_clipped_by_user_stability_tolerance():
    result=spectrum(np.diag([1e-20,1.,1e-20,1.]))
    assert result['stable']
    np.testing.assert_allclose(sorted(result['bands']),[1e-20,1.],rtol=1e-12,atol=0.)
    assert result['zero_mode_count']==0


@pytest.mark.parametrize('h',[np.array([[1.,2.],[2.,1.]]),-np.eye(2),np.diag([-1e-20,1.])])
def test_negative_curvature_is_not_regularized_into_a_stable_spectrum(h):
    result=spectrum(h)
    assert not result['stable'] and result['negative_curvature_count']>0
    if h[0,1]:assert result['maximum_imaginary_frequency']==pytest.approx(np.sqrt(3.))


def test_nonreciprocal_particle_and_hole_frequencies_are_not_forced_to_pair():
    result=spectrum(np.diag([.2,1.7]))
    assert result['bands']==pytest.approx([.2])


def test_fourier_cancellation_bound_does_not_hide_independent_weak_instability():
    from lswt.python_glswt_solver import _k_hessian_roundoff
    from lswt.semidefinite_spectrum import bosonic_spectrum
    kernels={(0,0,(0,0,0)):np.array([[1.]]),
             (0,0,(1,0,0)):np.array([[-1.]]),
             (1,1,(0,0,0)):np.array([[1e-20]])}
    terms={'mode_site_count':2,'excited_dimension':1,
           'normal_terms':kernels,'hole_terms':kernels,'pair_terms':{}}
    bound=_k_hessian_roundoff(terms)
    epsilon=np.finfo(float).eps
    stable=bosonic_spectrum(np.diag([-epsilon,1e-20,-epsilon,1e-20]),assembly_error=bound)
    assert stable['stable'] and stable['zero_mode_count']==1
    assert max(stable['bands'])==pytest.approx(1e-20,rel=1e-12,abs=0.)
    unstable=bosonic_spectrum(np.diag([-epsilon,-1e-20,-epsilon,1e-20]),assembly_error=bound)
    assert not unstable['stable'] and unstable['negative_curvature_count']==1


def test_gapped_paired_spectrum_matches_independent_dynamic_eigenproblem():
    rng=np.random.default_rng(182)
    a=rng.normal(size=(8,8))+1j*rng.normal(size=(8,8))
    h=a.conj().T@a+np.eye(8)
    eta=np.diag([1]*4+[-1]*4)
    reference=np.linalg.eigvals(eta@h)
    result=spectrum(h)
    assert result['stable']
    np.testing.assert_allclose(sorted(result['bands']),sorted(reference.real[reference.real>0]),atol=2e-12)


def test_public_cubic_af_goldstone_and_real_unstable_reference():
    from three_dimensional.examples import cubic_input
    from three_dimensional.workflow import run_three_dimensional_workflow
    model=cubic_input(1.,{})['model'];direction=np.array([.23,.67,.71]);direction/=np.linalg.norm(direction)
    neel=[(.5*(-1)**sum(cell)*direction).tolist() for cell in np.ndindex(2,2,2)]
    request={'task':'spin_wave_spectrum','spin':.5,'supercell_shape':[2,2,2],
        'reference_spins':neel,'reduced_momenta':[[0.,0.,0.],[.13,.21,.08]]}
    result=run_three_dimensional_workflow(model,request)
    assert result['status']=='ok',result
    assert result['calculation']['stability']['maximum_imaginary_frequency']==0.
    unstable=run_three_dimensional_workflow(model,{**request,'reference_spins':[direction.tolist()]*8})
    assert unstable['status']=='inconclusive'


def test_direct_driver_does_not_accept_a_nonstationary_reference():
    from lswt.python_glswt_driver import run_python_glswt_driver
    payload={'payload_kind':'python_glswt_local_rays','local_dimension':2,
        'positions':[[0,0,0]],'supercell_shape':[1,1,1],'q_path':[[0,0,0]],
        'initial_local_rays':[{'cell':[0,0,0],'site':0,'vector':[1,0]}],
        'pair_couplings':[],'onsite_terms':[{'site':0,'matrix':[[0,1],[1,1]]}]}
    result=run_python_glswt_driver(payload)
    assert result['diagnostics']['bogoliubov']['all_hessian_positive_semidefinite']
    assert not result['diagnostics']['stationarity']['is_stationary']
    assert result['status']=='inconclusive'


@pytest.mark.parametrize('exchange',[1.,1e10])
def test_retained_af_uses_arithmetic_stability_in_any_energy_units(exchange):
    from quantum.tests.test_retained_ed import pair_model,canonical
    from research.adapters import _retained_run
    x=np.array([[0,1],[1,0]])/2;y=np.array([[0,-1j],[1j,0]])/2;z=np.diag([.5,-.5])
    dot=sum(np.kron(o,o) for o in (x,y,z))
    model=canonical(pair_model(2,[],[(0,0,v,exchange*dot) for v in np.eye(3,dtype=int)]))
    rays=[{'cell':list(cell),'site':0,'vector':[1,0] if sum(cell)%2==0 else [0,1]}
          for cell in np.ndindex(2,2,2)]
    reference={'calculation':{'classical_state':{'schema_version':1,'state_kind':'local_rays',
        'manifold':'CP^(N-1)','supercell_shape':[2,2,2],'local_rays':rays}}}
    result=_retained_run(model,'spin_wave_spectrum',{'reduced_momenta':[[0,0,0]],
        'stability_tolerance':1e-7},reference)
    assert result['status']=='ok',result
    bands=np.sort(result['calculation']['dispersion'][0]['bands'])/exchange
    np.testing.assert_allclose(bands,[0.,0.]+[np.sqrt(8.)]*6,atol=1e-13)


def local_payload(dimension,ray,matrices,kind):
    from common.model_analysis import _complex_payload
    result={'payload_kind':'python_glswt_local_rays','local_dimension':dimension,
        'positions':[[0,0,0]],'supercell_shape':[1,1,1],'q_path':[[0,0,0],[.173,0,0]],
        'initial_local_rays':[{'cell':[0,0,0],'site':0,'vector':_complex_payload(ray)}],
        'pair_couplings':[],'onsite_terms':[]}
    if kind=='onsite':
        result['onsite_terms']=[{'site':0,'matrix':_complex_payload(m)} for m in matrices]
    else:
        result['pair_couplings']=[{'source':0,'target':0,'R':[1,0,0],
                                  'pair_matrix':_complex_payload(m)} for m in matrices]
    return result


@pytest.mark.parametrize('dimension',[2,3,4])
@pytest.mark.parametrize('kind',['onsite','pair'])
def test_scalar_identity_has_no_frame_dependent_gaps_or_negative_curvature(dimension,kind):
    from lswt.python_glswt_driver import run_python_glswt_driver
    rng=np.random.default_rng(73);ray=rng.normal(size=dimension)+1j*rng.normal(size=dimension)
    matrix=np.eye(dimension if kind=='onsite' else dimension**2)
    result=run_python_glswt_driver(local_payload(dimension,ray,[matrix],kind))
    assert result['status']=='ok',result
    for point in result['dispersion']:
        np.testing.assert_array_equal(point['bands'],np.zeros(dimension-1))


@pytest.mark.parametrize('kind',['onsite','pair'])
@pytest.mark.parametrize('seed',[1,6])
def test_cancelled_input_terms_preserve_their_pre_cancellation_error_history(kind,seed):
    from lswt.python_glswt_driver import run_python_glswt_driver
    rng=np.random.default_rng(seed);ray=rng.normal(size=2)+1j*rng.normal(size=2)
    x=np.array([[0.,1.],[1.,0.]]);z=np.diag([1.,-1.])
    if kind=='pair':x=np.kron(x,x);z=np.kron(z,z)
    result=run_python_glswt_driver(local_payload(2,ray,[x,z,-(x+z)],kind))
    assert result['status']=='ok',result
    for point in result['dispersion']:assert point['bands']==[0.]


def test_large_scalar_origin_does_not_erase_resolvable_offdiagonal_splitting():
    from lswt.python_glswt_driver import run_python_glswt_driver
    matrix=np.array([[1e12,1e-12],[1e-12,1e12]])
    result=run_python_glswt_driver(local_payload(2,[1.,-1.],[matrix],'onsite'))
    assert result['status']=='ok',result
    assert result['dispersion'][0]['bands'][0]==pytest.approx(2e-12,rel=1e-12,abs=0.)


@pytest.mark.parametrize('scale',[1e-200,1e200])
def test_finite_extreme_scales_do_not_overflow_or_underflow_residual_norms(scale):
    rng=np.random.default_rng(129)
    a=rng.normal(size=(4,4))+1j*rng.normal(size=(4,4));h=a.conj().T@a+np.eye(4)
    reference=spectrum(h);result=spectrum(scale*h)
    assert result['stable']
    np.testing.assert_allclose(np.array(result['bands'])/scale,reference['bands'],rtol=1e-12)
    assert np.all(np.isfinite(result['hessian_roundoff_bounds']))


def test_nonfinite_intermediate_cannot_be_reported_as_stable_zero_modes():
    with np.errstate(over='ignore',invalid='ignore'):
        with pytest.raises(ValueError,match='numerical range'):
            spectrum(np.full((2,2),1e308))
