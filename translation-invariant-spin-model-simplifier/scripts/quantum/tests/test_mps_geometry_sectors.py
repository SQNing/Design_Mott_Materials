"""MPS geometry is an ordering choice; charge restriction must be explicit."""
import itertools
import sys
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from quantum.mpo_compiler import mps_site_order,compile_opsum


def system(shape,basis=1,matrix=None):
    cells=list(itertools.product(*(range(n) for n in shape)))
    return SimpleNamespace(shape=shape,basis_count=basis,site_count=len(cells)*basis,
        cells=np.asarray(cells),source=[0],target=[1],matrices=[np.eye(3) if matrix is None else matrix])


def test_three_dimensional_order_is_bijective_and_locally_contiguous():
    s=system((3,2,2))
    order,geometry=mps_site_order(s)
    assert sorted(order)==list(range(s.site_count))
    assert geometry=="finite_3d"
    assert np.all(np.abs(np.diff(s.cells[order],axis=0)).sum(axis=1)==1)


def test_custom_mps_order_preserves_each_bond():
    s=system((2,2,2))
    order=[7,4,5,2,3,0,1,6]
    spec=compile_opsum(s,.5,{"mps_order":order})
    assert spec["mps_order"]==order
    assert spec["bonds"][0]["source"]==5 and spec["bonds"][0]["target"]==6
    with pytest.raises(ValueError,match="permutation|biject"):
        mps_site_order(s,{"mps_order":[0]*8})


def test_u1_symmetry_does_not_automatically_select_zero_sz():
    spec=compile_opsum(system((4,1,1)),.5)
    assert spec["has_u1_symmetry"] is True
    assert spec["conserve_sz"] is False and spec["sz_total"] is None


def test_explicit_sz_sector_is_validated_and_preserved():
    spec=compile_opsum(system((3,1,1)),.5,{"sz_total":1.5})
    assert spec["conserve_sz"] and spec["sz_total"]==1.5
    assert sum(spec["initial_spin_digits"])==0  # descending-m Julia basis
    with pytest.raises(ValueError,match="sz_total"):
        compile_opsum(system((3,1,1)),.5,{"sz_total":0})
    with pytest.raises(ValueError,match="conserv|Sz"):
        compile_opsum(system((4,1,1),matrix=np.diag([1.,0.,0.])),.5,{"sz_total":0})


def test_tiny_nonzero_couplings_are_retained():
    spec=compile_opsum(system((2,1,1),matrix=np.diag([1.,1e-16,.5])),.5)
    assert ["Sy","Sy",1e-16] in spec["bonds"][0]["terms"]


def test_netket_uses_requested_or_full_hilbert_space():
    nk=pytest.importorskip("netket")
    from quantum.run_vmc_netket import build_hamiltonian
    spec=compile_opsum(system((3,1,1)),.5)
    hilbert,_,_=build_hamiltonian(nk,spec)
    assert hilbert.n_states==8
    spec=compile_opsum(system((3,1,1)),.5,{"sz_total":1.5})
    hilbert,_,_=build_hamiltonian(nk,spec)
    assert hilbert.n_states==1
    np.testing.assert_array_equal(hilbert.all_states(),[[1,1,1]])


@pytest.mark.parametrize("spin",[.5,1.])
def test_netket_matrix_order_matches_physical_positive_sz(spin):
    nk=pytest.importorskip("netket")
    from quantum.run_vmc_netket import build_hamiltonian,_spin_matrices
    spec={"format":"spinforge-opsum/v1","spin":spin,"site_count":1,
          "local_dim":int(2*spin+1),"bonds":[],"sz_total":spin}
    hilbert,_,_=build_hamiltonian(nk,spec)
    sz=nk.operator.LocalOperator(hilbert,_spin_matrices(spin)["Sz"],[0])
    assert sz.to_dense()[0,0]==pytest.approx(spin)


def test_fixed_magnetization_update_changes_spin_one_populations():
    pytest.importorskip("netket")
    import jax
    import jax.numpy as jnp
    from quantum.netket_sampling import SpinRedistributionRule
    rule=SpinRedistributionRule(3)
    sigma=jnp.zeros((256,2),dtype=jnp.int32)
    proposed,correction=rule.transition(None,None,None,None,jax.random.key(7),sigma)
    states=np.asarray(proposed)
    assert correction is None
    assert set(map(tuple,states))=={(-2,2),(0,0),(2,-2)}
    np.testing.assert_array_equal(states.sum(axis=1),np.zeros(256))


def test_ordinary_dmrg_preflights_bond_dimension_budget():
    from quantum.mpo_compiler import estimate_spin_mps_workspace
    s=system((24,1,1))
    spec=compile_opsum(s,.5)
    with pytest.raises(ValueError,match="max_memory_mb"):
        estimate_spin_mps_workspace(spec,{"dmrg_maxdim":100000,"max_memory_mb":1})


def test_vmc_selection_is_resource_based_and_keeps_requested_sector():
    from quantum.vmc_driver import compile_spin_vmc
    spec=compile_spin_vmc(system((24,1,1)),{"spin":.5,"sz_total":12,"vmc_sampler":"full_sum",
        "vmc_n_samples":1,"vmc_final_samples":1})
    assert spec["sz_total"]==12 and spec["vmc_sampler"]=="full_sum"
    with pytest.raises(ValueError,match="workspace"):
        compile_spin_vmc(system((24,1,1)),{"spin":.5,"vmc_sampler":"full_sum","max_memory_mb":1})


def test_vmc_ed_crosscheck_has_no_site_count_cap_and_compares_same_sector():
    from quantum.vmc_driver import _crosscheck
    s=system((70,1,1))
    result=_crosscheck(s,.5,.25/70,0.,70,{"sz_total":35,"max_memory_mb":64})
    assert result["consistent"] and result["reference_energy_per_site"]==pytest.approx(.25/70)


def test_netket_mcmc_visits_all_spin_one_pair_charge_states():
    nk=pytest.importorskip("netket")
    import jax
    import jax.numpy as jnp
    from quantum.netket_sampling import SpinRedistributionRule
    hilbert=nk.hilbert.Spin(s=1,N=2,total_sz=0)
    sampler=nk.sampler.MetropolisSampler(hilbert,rule=SpinRedistributionRule(3),n_chains=16)
    state=nk.vqs.MCState(sampler,nk.models.RBMMultiVal(n_classes=3,alpha=1,param_dtype=complex),
                         n_samples=512,seed=11)
    state.parameters=jax.tree_util.tree_map(jnp.zeros_like,state.parameters)
    samples=np.asarray(state.samples).reshape(-1,2)
    assert set(map(tuple,samples))=={(-2,2),(0,0),(2,-2)}


def test_correlation_output_is_in_dmrg_memory_budget():
    from quantum.mpo_compiler import estimate_spin_mps_workspace
    s=system((1000,1,1))
    spec=compile_opsum(s,.5)
    with pytest.raises(ValueError,match="max_memory_mb"):
        estimate_spin_mps_workspace(spec,{"dmrg_maxdim":1,"max_memory_mb":24})


def test_double_mpo_variance_environment_is_budgeted():
    from quantum.mpo_compiler import estimate_spin_mps_workspace
    s=system((20,1,1))
    s.source=list(range(10)); s.target=list(range(10,20)); s.matrices=[np.eye(3)]*10
    spec=compile_opsum(s,.5)
    with pytest.raises(ValueError,match="max_memory_mb"):
        estimate_spin_mps_workspace(spec,{"dmrg_maxdim":256,"observables":False,"max_memory_mb":800})


def test_netket_hidden_index_memory_is_checked_before_enumeration():
    from quantum.vmc_driver import compile_spin_vmc
    req={"spin":1.,"sz_total":10.,"vmc_sampler":"full_sum","observables":False,
         "vmc_n_samples":1,"vmc_final_samples":1,"max_memory_mb":640}
    with pytest.raises(ValueError,match="index enumeration workspace"):
        compile_spin_vmc(system((16,1,1)),req)
    result=compile_spin_vmc(system((16,1,1)),{**req,"vmc_sampler":"auto"})
    assert result["vmc_sampler"]=="metropolis"


def test_variance_workspace_includes_local_physical_indices():
    from quantum.mpo_compiler import estimate_spin_mps_workspace
    s=system((20,1,1))
    s.source=list(range(10)); s.target=list(range(10,20)); s.matrices=[np.eye(3)]*10
    spec=compile_opsum(s,1.)
    with pytest.raises(ValueError,match="max_memory_mb"):
        estimate_spin_mps_workspace(spec,{"dmrg_maxdim":256,"observables":False,"max_memory_mb":5600})


def test_small_high_spin_space_uses_cheaper_netket_generic_index():
    from quantum.vmc_driver import compile_spin_vmc
    result=compile_spin_vmc(system((2,1,1)),{"spin":10.,"sz_total":0.,"vmc_sampler":"full_sum",
        "vmc_n_samples":1,"vmc_final_samples":1,"observables":False,"max_memory_mb":512})
    assert result["vmc_sampler"]=="full_sum"
    assert result["estimated_index_workspace_bytes"]==64*441*4


@pytest.mark.parametrize("field,value",[("momentum",[0,0,0]),("symmetry_sector",{"generators":[]}),
    ("charge_sectors",[{"name":"N"}]),("compare_sectors",[{}]),("boundary","open")])
def test_unimplemented_variational_spaces_are_rejected(field,value):
    with pytest.raises(ValueError,match=field+"|boundary"):
        compile_opsum(system((4,1,1)),.5,{field:value})


@pytest.mark.parametrize("task",["quantum_ground_state_dmrg","quantum_ground_state_vmc"])
def test_public_capability_rejects_ignored_sector_before_launch(task):
    from research.adapters import capability_for
    result=capability_for({"local_hilbert":{"classical_spaces":{}}},task,{"momentum":[0,0,0]})
    assert result["status"]=="unsupported" and "momentum" in result["blocker"]
