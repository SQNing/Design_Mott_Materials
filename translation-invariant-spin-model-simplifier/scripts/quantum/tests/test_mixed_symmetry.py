"""General local mixing must preserve full physics and selected-space closure."""
import sys
from pathlib import Path
import numpy as np
import pytest
from scipy.linalg import expm
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from test_retained_ed import pair_model,canonical,dense_reference,run_ed
from test_product_sectors import exchange


def aklt_rotated():
    plus=np.array([[0,np.sqrt(2),0],[0,0,np.sqrt(2)],[0,0,0]],complex)
    spin=[(plus+plus.T)/2,(plus-plus.T)/(2j),np.diag([1,0,-1])]
    dot=sum(np.kron(s,s) for s in spin)
    pair=dot+dot@dot/3+2*np.eye(9)/3
    w=expm(1j*(.43*spin[0]+.27*spin[2]+.19*spin[2]@spin[2]))
    ww=np.kron(w,w)
    generators=[{"name":"r","local_unitary":(w@expm(-2j*np.pi*spin[2]/3)@w.conj().T).tolist()},
                {"name":"s","local_unitary":(w@expm(-1j*np.pi*spin[0])@w.conj().T).tolist()}]
    return ww@pair@ww.conj().T,generators


def test_mixed_nonabelian_rows_recover_rotated_aklt_full_spectrum():
    from quantum.product_sectors import solve_product_ed
    pair,generators=aklt_rotated()
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],pair)]))
    result=solve_product_ed(model,{"supercell_shape":[4,1,1],"eigenvalues":"all",
        "symmetry_sector":{"generators":generators},"eigenstate_analysis":True})
    expected=np.linalg.eigvalsh(dense_reference(3,[4,1,1],1,[],[(0,0,[1,0,0],pair)]))
    np.testing.assert_allclose(result["eigenvalues"],expected,atol=2e-11)
    assert result["symmetry_group"]["order"]==6
    assert any(b["label"]["irrep_dimension"]==2 and "row" in b["label"] for b in result["blocks"])
    assert abs(result["eigenvalues"][0])<1e-11
    assert result["spectrum_complete"]


def test_uniform_mixing_with_charge_degeneracy_and_character_selection():
    from quantum.product_sectors import solve_product_ed
    u=np.eye(3);u[:2,:2]=np.array([[1,1],[1,-1]])/np.sqrt(2)
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],exchange(3))]))
    result=solve_product_ed(model,{"supercell_shape":[3,1,1],"eigenvalues":"all",
        "charge_sectors":[{"name":"N","local_values":[0,0,1],"total":1}],
        "symmetry_sector":{"generators":[{"name":"u","local_unitary":u.tolist()}],"characters":{"u":1}}})
    states=np.indices((3,)*3).reshape(3,-1).T;keep=np.flatnonzero((states==2).sum(axis=1)==1)
    g=np.kron(np.kron(u,u),u)[np.ix_(keep,keep)]
    values,vectors=np.linalg.eigh(g);q=vectors[:,values>.5]
    h=dense_reference(3,[3,1,1],1,[],[(0,0,[1,0,0],exchange(3))])[np.ix_(keep,keep)]
    np.testing.assert_allclose(result["eigenvalues"],np.linalg.eigvalsh(q.conj().T@h@q),atol=1e-11)


def test_site_dependent_mixing_with_site_permutation():
    from quantum.mixed_symmetry import mixed_blocks
    states=np.indices((2,)*2).reshape(2,-1).T
    u=expm(1j*.3*np.array([[0,1],[1,0]]))
    spec={"generators":[{"name":"swap_rotated","sites":[1,0],
        "local_unitaries":[u.tolist(),u.conj().T.tolist()]}]}
    blocks,metadata,certificates=mixed_blocks([],states,np.arange(4),2,spec,memory_mb=32)
    assert metadata["order"]==2 and sum(q.shape[1] for _,q in blocks)==4
    assert certificates[0]["status"]=="conserved"


def test_mixing_cannot_project_away_charge_leakage():
    from quantum.product_sectors import solve_product_ed
    model=canonical(pair_model(2,[],[(0,0,[1,0,0],exchange(2))]))
    with pytest.raises(ValueError,match="preserve.*charge|selected.*basis"):
        solve_product_ed(model,{"supercell_shape":[2,1,1],
            "charge_sectors":[{"name":"N","local_values":[0,1],"total":1}],
            "symmetry_sector":{"generators":[{"name":"u","local_unitary":(np.array([[1,1],[1,-1]])/np.sqrt(2)).tolist()}]}})


def test_small_leakage_amplitude_cannot_be_hidden_by_squared_unitarity_defect():
    from quantum.product_sectors import solve_product_ed
    angle=2e-5
    u=np.array([[np.cos(angle),np.sin(angle)],[np.sin(angle),-np.cos(angle)]])
    model=canonical(pair_model(2,[(0,np.eye(2))],[]))
    with pytest.raises(ValueError,match="preserve.*charge|selected.*basis|leakage"):
        solve_product_ed(model,{"supercell_shape":[1,1,1],
            "charge_sectors":[{"name":"N","local_values":[0,1],"total":0}],
            "symmetry_sector":{"generators":[{"name":"u","local_unitary":u.tolist()}],"characters":{"u":1}}})


def test_mixing_requires_unitarity_and_full_hamiltonian_symmetry():
    from quantum.product_sectors import solve_product_ed
    model=canonical(pair_model(2,[(0,1e10*np.eye(2)+np.diag([0.,1.]))],[]))
    for u,message in (([[1,1],[0,1]],"unitary"),(np.array([[1,1],[1,-1]])/np.sqrt(2),"commute")):
        with pytest.raises(ValueError,match=message):
            solve_product_ed(model,{"supercell_shape":[1,1,1],"symmetry_sector":{"generators":[{"name":"u","local_unitary":np.asarray(u).tolist()}]}})


def test_mixed_projectors_check_memory_and_user_group_limit():
    from quantum.mixed_symmetry import mixed_blocks
    states=np.indices((2,)*3).reshape(3,-1).T
    u=expm(1j*np.pi/3*np.array([[0,1],[1,0]]))
    spec={"generators":[{"name":"u","local_unitary":u.tolist()}],"max_group_order":2}
    with pytest.raises(ValueError,match="larger than"):
        mixed_blocks([],states,np.arange(8),2,spec,memory_mb=32)
    with pytest.raises(ValueError,match="max_memory_mb"):
        mixed_blocks([],states,np.arange(8),2,spec,memory_mb=.001)


def test_outside_amplitude_matches_independent_full_tensor_action():
    from quantum.mixed_symmetry import _outside_amplitude
    rng=np.random.default_rng(91)
    matrices=[np.linalg.qr(rng.normal(size=(3,3))+1j*rng.normal(size=(3,3)))[0] for _ in range(3)]
    all_states=np.indices((3,)*3).reshape(3,-1).T
    keep=np.flatnonzero(all_states.sum(axis=1)==2)
    permutation=[2,0,1]
    tensor=np.kron(np.kron(matrices[0],matrices[1]),matrices[2])
    moved=tensor.reshape((3,)*6).transpose(tuple(np.argsort(permutation))+(3,4,5)).reshape(27,27)
    outside=np.setdiff1d(np.arange(27),keep)
    expected=np.linalg.norm(moved[np.ix_(outside,keep)])
    measured=_outside_amplitude(all_states[keep],('g',np.asarray(permutation),np.asarray(matrices)))
    assert measured==pytest.approx(expected,abs=1e-13)


@pytest.mark.parametrize('angle',[2*np.pi/10**10,8e-15])
def test_resolvable_small_group_phase_is_not_collapsed_to_identity(angle):
    from quantum.product_sectors import solve_product_ed
    x=np.array([[0,1],[1,0]])
    u=np.cos(angle)*np.eye(2)+1j*np.sin(angle)*x
    model=canonical(pair_model(2,[(0,x)],[]))
    with pytest.raises(ValueError,match="larger than|unresolved|precision"):
        solve_product_ed(model,{"supercell_shape":[1,1,1],"eigenvalues":"all",
            "symmetry_sector":{"generators":[{"name":"r","local_unitary":u.tolist()}],
                "characters":{"r":1},"max_group_order":2}})


def test_public_mixed_symmetry_route(tmp_path):
    pair,generators=aklt_rotated()
    result,_=run_ed(tmp_path,pair_model(3,[],[(0,0,[1,0,0],pair)]),
        supercell_shape=[3,1,1],eigenvalues="all",symmetry_sector={"generators":generators})
    assert result["scientific_status"]=="usable_within_scope",result
    assert result["calculation"]["symmetry_group"]["order"]==6


def test_ordinary_spin_mixed_character_uses_general_route():
    from helpers import chain_model
    from three_dimensional.workflow import run_three_dimensional_workflow
    result=run_three_dimensional_workflow(chain_model(),{"task":"quantum_low_energy",
        "spin":.5,"supercell_shape":[4,1,1],"eigenvalues":"all",
        "symmetry_sector":{"generators":[{"name":"h","local_unitary":
            (np.array([[1,1],[1,-1]])/np.sqrt(2)).tolist()}],"characters":{"h":1}}})
    assert result["status"]=="ok",result
    assert result["calculation"]["method"]=="spin-product-charge-irrep-ed"
    assert result["calculation"]["spectrum_complete"]
