"""Complex-Hermitian thermal traces and actual Gibbs-basis sampling."""
import sys
from pathlib import Path
import numpy as np
import pytest
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import aslinearoperator
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from quantum.thermal_hamiltonian import matrix_hamiltonian,local_hamiltonian
from quantum.thermal_trace import thermal_trace


def dense_reference(h,beta,observable=None):
    e,v=np.linalg.eigh(h)
    weights=np.exp(-beta*(e-e[0])); weights/=weights.sum()
    mean=weights@e
    return dict(energy=mean,heat_capacity=beta**2*(weights@(e-mean)**2),
        entropy=-sum(p*np.log(p) for p in weights if p),
        probabilities=abs(v)**2@weights,
        observable=None if observable is None else np.real(np.einsum('ij,ij->j',v.conj(),observable@v))@weights)


def complex_matrix():
    return np.array([[.1,1j,.2],[ -1j,-.4,.3+.7j],[.2,.3-.7j,.9]],complex)


def test_exact_complex_thermal_and_offdiagonal_observable():
    h=complex_matrix(); obs=np.array([[0,1j,0],[-1j,0,.4],[0,.4,1]])
    result=thermal_trace(matrix_hamiltonian(h),{"betas":[0.,.7,12.],"thermal_method":"exact",
        "return_probabilities":True},observables={"physical":obs})
    assert result["status"]=="ok" and result["method"]=="exact"
    for row,beta in zip(result["grid"],[0.,.7,12.]):
        ref=dense_reference(h,beta,obs)
        for key in ("energy","heat_capacity","entropy"):
            assert row[key]["value"]==pytest.approx(ref[key],abs=2e-12)
        assert row["observables"]["physical"]["value"]==pytest.approx(ref["observable"],abs=2e-12)
        np.testing.assert_allclose(row["basis_probabilities"],ref["probabilities"],atol=2e-12)


def test_sparse_and_local_mixed_dimension_higher_body_match_dense():
    dims=[2,3,2]
    rng=np.random.default_rng(9)
    a=rng.normal(size=(12,12))+1j*rng.normal(size=(12,12)); a=(a+a.conj().T)/2
    # Nontrivial tensor-factor order: local matrix factors are sites 2,0,1.
    op=local_hamiltonian(dims,[((2,0,1),a)])
    full=np.column_stack([op.operator@np.eye(12)[:,i] for i in range(12)])+op.energy_offset*np.eye(12)
    import itertools
    mapping=[s[2]*6+s[0]*3+s[1] for s in itertools.product(range(2),range(3),range(2))]
    np.testing.assert_allclose(full,a[np.ix_(mapping,mapping)],atol=1e-13)
    for h in (op,matrix_hamiltonian(csr_matrix(full),local_dimensions=dims)):
        result=thermal_trace(h,{"betas":[.4],"thermal_method":"exact"})
        assert result["grid"][0]["energy"]["value"]==pytest.approx(dense_reference(full,.4)["energy"],abs=1e-11)


def test_scalar_shift_does_not_destroy_heat_capacity_or_entropy():
    base=np.diag([0.,.5,1.5])
    results=[thermal_trace(matrix_hamiltonian(base+shift*np.eye(3)),
        {"betas":[3.],"thermal_method":"exact"}) for shift in (0.,1e12)]
    for key in ("heat_capacity","entropy"):
        assert results[1]["grid"][0][key]["value"]==pytest.approx(results[0]["grid"][0][key]["value"],abs=1e-13)


def test_local_scalar_accumulation_is_order_independent():
    import itertools
    for shifts in itertools.permutations((1.,1e16,-1e16)):
        h=local_hamiltonian([2],[((0,),shift*np.eye(2)) for shift in shifts])
        assert h.energy_offset==1.
        result=thermal_trace(h,{"betas":[2.],"thermal_method":"exact"})
        assert result["grid"][0]["energy"]["value"]==1.


def test_partial_identity_shift_is_preserved_until_cancellation():
    a=np.diag([1e16,1e16+2.]); expected=dense_reference(np.diag([0.,2.]),1.)["energy"]
    choices=[matrix_hamiltonian(a,energy_offset=-1e16),matrix_hamiltonian(csr_matrix(a),energy_offset=-1e16),
             local_hamiltonian([2],[((0,),a),((0,),-1e16*np.eye(2))])]
    for h in choices:
        result=thermal_trace(h,{"betas":[1.],"thermal_method":"exact"})
        assert result["grid"][0]["energy"]["value"]==pytest.approx(expected,abs=1e-12)


def test_observable_identity_offsets_leave_tpq_uncertainty_unchanged():
    h=matrix_hamiltonian(complex_matrix()); z=np.diag([-1.,0.,1.])
    result=thermal_trace(h,{"betas":[1.],"thermal_method":"tpq","random_samples":64,"krylov_steps":3},
        observables={"z":z,"shifted":z+1e15*np.eye(3)})
    obs=result["grid"][0]["observables"]
    assert obs["z"]["stderr"]==pytest.approx(obs["shifted"]["stderr"],abs=1e-14)
    assert obs["z"]["centered_value"]==pytest.approx(obs["shifted"]["centered_value"],abs=1e-14)


def test_observable_copies_have_incremental_resource_preflight(monkeypatch):
    import importlib
    module=importlib.import_module("quantum.thermal_trace")
    original=module.matrix_hamiltonian; calls=[]
    def counted(*args,**kwargs):
        calls.append(1)
        return original(*args,**kwargs)
    monkeypatch.setattr(module,"matrix_hamiltonian",counted)
    h=matrix_hamiltonian(np.eye(100)); matrix=np.eye(100)
    with pytest.raises(ValueError,match="max_memory_mb"):
        thermal_trace(h,{"betas":[1.],"thermal_method":"exact","max_memory_mb":3},
            observables={str(i):matrix for i in range(20)})
    assert 0<len(calls)<20


def test_tpq_diagonal_trace_is_exact_for_random_phase_starts():
    h=matrix_hamiltonian(np.diag([-.5,.2,1.,1.7]))
    result=thermal_trace(h,{"betas":[0.,.8,15.],"thermal_method":"tpq","random_samples":6,
        "krylov_steps":4,"return_probabilities":True})
    assert result["status"]=="ok" and result["sampling"]["random_state_samples"]==6
    for row,beta in zip(result["grid"],[0.,.8,15.]):
        ref=dense_reference(np.diag([-.5,.2,1.,1.7]),beta)
        assert row["energy"]["value"]==pytest.approx(ref["energy"],abs=1e-11)
        assert row["heat_capacity"]["stderr"]<1e-10
        np.testing.assert_allclose(row["basis_probabilities"],ref["probabilities"],atol=1e-11)


def test_complex_tpq_is_statistically_consistent_with_exact_trace():
    h=complex_matrix()
    result=thermal_trace(matrix_hamiltonian(h),{"betas":[.3,1.],"thermal_method":"tpq",
        "random_samples":256,"krylov_steps":3,"seed":19})
    assert result["status"]=="ok"
    for row,beta in zip(result["grid"],[.3,1.]):
        expected=dense_reference(h,beta)["energy"]
        assert abs(row["energy"]["value"]-expected)<5*row["energy"]["stderr"]+1e-10


def test_insufficient_krylov_space_is_inconclusive():
    result=thermal_trace(matrix_hamiltonian(complex_matrix()),{"betas":[8.],
        "thermal_method":"tpq","random_samples":4,"krylov_steps":1})
    assert result["status"]=="inconclusive" and not result["convergence"]["krylov_converged"]


def test_actual_basis_measurements_have_correct_gibbs_distribution():
    h=np.array([[0.,.7j],[-.7j,.9]])
    result=thermal_trace(matrix_hamiltonian(h,local_dimensions=[2]),{"betas":[1.],
        "thermal_method":"exact","basis_samples":20000,"seed":37})
    row=result["grid"][0]
    counts=np.bincount(row["basis_samples"]["indices"],minlength=2)/20000
    np.testing.assert_allclose(counts,dense_reference(h,1.)["probabilities"],atol=.015)
    assert row["basis_samples"]["distribution"]=="exact_gibbs_diagonal"


def test_nonhermitian_and_uncertified_matrix_free_input_rejected():
    with pytest.raises(ValueError,match="Hermitian"):
        matrix_hamiltonian(np.array([[0,1],[0,1]]))
    with pytest.raises(ValueError,match="hermitian"):
        matrix_hamiltonian(aslinearoperator(np.eye(3)))
    declared=matrix_hamiltonian(aslinearoperator(complex_matrix()),hermitian=True)
    assert declared.metadata["hermiticity"]=="user_declared"


def test_matrix_free_exact_is_centered_before_diagonalization():
    matrix=1e16*np.eye(2)+np.array([[0.,1.],[1.,0.]])
    result=thermal_trace(matrix_hamiltonian(aslinearoperator(matrix),hermitian=True),
        {"betas":[1.],"thermal_method":"exact"})
    ref=dense_reference(np.array([[0.,1.],[1.,0.]]),1.)
    assert result["grid"][0]["heat_capacity"]["value"]==pytest.approx(ref["heat_capacity"],abs=1e-12)
    assert result["grid"][0]["entropy"]["value"]==pytest.approx(ref["entropy"],abs=1e-12)


def test_opaque_matvec_large_origin_cannot_falsely_certify_krylov_convergence():
    centered=np.diag([-1.,1.]); shifted=centered+1e14*np.eye(2)
    request={"betas":[5.],"thermal_method":"tpq","krylov_steps":2,"random_samples":4}
    result=thermal_trace(matrix_hamiltonian(aslinearoperator(shifted),hermitian=True),request)
    assert result["status"]=="inconclusive" and result["convergence"]["roundoff_limited"]
    supplied=thermal_trace(matrix_hamiltonian(aslinearoperator(centered),hermitian=True,energy_offset=1e14),request)
    assert supplied["status"]=="ok"
    assert supplied["grid"][0]["heat_capacity"]["value"]==pytest.approx(dense_reference(centered,5.)["heat_capacity"],abs=1e-12)


def test_observable_names_cannot_override_hamiltonian_precision_diagnostics():
    h=matrix_hamiltonian(aslinearoperator(1e14*np.eye(2)+np.diag([-1.,1.])),hermitian=True)
    result=thermal_trace(h,{"betas":[5.],"thermal_method":"tpq","krylov_steps":2,"random_samples":4},
        observables={"hamiltonian":np.eye(2),"observables":np.eye(2)})
    assert result["status"]=="inconclusive" and result["convergence"]["roundoff_limited"]
    assert result["convergence"]["matvec_roundoff_floors"]["hamiltonian"]>1.


def test_cli_preserves_energy_offset_and_rejects_unknown_hamiltonian_fields():
    from quantum.thermal_cli import run_input
    source={"matrix":[[0.,1.],[1.,0.]],"energy_offset":100.}
    result=run_input({"hamiltonian":source,"settings":{"betas":[1.]}})
    assert result["grid"][0]["energy"]["value"]==pytest.approx(100-np.tanh(1.))
    with pytest.raises(ValueError,match="unknown Hamiltonian"):
        run_input({"hamiltonian":{**source,"sector":"not implemented"},"settings":{"betas":[1.]}})


def test_resources_checked_before_tensor_or_dense_allocation():
    with pytest.raises(ValueError,match="max_memory_mb"):
        thermal_trace(local_hamiltonian([3]*20,[]),{"betas":[1.],"max_memory_mb":1})
    with pytest.raises(ValueError,match="max_memory_mb"):
        thermal_trace(matrix_hamiltonian(np.eye(100)),{"betas":[1.],"thermal_method":"exact","max_memory_mb":.1})


def test_full_dense_api_handles_zero_hamiltonian_and_single_dimension():
    for d in (1,3):
        result=thermal_trace(matrix_hamiltonian(np.zeros((d,d))),{"betas":[0.,5.],
            "thermal_method":"tpq","random_samples":3,"krylov_steps":2})
        assert result["status"]=="ok"
        assert result["grid"][1]["entropy"]["value"]==pytest.approx(np.log(d))


def test_legacy_krylov_complex_inner_products_match_exponential():
    from quantum.ftlm import _lanczos,_ritz_pairs,_tpq_realization
    from scipy.linalg import expm
    h=complex_matrix(); vector=np.array([.3,.5,.9]); vector/=np.linalg.norm(vector)
    a,b,_=_lanczos(csr_matrix(h),vector,3)
    values,weights,_=_ritz_pairs(a,b)
    assert weights@np.exp(-.8*values)==pytest.approx(np.vdot(vector,expm(-.8*h)@vector).real,abs=1e-12)
    seed=53; start=np.random.default_rng(seed).normal(size=3); start/=np.linalg.norm(start)
    betas,energies,_,_,_=_tpq_realization(csr_matrix(h),3.,.8,np.random.default_rng(seed),slice_beta=.1)
    rho=expm(-.8*h)
    expected=(np.vdot(start,rho@h@start)/np.vdot(start,rho@start)).real
    assert energies[-1]==pytest.approx(expected,abs=1e-11)


@pytest.mark.parametrize("method",["exact","tpq"])
def test_cli_reads_complex_matrix_and_writes_samples(tmp_path,method):
    import json,subprocess,os
    path=tmp_path/"input.json"; output=tmp_path/"output.json"
    path.write_text(json.dumps({"hamiltonian":{"local_dimensions":[2],"matrix":[[0,{"kind":"complex","re":0,"im":1}],
        [{"kind":"complex","re":0,"im":-1},.5]]},"settings":{"temperatures":[1.],"basis_samples":20,"thermal_method":method}}))
    process=subprocess.run([sys.executable,"-m","quantum.thermal_cli",str(path),"--output",str(output)],
        env={**os.environ,"PYTHONPATH":str(Path(__file__).resolve().parents[2])},capture_output=True,text=True)
    assert process.returncode==0,process.stderr
    result=json.loads(output.read_text())
    assert len(result["grid"][0]["basis_samples"]["indices"])==20
