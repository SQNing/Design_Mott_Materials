"""Actual SSE sampling, with independent finite-temperature matrix references."""
import sys
from pathlib import Path

import numpy as np
import pytest

from test_retained_ed import pair_model, canonical, encoded, dense_reference


def measured(raw, matrix=None):
    matrix = np.diag([.5, -.5]) if matrix is None else matrix
    raw["physical_observables"] = {"schema_version": "local-observables/v1", "operators": [
        {"observable_id": "moment", "site": i, "basis_ref": "basis:retained_local",
         "components": ["z"], "units": "mu_B", "coordinate_frame": "global_cartesian",
         "matrices": [encoded(matrix)]} for i in range(len(raw["structure"]["positions"]))]}
    return raw


def qmc_request(**kwargs):
    return {"supercell_shape": [2,1,1], "temperatures": [.7], "quantum_method": "sse",
            "observable_id": "moment", "component": "z", "burn_in": 300,
            "sweeps": 3000, "chains": 3, "seed": 71, **kwargs}


def test_compiler_gauge_offset_and_periodic_multiplicity():
    from quantum.sse_driver import compile_sse
    h = np.diag([.3,-.2,-.4,.1]); h[1,2] = h[2,1] = .37
    raw = measured(pair_model(2, [(0,.17*np.eye(2))], [(0,0,[1,0,0],h)]))
    p = compile_sse(canonical(raw), qmc_request())
    full = dense_reference(2,[2,1,1],1,[(0,.17*np.eye(2))],[(0,0,[1,0,0],h)])
    rebuilt = p["constant_offset"]*np.eye(4)
    for k in p["kernels"]:
        matrix = k["matrix"]
        if k["sites"] == [1,0]:
            matrix = matrix.reshape(2,2,2,2).transpose(1,0,3,2).reshape(4,4)
        rebuilt -= matrix
    gauge = np.diag(np.kron([1,p["gauge"][0]], [1,p["gauge"][1]]))
    assert np.allclose(rebuilt, gauge @ full @ gauge)
    assert p["expansion_tail_bound"] <= 1e-12
    assert p["site_count"] == 2


@pytest.mark.parametrize("case,reason", [("triangle","sign problem"), ("complex","complex"),
    ("weak_pair_flip","offdiagonal"), ("longitudinal_tfim","longitudinal"), ("offdiag_observable","diagonal")])
def test_compiler_rejects_unsupported_complete_terms(case,reason):
    from quantum.sse_driver import compile_sse
    h = np.diag([.25,-.25,-.25,.25]); h[1,2] = h[2,1] = .5
    onsite = np.zeros((2,2)); shape = [3,1,1] if case == "triangle" else [4,1,1]
    observable = None
    if case == "complex": h = h.astype(complex); h[1,2] += .1j; h[2,1] -= .1j
    if case == "weak_pair_flip": h[0,3] = h[3,0] = 1e-15
    if case == "longitudinal_tfim":
        h = np.diag(np.diag(h)); onsite = np.array([[.1,-.2],[-.2,-.1]])
    if case == "offdiag_observable": observable = np.array([[0,1],[1,0]])
    raw = measured(pair_model(2,[(0,onsite)],[(0,0,[1,0,0],h)]),observable)
    with pytest.raises(ValueError,match=reason): compile_sse(canonical(raw),qmc_request(supercell_shape=shape))


def test_sse_memory_and_sampling_preflight():
    from quantum.sse_driver import compile_sse
    raw = measured(pair_model(2,[(0,np.diag([-.1,.1]))],[]))
    with pytest.raises(ValueError,match="memory"):
        compile_sse(canonical(raw),qmc_request(sweeps=10**10,max_memory_mb=1))
    with pytest.raises(ValueError,match="chains"):
        compile_sse(canonical(raw),qmc_request(chains=1))


def thermal_reference(h,beta,local_diagonal):
    energy,vectors=np.linalg.eigh(h)
    probabilities=np.exp(-beta*(energy-energy.min())); probabilities/=probabilities.sum()
    diagonal_density=(abs(vectors)**2)@probabilities
    moment=local_diagonal.sum(axis=1)
    transformed=vectors.conj().T @ np.diag(moment) @ vectors
    kubo=0.
    for a,ea in enumerate(energy):
        for b,eb in enumerate(energy):
            prefactor=beta*probabilities[a] if abs(eb-ea)<1e-12 else (probabilities[a]-probabilities[b])/(eb-ea)
            kubo+=prefactor*abs(transformed[a,b])**2
    n=local_diagonal.shape[1]
    mean=diagonal_density@moment
    return {"energy_per_site":probabilities@energy/n,
        "heat_capacity_per_site":beta**2*(probabilities@energy**2-(probabilities@energy)**2)/n,
        "moment_per_measured_site":mean/n,
        "uniform_susceptibility_per_site":(kubo-beta*mean**2)/n,
        "correlation":diagonal_density@(local_diagonal[:,0]*local_diagonal[:,1])}


@pytest.mark.parametrize("kind",["xxz_field","tfim","ferromagnet"])
def test_actual_independent_chains_match_all_thermal_ed_estimators(kind):
    import itertools
    from quantum.sse_driver import solve_sse
    n=4 if kind=="xxz_field" else 3
    beta=1.3
    h=np.diag([.23,-.23,-.23,.23]); h[1,2]=h[2,1]=.31
    onsite=np.diag([-.19,.19])
    if kind=="tfim": h=np.diag([-.21,.21,.21,-.21]); onsite=np.array([[0,.27],[.27,0]])
    if kind=="ferromagnet": h=-h; onsite=np.zeros((2,2))
    raw=measured(pair_model(2,[(0,onsite)],[(0,0,[1,0,0],h)]))
    full=dense_reference(2,[n,1,1],1,[(0,onsite)],[(0,0,[1,0,0],h)])
    local=.5-np.array(list(itertools.product(range(2),repeat=n)))
    expected=thermal_reference(full,beta,local)
    result=solve_sse(canonical(raw),qmc_request(supercell_shape=[n,1,1],temperatures=[1/beta],
        correlation_pairs=[[0,1]],burn_in=600,sweeps=6000,chains=4,seed=92))
    row=result["grid"][0]
    for name,value in expected.items():
        observed=row["correlations"][0] if name=="correlation" else row[name]
        assert observed["stderr"] is not None and observed["stderr"]>0,(name,row)
        assert abs(observed["value"]-value)<max(.012,6*observed["stderr"]),(name,value,observed)
    assert row["diagnostics"]["passed"],row["diagnostics"]
    assert len(row["resampling"]["chains"])==4
    assert all(c["trace_verified"] and c["offdiagonal_visits"]>0 for c in row["chains"])


def test_sampling_diagnostics_detect_frozen_and_disagreeing_chains():
    from common.mc_statistics import independent_blocks
    blocks,diag=independent_blocks([np.ones((1000,1)),np.ones((1000,1))])
    assert not diag["passed"]
    assert independent_blocks([np.ones((1000,1)),np.ones((1000,1))],constant_columns=[0])[1]["passed"]
    rng=np.random.default_rng(87)
    assert not independent_blocks([rng.normal(size=(1000,1)),rng.normal(1,size=(1000,1))])[1]["passed"]
    assert not independent_blocks([rng.normal(size=(12,1)),rng.normal(size=(12,1))])[1]["passed"]


def test_each_independent_chain_and_split_must_mix():
    from common.mc_statistics import independent_blocks
    rng=np.random.default_rng(20261201)
    for frozen in (np.zeros((4000,1)),np.concatenate([np.zeros((2000,1)),rng.normal(size=(2000,1))])):
        chains=[frozen,*[rng.normal(size=(4000,1)) for _ in range(3)]]
        assert not independent_blocks(chains)[1]["passed"]


def test_analytic_nonbinary_constants_have_no_false_autocorrelation():
    from common.mc_statistics import independent_blocks,autocorrelation_time
    for value in (.1,.3,1.1):
        chain=np.full((4000,1),value)
        assert autocorrelation_time(chain[:,0])==.5
        assert independent_blocks([chain,chain],constant_columns=[0])[1]["passed"]


def test_connected_response_is_invariant_under_large_observable_identity_offset():
    from quantum.sse_driver import solve_sse
    settings=qmc_request(supercell_shape=[1,1,1],sweeps=4000,chains=2,seed=913,temperatures=[1.])
    results=[]
    for offset in (0.,1e8,1e10):
        raw=measured(pair_model(2,[(0,np.zeros((2,2)))],[]),np.diag([offset+1,offset-1]))
        results.append(solve_sse(canonical(raw),settings)["grid"][0])
    for result in results[1:]:
        assert result["uniform_susceptibility_per_site"]==results[0]["uniform_susceptibility_per_site"]


def test_scalar_energy_shift_preserves_samples_and_observables():
    from quantum.sse_driver import solve_sse
    request=qmc_request(supercell_shape=[1,1,1],sweeps=1000,burn_in=100,chains=2)
    raw=measured(pair_model(2,[(0,np.array([[0,-.3],[-.3,0]]))],[]))
    left=solve_sse(canonical(raw),request)
    shifted=measured(pair_model(2,[(0,np.array([[2,-.3],[-.3,2]]))],[]))
    right=solve_sse(canonical(shifted),request)
    a,b=left["grid"][0],right["grid"][0]
    assert b["energy_per_site"]["value"]-a["energy_per_site"]["value"]==pytest.approx(2)
    assert a["uniform_susceptibility_per_site"]==b["uniform_susceptibility_per_site"]


def test_public_sse_workflow_and_sign_gate(tmp_path):
    from research.examples import request_for
    from research.workflow import prepare_research_task,execute_research_action
    raw=measured(pair_model(2,[(0,np.array([[0,-.4],[-.4,0]]))],[]))
    run=tmp_path/"sse"
    view=prepare_research_task(request_for(raw,"Finite-temperature sampling.",["quantum_thermodynamics"]),run)
    assert view["status"]=="ready",view
    result=execute_research_action(run,{"action_id":"sse","type":"calculate","task":"quantum_thermodynamics",
        "reason":"Measure supplied physical moment.","settings":qmc_request(supercell_shape=[1,1,1],
            chains=2,sweeps=3000)},wait=True)
    assert result["scientific_status"]=="usable_within_scope",result
    assert result["calculation"]["method"]=="quantum-sse-ising_cluster"
    assert result["calculation"]["grid"][0]["uniform_susceptibility_per_site"]["stderr"]>0


def test_sse_has_no_ed_dimension_cap():
    from research.adapters import capability_for
    raw=measured(pair_model(2,[],[(0,0,[1,0,0],np.diag([-.1,.1,.1,-.1]))]))
    cap=capability_for(canonical(raw),"quantum_thermodynamics",qmc_request(supercell_shape=[64,1,1]))
    assert cap["status"]=="supported",cap
    assert cap["solver_id"]=="quantum-sse-python"


def test_ordinary_spin_public_sse_multiple_temperatures(tmp_path):
    from helpers import chain_model
    from research.examples import request_for
    from research.workflow import prepare_research_task,execute_research_action
    run=tmp_path/"spin_sse"
    view=prepare_research_task(request_for(chain_model(.5),"Thermal spin chain.",["quantum_thermodynamics"]),run)
    assert view["status"]=="ready",view
    settings={"quantum_method":"sse","spin":.5,"supercell_shape":[2,1,1],
        "temperatures":[.6,1.4],"burn_in":300,"sweeps":4000,"chains":3,"seed":17}
    result=execute_research_action(run,{"action_id":"sse","type":"calculate","task":"quantum_thermodynamics",
        "reason":"Explicit spin one-half.","settings":settings},wait=True)
    assert result["scientific_status"]=="usable_within_scope",result
    calc=result["calculation"]
    assert calc["physical_definition"]["units"]=="hbar"
    for row in calc["grid"]:
        beta=1/row["temperature"]
        weights=np.exp(-beta*np.array([-.75,.25,.25,.25]));weights/=weights.sum()
        exact=weights@np.array([-.75,.25,.25,.25])/2
        assert abs(row["energy_per_site"]["value"]-exact)<6*row["energy_per_site"]["stderr"]


def test_ordinary_spin_global_frame_is_preserved():
    from helpers import spin_bond_model
    from common.canonical_hamiltonian import compile_canonical_hamiltonian
    from quantum.sse_driver import compile_sse
    raw=spin_bond_model(np.eye(3),[[0,0,0],[.3,0,0]],[(0,1,[0,0,0],np.diag([.7,.7,1.1]))])
    raw["term_attachments"]["bond_terms"][0]["coordinate_convention"]="local_frames"
    raw["lattice_structure"]["local_frames"]=[{"site_ref":"site:1","rotation_matrix":np.diag([-1,-1,1]).tolist()}]
    p=compile_sse(compile_canonical_hamiltonian(raw),{"spin":.5,"supercell_shape":[1,1,1],"temperatures":[1.]})
    assert p["gauge"]==[1,1]
    reconstructed=p["constant_offset"]*np.eye(4)-p["kernels"][0]["matrix"]
    expected=np.diag([.275,-.275,-.275,.275]); expected[1,2]=expected[2,1]=-.35
    assert np.allclose(reconstructed,expected)


def test_large_hilbert_actual_sampling_and_short_run_inconclusive():
    from quantum.sse_driver import solve_sse
    raw=measured(pair_model(2,[(0,np.array([[0,-.2],[-.2,0]]))],
        [(0,0,[1,0,0],np.diag([-.1,.1,.1,-.1]))]))
    result=solve_sse(canonical(raw),qmc_request(supercell_shape=[32,1,1],burn_in=4,sweeps=12,chains=2))
    assert result["status"]=="inconclusive"
    assert all(c["trace_verified"] for c in result["grid"][0]["chains"])
    assert result["site_count"]==32

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def test_directed_loop_heatbath_satisfies_local_detailed_balance():
    from quantum.sse_qmc import vertex_weights, directed_loop_table
    matrix = np.diag([.27, .83, 1.03, .47])
    matrix[1,2] = matrix[2,1] = .4
    weights = vertex_weights(matrix, 2)
    probabilities = directed_loop_table(matrix, 2)
    for code in range(16):
        if weights[code] == 0:
            continue
        for entrance in range(4):
            assert probabilities[code, entrance].sum() == pytest.approx(1.)
            for leave in range(4):
                target = code ^ (1 << entrance) ^ (1 << leave)
                assert weights[code]*probabilities[code, entrance, leave] == pytest.approx(
                    weights[target]*probabilities[target, leave, entrance], abs=1e-14)


def test_sse_heisenberg_dimer_energy_and_kubo_moments_against_thermal_ed():
    from quantum.sse_qmc import sample_sse_chain
    # H=Sz Sz + (S+S-+S-S+)/2; a local sign gauge makes -H offdiagonal positive.
    h = np.diag([.25,-.25,-.25,.25])
    h[1,2] = h[2,1] = -.5
    shift = .75
    kernel = shift*np.eye(4)-h
    plan = {"site_count": 2, "kernels": [{"sites": [0,1], "matrix": kernel}],
            "constant_offset": shift, "algorithm": "directed_loop", "string_length": 32,
            "loop_updates": 2, "moment_offsets": np.zeros(2), "moment_slopes": np.full(2,.5)}
    beta = 1.7
    samples, _ = sample_sse_chain(plan, beta, burn_in=500, sweeps=10000, interval=1, seed=31)
    n = samples[:,0]
    energy = shift - n.mean()/beta
    values, states = np.linalg.eigh(h)
    probabilities = np.exp(-beta*(values-values[0])); probabilities /= probabilities.sum()
    expected = probabilities@values
    assert energy == pytest.approx(expected, abs=.015)
    # Total magnetization commutes here; the SSE Kubo integral equals beta<M²>.
    assert np.mean(samples[:,6]) == pytest.approx(beta*np.mean(samples[:,3]), abs=1e-12)


def test_sse_transverse_single_site_matches_exact_quantum_thermal_energy():
    from quantum.sse_qmc import sample_sse_chain
    field, beta = .71, 1.3
    kernel = field*np.ones((2,2))
    plan = {"site_count": 1, "kernels": [{"sites": [0], "matrix": kernel}],
            "constant_offset": field, "algorithm": "ising_cluster", "string_length": 32,
            "loop_updates": 1, "moment_offsets": np.zeros(1), "moment_slopes": np.ones(1)}
    samples, diagnostics = sample_sse_chain(plan, beta, burn_in=500, sweeps=12000, interval=1, seed=51)
    assert field-samples[:,0].mean()/beta == pytest.approx(-field*np.tanh(beta*field), abs=.015)
    # Longitudinal Z does not commute with transverse H: use Kubo, not beta<Z²>.
    assert samples[:,6].mean() == pytest.approx(np.tanh(beta*field)/field, abs=.025)
    assert samples[:,6].mean() < beta*.9
    assert diagnostics["offdiagonal_visits"] > 0
