"""Selected product bases must never require the complete Hilbert space."""
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from test_retained_ed import pair_model,canonical,dense_reference,run_ed


def exchange(d):
    return np.eye(d*d).reshape(d,d,d,d).transpose(1,0,2,3).reshape(d*d,d*d)


def test_qutrit_number_sector_matches_independent_full_matrix():
    from quantum.product_sectors import solve_product_ed
    pair=exchange(3)
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],pair)]))
    request={"supercell_shape":[4,1,1],"charge_sectors":[{"name":"N","local_values":[0,1,2],"total":3}],
             "eigenvalues":"all","eigenstate_analysis":True,"observables":["local_density_matrices"]}
    result=solve_product_ed(model,request)
    import json
    json.dumps(result)
    states=np.indices((3,)*4).reshape(4,-1).T
    keep=np.flatnonzero(states.sum(axis=1)==3)
    h=dense_reference(3,[4,1,1],1,[],[(0,0,[1,0,0],pair)])
    np.testing.assert_allclose(result["eigenvalues"],np.linalg.eigvalsh(h[np.ix_(keep,keep)]),atol=1e-10)
    assert result["sector"]["sector_dimension"]==16
    for state in result["eigenstate_analysis"]["states"]:
        assert state["quantum_numbers"]["N"]["value"]==3


def test_selected_charge_does_not_enumerate_full_space():
    from quantum.product_sectors import solve_product_ed
    model=canonical(pair_model(3,[(0,np.diag([.4,.8,1.2]))],[]))
    result=solve_product_ed(model,{"supercell_shape":[80,1,1],"max_memory_mb":16,
       "charge_sectors":[{"name":"N","local_values":[0,1,2],"total":0}],"eigenvalues":"all"})
    assert result["hilbert_dimension"]==3**80
    assert result["sector"]["sector_dimension"]==1
    np.testing.assert_allclose(result["eigenvalues"],[32.])


def test_two_independent_charges_and_nonabelian_irreps_cover_sector():
    from quantum.product_sectors import solve_product_ed
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],exchange(3))]))
    request={"supercell_shape":[3,1,1],"eigenvalues":"all",
       "charge_sectors":[{"name":"n1","local_values":[0,1,0],"total":1},
                         {"name":"n2","local_values":[0,0,1],"total":1}],
       "symmetry_sector":{"generators":[{"name":"T","sites":[1,2,0]},
                                         {"name":"P","sites":[0,2,1]}]}}
    result=solve_product_ed(model,request)
    assert result["symmetry_group"]["order"]==6
    assert sum(b["dimension"] for b in result["blocks"])==6
    assert any(b["label"]["irrep_dimension"]==2 and "row" in b["label"] for b in result["blocks"])
    no_group=solve_product_ed(model,{k:v for k,v in request.items() if k!="symmetry_sector"})
    np.testing.assert_allclose(result["eigenvalues"],no_group["eigenvalues"],atol=1e-10)


def test_charge_conservation_checks_full_hamiltonian_and_offsets():
    from quantum.product_sectors import solve_product_ed
    onsite=1e10*np.eye(2)+np.array([[0,.01],[.01,0]])
    model=canonical(pair_model(2,[(0,onsite)],[]))
    with pytest.raises(ValueError,match="conserv|commut"):
        solve_product_ed(model,{"supercell_shape":[3,1,1],
             "charge_sectors":[{"name":"N","local_values":[0,1],"total":0}]})


def test_public_research_retained_charge_and_irrep(tmp_path):
    result,_=run_ed(tmp_path,pair_model(3,[],[(0,0,[1,0,0],exchange(3))]),
       supercell_shape=[3,1,1],eigenvalues="all",eigenvalues_only=True,
       charge_sectors=[{"name":"N","local_values":[0,1,2],"total":3}],
       symmetry_sector={"generators":[{"name":"T","sites":[1,2,0]}],"characters":{"T":1}})
    assert result["scientific_status"]=="usable_within_scope",result
    assert result["calculation"]["spectrum_complete"]
    assert result["calculation"]["sector"]["sector_dimension"]==3


def test_charge_basis_count_matches_exhaustive_inequivalent_sites():
    from quantum.product_sectors import product_basis
    import itertools
    charges=[[[0,1,2],[1,-1,0],[0,0,1]],[[1,0,0],[0,1,0],[0,1,2]]]
    all_states=list(itertools.product(range(3),repeat=3))
    for totals in ((1,1),(2,2),(3,2)):
        expected=[s for s in all_states if all(sum(q[i][s[i]] for i in range(3))==v for q,v in zip(charges,totals))]
        if not expected:
            continue
        states,codes,_=product_basis(3,3,charges,totals,32)
        assert states.tolist()==[list(s) for s in expected]
        assert codes.tolist()==[9*s[0]+3*s[1]+s[2] for s in expected]


def test_resource_budget_precedes_charge_basis_allocation():
    from quantum.product_sectors import product_basis
    with pytest.raises(ValueError,match="max_memory_mb"):
        product_basis(60,3,[[[0,1,2]]*60],(60,),1)


def test_cancelled_charge_breaking_terms_are_not_false_rejections():
    from quantum.product_sectors import solve_product_ed
    x=np.array([[0,1],[1,0]],complex)
    # A hidden one-site term in a pair is canceled by the explicit onsite.
    model=canonical(pair_model(2,[(0,-x)],[(0,0,[1,0,0],np.kron(x,np.eye(2)))]))
    result=solve_product_ed(model,{"supercell_shape":[3,1,1],"eigenvalues":"all",
        "charge_sectors":[{"name":"N","local_values":[0,1],"total":1}]})
    np.testing.assert_allclose(result["eigenvalues"],0,atol=1e-12)


def test_huge_identity_charge_offset_does_not_hide_nonconservation():
    from quantum.product_sectors import solve_product_ed
    model=canonical(pair_model(2,[(0,np.array([[0,1],[1,0]]))],[]))
    with pytest.raises(ValueError,match="conserv|commut"):
        solve_product_ed(model,{"supercell_shape":[1,1,1],
            "charge_sectors":[{"name":"N","local_values":[10**18,10**18+1],"total":10**18}]})


def test_distant_unused_charge_does_not_hide_strong_forbidden_transition():
    from quantum.product_sectors import solve_product_ed
    model=canonical(pair_model(3,[(0,np.array([[0,1,0],[1,0,0],[0,0,0]]))],[]))
    with pytest.raises(ValueError,match="conserv"):
        solve_product_ed(model,{"supercell_shape":[1,1,1],
            "charge_sectors":[{"name":"N","local_values":[0,1,10**12],"total":0}]})


def test_charge_certificate_workspace_is_preflighted():
    from quantum.product_sectors import prepare_product_ed
    model=canonical(pair_model(8,[],[(0,0,[1,0,0],np.diag(np.arange(64.)))]))
    with pytest.raises(ValueError,match="certificate workspace"):
        prepare_product_ed(model,{"supercell_shape":[2,1,1],"max_memory_mb":.2,
            "charge_sectors":[{"name":"N","local_values":list(range(8)),"total":0}]})


def test_public_report_keeps_irrep_labels_and_requested_properties(tmp_path):
    from research.report import render_research_report
    from research.contracts import validate_observables_block
    result,run=run_ed(tmp_path,pair_model(3,[],[(0,0,[1,0,0],exchange(3))]),
       supercell_shape=[3,1,1],eigenvalues="all",eigenstate_analysis=True,
       observables=["gaps","local_density_matrices"],
       charge_sectors=[{"name":"N","local_values":[0,1,2],"total":3}],
       symmetry_sector={"generators":[{"name":"T","sites":[1,2,0]}]})
    assert result["scientific_status"]=="usable_within_scope",result
    calc=result["calculation"]
    block=validate_observables_block(calc["observables"],backend="ed-retained-local")
    assert len(block["static"]["gaps"]["excitation_gaps"])==6
    assert calc["eigenstate_analysis"]["schema_version"]=="eigenstate-analysis/v1"
    assert all("state_indices" in g for g in calc["eigenstate_analysis"]["degeneracy_groups"])
    rendered=render_research_report(run,tmp_path/"report")
    from research.report import _summary
    summary=_summary(calc)
    assert summary["blocks"]==calc["blocks"] and "ground_state_properties" in summary
    assert rendered["calculations_started"]==0


def test_large_scalar_charge_sector_has_analytic_spectrum():
    from quantum.product_sectors import solve_product_ed
    model=canonical(pair_model(2,[(0,np.eye(2))],[]))
    result=solve_product_ed(model,{"supercell_shape":[14,1,1],"eigenvalues":2,"max_memory_mb":64,
        "eigenstate_analysis":True,"charge_sectors":[{"name":"N","local_values":[0,1],"total":7}]})
    assert result["status"]=="ok" and result["sector"]["sector_dimension"]==3432
    assert result["blocks"][0]["method"]=="scalar-identity"
    np.testing.assert_allclose(result["eigenvalues"],[14,14])
    assert not result["eigenstate_analysis"]["degeneracy_groups"][0]["complete"]


def test_partial_arpack_does_not_certify_degeneracy_completeness():
    from quantum.product_sectors import solve_product_ed
    model=canonical(pair_model(2,[(0,np.diag([0.,1.]))],[]))
    result=solve_product_ed(model,{"supercell_shape":[11,1,1],"eigenvalues":3,"max_memory_mb":64,
        "eigenstate_analysis":True,"charge_sectors":[]})
    assert result["status"]=="ok" and result["blocks"][0]["method"]=="arpack-lanczos"
    assert not any(g["complete"] for g in result["eigenstate_analysis"]["degeneracy_groups"])
