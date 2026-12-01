"""Finite-group irreps and additional commuting spin symmetries."""
import sys
from pathlib import Path
import numpy as np
import pytest
from scipy import sparse
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))

from helpers import chain_model,heisenberg_dense_reference
from three_dimensional.workflow import run_three_dimensional_workflow


def test_nonabelian_character_projectors_and_rows():
    from quantum.finite_groups import monomial_blocks
    # Two copies of the three-point permutation representation of S3.
    actions = [(np.array([1,2,0,4,5,3]),np.ones(6)),
               (np.array([1,0,2,4,3,5]),np.ones(6))]
    blocks, metadata = monomial_blocks(actions,["cycle","reflection"],memory_mb=32)
    assert metadata["order"] == 6
    assert sorted(metadata["irrep_dimensions"]) == [1,1,2]
    assert sum(q.shape[1] for _,q in blocks) == 6
    q = sparse.hstack([q for _,q in blocks]).toarray()
    np.testing.assert_allclose(q.conj().T@q,np.eye(6),atol=1e-10)
    h = np.kron([[.3,.7],[.7,-.1]],np.eye(3))
    for label,q in blocks:
        np.testing.assert_allclose(h@q-q@(q.conj().T@h@q),0,atol=1e-10)
        assert q.shape[1] == 2


def test_nonunitary_group_action_is_rejected():
    from quantum.finite_groups import monomial_blocks
    with pytest.raises(ValueError,match="unitary|permutation"):
        monomial_blocks([(np.array([0,0]),np.ones(2))],["broken"],memory_mb=32)


def test_spin_parity_and_flip_partition_momentum_block():
    all_values=[]
    for parity in (-1,1):
        for flip in (-1,1):
            req={"task":"quantum_low_energy","spin":.5,"supercell_shape":[6,1,1],
                 "sz_total":0,"momentum":[0,0,0],"eigenvalues":"all",
                 "symmetry_sector":{"generators":[
                     {"name":"reflection","sites":[5,4,3,2,1,0]},
                     {"name":"spin_flip","local_permutation":[1,0]}],
                     "characters":{"reflection":parity,"spin_flip":flip}}}
            result=run_three_dimensional_workflow(chain_model(),req)
            if result["status"] != "ok":
                assert "empty" in str(result)
                continue
            calc=result["calculation"]
            assert calc["sector"]["symmetry_sector"]["characters"]==req["symmetry_sector"]["characters"]
            all_values.extend(calc["eigenvalues"])
    base=run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
          "supercell_shape":[6,1,1],"sz_total":0,"momentum":[0,0,0],"eigenvalues":"all"})
    np.testing.assert_allclose(sorted(all_values),base["calculation"]["eigenvalues"],atol=1e-10)


def test_reflection_rejected_at_incompatible_momentum():
    result=run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[6,1,1],"sz_total":0,"momentum":[1,0,0],
        "symmetry_sector":{"generators":[{"name":"P","sites":[5,4,3,2,1,0]}],
                           "characters":{"P":1}}})
    assert result["status"] != "ok"
    assert "momentum" in str(result) or "preserve" in str(result)


def test_false_full_hamiltonian_symmetry_cannot_be_projected():
    # A site transposition is not a symmetry of a six-site ring.
    result=run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[6,1,1],"sz_total":0,"momentum":[0,0,0],
        "symmetry_sector":{"generators":[{"name":"bad","sites":[1,0,2,3,4,5]}],
                           "characters":{"bad":1}}})
    assert result["status"] != "ok"
    assert "Hamiltonian" in str(result)


def test_spin_flip_sector_reports_sz_variance_outside_sector():
    # H=0: a spin-flip eigenstate (|up>+|down>)/sqrt(2) has <Sz>=0,
    # but Sz is NOT sharp. Projecting Sz alone would incorrectly return 0.
    from types import SimpleNamespace
    from quantum.ed_solver import solve_quantum_low_energy
    system=SimpleNamespace(site_count=1,shape=(1,1,1),basis_count=1,
                           source=[],target=[],matrices=[],cells=np.array([[0,0,0]]))
    result=solve_quantum_low_energy(system,{"spin":.5,"eigenvalues":"all","eigenstate_analysis":True,
        "symmetry_sector":{"generators":[{"name":"flip","local_permutation":[1,0]}],"characters":{"flip":1}}})
    item=result["eigenstate_analysis"]["states"][0]["quantum_numbers"]["total_sz"]
    assert item["expectation"]==pytest.approx(0,abs=1e-12)
    assert item["variance"]==pytest.approx(.25)
    assert not item["good_quantum_number"]


def test_spin_nonabelian_group_full_spectrum():
    result=run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[3,1,1],"eigenvalues":"all","eigenstate_analysis":True,
        "symmetry_sector":{"generators":[{"name":"T","sites":[1,2,0]},
                                            {"name":"P","sites":[0,2,1]}]}})
    assert result["status"]=="ok",result
    calc=result["calculation"]
    assert calc["symmetry_group"]["order"]==6
    assert calc["spectrum_complete"] and calc["spectrum_scope"]=="full_hilbert_space"
    expected=np.linalg.eigvalsh(heisenberg_dense_reference(chain_model(),[3,1,1],.5))
    np.testing.assert_allclose(calc["eigenvalues"],expected,atol=1e-10)


def test_spin_explicit_charge_routes_before_full_basis_budget():
    result=run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[70,1,1],"eigenvalues":"all","max_memory_mb":32,
        "charge_sectors":[{"name":"Nup","local_values":[0,1],"total":70}]})
    assert result["status"]=="ok",result
    calc=result["calculation"]
    assert calc["sector"]["sector_dimension"]==1
    np.testing.assert_allclose(calc["eigenvalues"],[17.5])


def test_symmetry_only_analysis_and_comparison_scope_are_selected():
    from types import SimpleNamespace
    from quantum.ed_solver import solve_quantum_low_energy
    zz=np.diag([0.,0.,1.])
    system=SimpleNamespace(site_count=3,shape=(1,1,1),basis_count=3,
        source=[0,1],target=[1,2],matrices=[zz,zz],cells=np.array([[0,0,0]]))
    result=solve_quantum_low_energy(system,{"spin":.5,"eigenvalues":"all","eigenstate_analysis":True,
        "compare_sectors":[{}],"symmetry_sector":{"generators":[{"name":"P","sites":[2,1,0]}],"characters":{"P":-1}}})
    assert result["eigenstate_analysis"]["scope"]=="selected_invariant_sector"
    assert result["compare_sectors"][0]["spectrum_scope"]=="selected_sector"
