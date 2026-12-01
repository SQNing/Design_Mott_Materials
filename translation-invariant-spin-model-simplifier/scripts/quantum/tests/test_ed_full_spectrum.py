"""Full-spectrum requests and physical resource limits, not fixed N caps."""
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy import sparse

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from common.quantum_method_routing import quantum_method_stage_decision,estimate_hilbert_dimension
from quantum.ed_solver import _lowest_eigenpairs
from quantum.ed_sectors import enumerate_states,state_powers
from three_dimensional.workflow import run_three_dimensional_workflow
from helpers import chain_model,heisenberg_dense_reference
from test_retained_ed import pair_model,run_ed,dense_reference


def test_routing_has_no_implicit_dimension_cap():
    decision = quantum_method_stage_decision({"local_dim":2,"cluster_size":70},
        {"spin":.5,"sz_total":35,"max_memory_mb":64})
    assert decision["status"] == "ok"
    assert decision["hilbert_dimension"] == 2**70
    assert decision["ed_max_dimension"] is None


def test_hilbert_estimate_does_not_overflow_float():
    assert estimate_hilbert_dimension({"local_dim":3,"cluster_size":800}) == 3**800


def test_full_spectrum_dense_fallback_above_old_arpack_boundary():
    matrix = sparse.diags(np.arange(1025,dtype=float),format="csr")
    values,vectors,method,_ = _lowest_eigenpairs(matrix,1025,1e-12,100,7)
    np.testing.assert_allclose(values,np.arange(1025),atol=1e-12)
    assert method == "dense-lapack" and vectors.shape == (1025,1025)


def test_public_spin_full_spectrum_matches_independent_dense():
    model = chain_model()
    result = run_three_dimensional_workflow(model,{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[4,1,1],"eigenvalues":"all","max_memory_mb":64})
    assert result["status"] == "ok",result
    calculation = result["calculation"]
    np.testing.assert_allclose(calculation["eigenvalues"],
        np.linalg.eigvalsh(heisenberg_dense_reference(model,[4,1,1],.5)),atol=1e-11)
    assert calculation["spectrum_complete"]
    assert calculation["dense_hamiltonian_allocated"]


def test_public_spin_huge_product_space_small_sector():
    result = run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[70,1,1],"sz_total":35,"momentum":[0,0,0],
        "eigenvalues":"all","max_memory_mb":64,"max_dimension":1})
    assert result["status"] == "ok",result
    calc = result["calculation"]
    assert calc["sector"]["sector_dimension"] == 1
    assert calc["eigenvalues"] == pytest.approx([70/4])
    assert calc["spectrum_complete"] and calc["spectrum_scope"] == "selected_sector"


def test_long_codes_do_not_wrap_at_64_bits():
    states,codes = enumerate_states(70,.5,35)
    assert states.shape == (1,70)
    assert int(codes[0]) == 2**70-1
    assert int(state_powers(70,2)[0]) == 2**69


def test_retained_full_spectrum_values_only_in_public_research(tmp_path):
    onsite = np.array([[.2,.1j,0],[-.1j,.4,.12],[0,.12,-.3]])
    pair = np.diag(np.arange(9.)/13)
    onsites,bonds = [(0,onsite)],[(0,0,[1,0,0],pair)]
    result,_ = run_ed(tmp_path,pair_model(3,onsites,bonds),supercell_shape=[2,1,1],
                      eigenvalues="all",eigenvalues_only=True)
    assert result["scientific_status"] == "usable_within_scope",result
    calc = result["calculation"]
    np.testing.assert_allclose(calc["eigenvalues"],
        np.linalg.eigvalsh(dense_reference(3,[2,1,1],1,onsites,bonds)),atol=1e-12)
    assert calc["spectrum_complete"] and calc["eigenvectors_computed"] is False
    assert calc["residual_norms"] is None


def test_basis_memory_checked_before_enumeration(monkeypatch):
    import quantum.ed_solver as solver
    from three_dimensional.spin_system import PeriodicSpinSystem
    from types import SimpleNamespace
    system = SimpleNamespace(site_count=40,shape=(40,1,1),basis_count=1,
                             source=[],target=[],matrices=[])
    def forbidden(*args,**kwargs):
        raise AssertionError("enumerated an enormous basis before resource preflight")
    monkeypatch.setattr(solver,"enumerate_states",forbidden)
    with pytest.raises(ValueError,match="memory|workspace"):
        solver._assemble_sector(system,.5,None,None,64)


def test_values_only_spin_spectrum_and_sector_comparisons():
    result = run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[4,1,1],"eigenvalues":"all","eigenvalues_only":True,
        "sz_total":0,"compare_sectors":[{"sz_total":1}],"observables":["gaps","level_statistics"]})
    assert result["status"] == "ok",result
    calc = result["calculation"]
    assert calc["spectrum_complete"] and not calc["eigenvectors_computed"]
    assert calc["residual_norms"] is None
    assert len(calc["compare_sectors"][0]["eigenvalues"]) == 4


def test_general_spin_momentum_uses_the_actual_local_dimension():
    # This sector uses digits 0 and 1 only, but the base is 3 rather than 2.
    result = run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":1,
        "supercell_shape":[6,1,1],"sz_total":-5,"momentum":[0,0,0],"eigenvalues":"all"})
    assert result["status"] == "ok",result
    calc = result["calculation"]
    assert calc["sector"]["sector_dimension"] == 1
    assert calc["eigenvalues"] == pytest.approx([6.])


def test_large_local_spin_has_no_uint8_digit_limit():
    spin = 128.5
    result = run_three_dimensional_workflow(chain_model(.5),{"task":"quantum_low_energy","spin":spin,
        "supercell_shape":[2,1,1],"sz_total":0,"eigenvalues":"all","max_memory_mb":64})
    assert result["status"] == "ok",result
    expected = [.5*(j*(j+1)-2*spin*(spin+1)) for j in range(258)]
    np.testing.assert_allclose(result["calculation"]["eigenvalues"],expected,atol=1e-9)


def test_large_spin_ladder_moves_and_correlations_do_not_narrow_to_int16():
    result = run_three_dimensional_workflow(chain_model(.5),{"task":"quantum_low_energy","spin":20000,
        "supercell_shape":[2,1,1],"sz_total":39999,"eigenvalues":"all",
        "observables":["correlations"],"max_memory_mb":64})
    assert result["status"] == "ok",result
    calc = result["calculation"]
    np.testing.assert_allclose(calc["eigenvalues"],[399960000,400000000],rtol=0,atol=1e-6)
    assert calc["observables"]["static"]["correlations"]["matrix"][0][1] == pytest.approx(399960000,abs=1e-6)


def test_counting_a_huge_local_spin_does_not_allocate_spin_tables(monkeypatch):
    import quantum.ed_sectors as sectors
    def forbidden(*args,**kwargs):
        raise AssertionError("basis dimension allocated local spin tables")
    monkeypatch.setattr(sectors,"spin_digit_data",forbidden)
    assert sectors.basis_dimension(2,500000,1000000) == 1
    decision = quantum_method_stage_decision({"local_dim":1000001,"cluster_size":2},
                {"sz_total":1000000,"max_memory_mb":1})
    assert decision["status"] == "unsupported" and "max_memory_mb" in decision["blocker"]


def test_python_integer_momentum_workspace_is_checked_before_enumeration(monkeypatch):
    import quantum.ed_solver as solver
    from types import SimpleNamespace
    system = SimpleNamespace(site_count=300,shape=(300,1,1),basis_count=1,source=[],target=[],matrices=[])
    def forbidden(*args,**kwargs):
        raise AssertionError("boxed-integer momentum workspace was not budgeted")
    monkeypatch.setattr(solver,"enumerate_states",forbidden)
    with pytest.raises(ValueError,match="workspace"):
        solver._assemble_sector(system,.5,149,[0,0,0],6)


def test_ground_state_observables_have_a_budget_without_state_analysis():
    result = run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[100,1,1],"sz_total":50,"eigenvalues":1,
        "observables":["correlations"],"max_memory_mb":.05})
    assert result["status"] == "invalid_request" and "workspace" in result["blocker"]


def test_comparison_requested_level_count_is_clipped_to_its_dimension():
    result = run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[2,1,1],"sz_total":1,"eigenvalues":1000,
        "compare_sectors":[{"sz_total":-1}],"max_memory_mb":.1})
    assert result["status"] == "ok",result
    compare = result["calculation"]["compare_sectors"][0]
    assert compare["spectrum_complete"] and compare["spectrum_scope"] == "selected_sector"
    assert compare["eigenvectors_computed"] and compare["dense_hamiltonian_allocated"]
    from research.report import _summary
    saved = _summary(result["calculation"])["compare_sectors"][0]
    assert saved["spectrum_complete"] and saved["method"] == "dense-lapack"


def test_any_dense_comparison_is_disclosed():
    result = run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy","spin":.5,
        "supercell_shape":[12,1,1],"eigenvalues":1,
        "compare_sectors":[{"sz_total":6}],"max_memory_mb":64})
    assert result["status"] == "ok",result
    calc = result["calculation"]
    assert not calc["sector_dense_diagonalized"]
    assert calc["dense_hamiltonian_allocated"]
    assert calc["compare_sectors"][0]["method"] == "dense-lapack"


def test_astronomical_cluster_rejected_before_constructing_its_dimension(monkeypatch):
    import common.quantum_method_routing as routing
    def forbidden(*args,**kwargs):
        raise AssertionError("constructed an enormous integer before budget check")
    monkeypatch.setattr(routing,"estimate_hilbert_dimension",forbidden)
    decision = routing.quantum_method_stage_decision({"local_dim":2,"cluster_size":10**9},
        {"sz_total":5*10**8,"max_memory_mb":1})
    assert decision["status"] == "unsupported"
    assert "max_memory_mb" in decision["blocker"]


def test_retained_astronomical_cluster_checks_minimum_storage_first():
    from quantum.retained_ed import prepare_retained_ed
    from test_retained_ed import canonical
    model = canonical(pair_model(3,[(0,np.diag([0.,1.,2.]))],[]))
    with pytest.raises(ValueError,match="minimum vector workspace"):
        prepare_retained_ed(model,{"supercell_shape":[10**9,1,1],"max_memory_mb":1})
