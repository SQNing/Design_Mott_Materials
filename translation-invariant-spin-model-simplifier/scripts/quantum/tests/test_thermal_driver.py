"""Generic finite-temperature model routing and public research entrypoint."""
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_retained_ed import pair_model,canonical,dense_reference
from test_thermal_trace import complex_matrix,dense_reference as thermal_reference
from helpers import chain_model
from common.canonical_hamiltonian import compile_canonical_hamiltonian
from quantum.thermal_driver import prepare_thermal,solve_generic_thermodynamics


def test_arbitrary_complex_qutrit_model_full_trace():
    rng=np.random.default_rng(7); pair=rng.normal(size=(9,9))+1j*rng.normal(size=(9,9))
    pair=.1*(pair+pair.conj().T); onsite=complex_matrix()
    onsites=[(0,onsite)]; bonds=[(0,0,[1,0,0],pair)]
    result=solve_generic_thermodynamics(canonical(pair_model(3,onsites,bonds)),
        {"supercell_shape":[3,1,1],"temperatures":[.3,2.],"quantum_method":"auto"})
    assert result["method"]=="exact" and result["method_selection"]["sse_eligible"] is False
    full=dense_reference(3,[3,1,1],1,onsites,bonds)
    for row in result["grid"]:
        ref=thermal_reference(full,1/row["temperature"])
        assert row["energy_per_site"]["value"]==pytest.approx(ref["energy"]/3,abs=1e-11)
        assert row["heat_capacity_per_site"]["value"]==pytest.approx(ref["heat_capacity"]/3,abs=1e-11)


def test_sign_problem_auto_falls_back_without_dropping_interactions():
    result=solve_generic_thermodynamics(compile_canonical_hamiltonian(chain_model()),
        {"supercell_shape":[3,1,1],"spin":.5,"temperatures":[1.],"thermal_exact_threshold":1,
         "random_samples":128,"krylov_steps":8,"basis_samples":50,"seed":9})
    assert result["method"]=="tpq" and result["status"]=="ok"
    assert result["method_selection"]["sse_eligible"] is False
    assert "gauge" in result["method_selection"]["sse_rejection"].lower() or "sign" in result["method_selection"]["sse_rejection"].lower()
    assert result["grid"][0]["basis_samples"]["distribution"]=="tpq_estimated_gibbs_diagonal"


def test_auto_can_choose_verified_sse_before_hilbert_vector_allocation():
    plan=prepare_thermal(compile_canonical_hamiltonian(chain_model()),
        {"supercell_shape":[100,1,1],"spin":.5,"temperatures":[1.],"max_memory_mb":64,
         "sse_settings":{"sweeps":40,"burn_in":10}})
    assert plan["method"]=="sse" and plan["selection"]["sse_eligible"]


def test_auto_does_not_bypass_explicit_dimension_limit_with_sse():
    with pytest.raises(ValueError,match="max_dimension"):
        prepare_thermal(compile_canonical_hamiltonian(chain_model()),
            {"supercell_shape":[2,1,1],"spin":.5,"temperatures":[1.],"max_dimension":1})


def test_large_sse_hilbert_metadata_remains_json_serializable():
    import json
    model=canonical(pair_model(2,[(0,np.zeros((2,2)))],[]))
    plan=prepare_thermal(model,{"supercell_shape":[15000,1,1],"temperatures":[1.],
        "max_memory_mb":256,"sse_settings":{"burn_in":0,"sweeps":4}})
    assert plan["method"]=="sse"
    assert plan["selection"]["dimension"] is None
    assert plan["selection"]["hilbert_dimension"]["expression"]=="2**15000"
    json.dumps(plan["selection"],allow_nan=False)


@pytest.mark.parametrize("key,value",[("sz_total",0),("charge_sectors",[]),("boundary","open"),
    ("unsupported_option",True),("sse_settings",{"observable_id":"unmeasured"}),("backend","dmrg")])
def test_unimplemented_settings_fail_closed(key,value):
    with pytest.raises(ValueError):
        prepare_thermal(canonical(pair_model(3,[(0,complex_matrix())],[])),
            {"supercell_shape":[1,1,1],"temperatures":[1.],key:value})


def test_thermal_physical_operators_keep_units_and_noncommuting_products():
    from test_physical_observables import attach
    raw,operators=attach(pair_model(3,[(0,complex_matrix())],[]))
    result=solve_generic_thermodynamics(canonical(raw),{"supercell_shape":[1,1,1],"temperatures":[.6],
        "quantum_method":"exact","observables":["physical_observables","physical_correlations"]})
    row=result["grid"][0]; physical=row["physical_observables"]["operators"][0]
    assert physical["units"]=="mu_B"
    for a in range(3):
        ref=thermal_reference(complex_matrix(),1/.6,operators[a])["observable"]
        assert physical["expectations"][0][a]==pytest.approx(ref,abs=1e-11)


def test_public_research_route_retained_thermal_and_report(tmp_path):
    from research.examples import request_for
    from research.workflow import prepare_research_task,execute_research_action
    from research.report import render_research_report
    model=pair_model(3,[(0,complex_matrix())],[])
    run=tmp_path/"research"
    prepare_research_task(request_for(model,"Compute the supplied multiplet Gibbs ensemble.",["quantum_thermodynamics"]),run)
    result=execute_research_action(run,{"action_id":"thermal","type":"calculate","task":"quantum_thermodynamics",
        "reason":"Use complete complex local operators.","settings":{"supercell_shape":[1,1,1],
        "temperatures":[1.],"quantum_method":"exact","basis_samples":10}},wait=True)
    assert result["execution_status"]=="succeeded",result
    assert result["scientific_status"]=="usable_within_scope",result
    assert result["calculation"]["method"]=="exact"
    report=render_research_report(run,tmp_path/"report")
    assert report["calculations_started"]==0


def test_three_dimensional_entrypoint_uses_general_thermal_method():
    from three_dimensional.workflow import run_three_dimensional_workflow
    result=run_three_dimensional_workflow(chain_model(),{"task":"quantum_thermodynamics",
        "supercell_shape":[4,1,1],"spin":.5,"temperatures":[1.],"quantum_method":"exact"})
    assert result["status"]=="ok",result
    assert result["calculation"]["method"]=="exact"


def test_explicit_legacy_ftlm_public_capability_remains_connected():
    from research.adapters import capability_for
    result=capability_for(compile_canonical_hamiltonian(chain_model()),"quantum_thermodynamics",
        {"spin":.5,"supercell_shape":[4,1,1],"temperatures":[1.],"method":"ftlm","samples":4})
    assert result["status"]=="supported",result
    assert result["solver_id"]=="periodic-spin-python"


def test_thermal_route_keeps_explicit_symmetry_repair_provenance():
    from three_dimensional.examples import cubic_input
    from three_dimensional.workflow import run_three_dimensional_workflow
    model=cubic_input(1.,{})["model"]
    model["term_attachments"]["bond_terms"][0]["payload"]["matrix"]=(.7*np.eye(3)).tolist()
    result=run_three_dimensional_workflow(model,{"task":"quantum_thermodynamics","supercell_shape":[2,2,2],
        "spin":.5,"temperatures":[1.],"quantum_method":"exact","symmetry_repair":True})
    assert result["status"]=="ok",result
    assert result["symmetry_repair_report"]["status"]=="repaired"
    assert any(w["code"]=="hamiltonian-symmetry-repaired" for w in result["warnings"])


def test_actual_wannier_export_reaches_gibbs_ensemble(tmp_path,monkeypatch):
    import os,json,importlib.util
    from research.examples import request_for
    from research.workflow import prepare_research_task,execute_research_action
    from research.contracts import restore_complex
    upstream=Path(os.environ.get("DFT2MODEL_ROOT",Path(__file__).resolve().parents[4].parent/"dft2model"))
    example_path=upstream/"examples/square_hubbard/run.py"
    if not example_path.is_file():
        pytest.skip("dft2model checkout unavailable")
    monkeypatch.syspath_prepend(str(upstream/"src"))
    from dft2mott_model import pipeline
    from dft2mott_model.wannier import build_problem_from_wannier
    config=json.loads((example_path.parent/"config.json").read_text())
    moments=[np.array([[0.,-1.],[-1.,0.]]),np.array([[0.,1j],[-1j,0.]]),np.diag([-1.,1.])]
    config["moment_onebody"]=[{"real":m.real.tolist(),"imag":m.imag.tolist()} for m in moments]
    problem,bonds=build_problem_from_wannier(example_path.parent/"inputs/wannier90_hr.dat",config)
    computed=pipeline.run(problem,bonds)
    spec=importlib.util.spec_from_file_location("thermal_upstream_export",example_path)
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    path,_=module.export_effective_model(computed,bonds,config,tmp_path/"export")
    request=request_for({},"Compute finite-temperature moments of the actual hr-derived model.",["quantum_thermodynamics"])
    request.pop("model"); request["source"]={"kind":"model_file","path":str(path)}
    run=tmp_path/"handoff"; assert prepare_research_task(request,run)["status"]=="ready"
    result=execute_research_action(run,{"action_id":"thermal","type":"calculate","task":"quantum_thermodynamics",
        "reason":"Validate the complete Wannier-to-model-to-thermal route.","settings":{"supercell_shape":[2,2,1],
        "temperatures":[.1,2.],"quantum_method":"exact","observables":["physical_observables","physical_correlations"]}},wait=True)
    assert result["scientific_status"]=="usable_within_scope",result
    for row in result["calculation"]["grid"]:
        physical=row["physical_observables"]["operators"][0]
        assert physical["units"]=="mu_B"
        np.testing.assert_allclose(physical["expectations"],0.,atol=1e-9)
        correlations=np.asarray(restore_complex(physical["correlations"]["tensor"]))
        np.testing.assert_allclose(np.einsum("iaia->i",correlations),3.,atol=1e-9)
