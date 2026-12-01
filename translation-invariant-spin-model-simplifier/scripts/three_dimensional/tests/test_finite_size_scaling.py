"""Finite-size inference from independently sampled moment blocks."""
import copy
import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))


def settings(**changes):
    return {"form":"binder_linear_correction","nu":.9,"omega":.8,
        "scaled_axes":[0],"temperature_window":[2.22,2.38],"min_linear_size":8,
        "bootstrap_samples":400,"seed":37,**changes}


def synthetic(*,flat=False):
    rng=np.random.default_rng(56)
    sizes=[]
    for si,length in enumerate([8,12,18,26,38]):
        grid=[]
        for ti,t in enumerate(np.linspace(2.22,2.38,9)):
            x=(length/8)**(1/.9); z=(length/8)**(-.8)
            binder=.47+(.22*(t-2.3)*x if not flat else 0)+.012*z
            chains=[]
            for ci in range(3):
                block=np.column_stack([1+rng.normal(0,.015,256),3*(1-binder)+rng.normal(0,.015,256)])
                chains.append({"seed":10000*si+100*ti+ci,"means":block.tolist()})
            means=np.concatenate([c["means"] for c in chains]).mean(axis=0)
            grid.append({"temperature":float(t),"binder_cumulant":{"value":1-means[1]/(3*means[0]**2),"stderr":.001},
                "diagnostics":{"passed":True},"resampling":{"schema_version":"mc-independent-blocks/v1",
                "columns":["order_squared","order_fourth"],"normalization":"per measured site",
                "block_size_samples":100,"chains":chains}})
        sizes.append({"supercell_shape":[length,1,1],"site_count":length,"grid":grid,
            "comparison_provenance":{"model_hash":"synthetic-family-1","ensemble":"synthetic",
                "boundary":"periodic","energy_units":"specified","order_momentum":[0,0,0],
                "observable":{"id":"declared_scalar"},"binder_definition":"1-m4/(3*m2^2)",
                "independent_points":True}})
    return sizes


def test_joint_moment_bootstrap_recovers_tc_and_correlated_crossing_drift():
    from common.finite_size_scaling import analyze_finite_size
    result=analyze_finite_size(synthetic(),settings())
    assert result["status"]=="ok",result
    for fit in (result["scaling_fit"],result["crossing_drift_fit"]):
        assert fit["parameters"]["critical_temperature"]["value"]==pytest.approx(2.3,abs=.012)
        interval=fit["parameters"]["critical_temperature"]["confidence_interval"]
        assert interval[0]<2.3<interval[1]
        assert fit["degrees_of_freedom"]>0 and fit["p_value"]>.01
    covariance=np.array(result["crossing_drift_fit"]["data_covariance"])
    assert np.any(abs(covariance-np.diag(np.diag(covariance)))>1e-8)
    assert result["stability"]["passed"]
    assert result["resampling"]["unit"]=="independent within-chain blocks"


@pytest.mark.parametrize("change",["model","units","observable","aspect","seed","uncommensurate"])
def test_noncomparable_sizes_are_rejected(change):
    from common.finite_size_scaling import analyze_finite_size
    data=synthetic()
    if change in {"model","units","observable"}:
        key={"model":"model_hash","units":"energy_units","observable":"observable"}[change]
        data[-1]["comparison_provenance"][key]="different"
    if change=="aspect": data[-1]["supercell_shape"][1]=2;data[-1]["site_count"]*=2
    if change=="seed": data[-1]["grid"][0]["resampling"]["chains"][0]["seed"]=0
    if change=="uncommensurate":
        for size in data: size["comparison_provenance"]["order_momentum"]=[.3,0,0]
    with pytest.raises(ValueError): analyze_finite_size(data,settings())


def test_no_temperature_slope_cannot_identify_tc():
    from common.finite_size_scaling import analyze_finite_size
    result=analyze_finite_size(synthetic(flat=True),settings())
    assert result["status"]=="inconclusive"
    assert any("slope" in reason or "identif" in reason for reason in result["failure_reasons"])


def test_unconverged_or_insufficient_sizes_do_not_claim_a_transition():
    from common.finite_size_scaling import analyze_finite_size
    data=synthetic()
    assert analyze_finite_size(data[:3],settings())["status"]=="inconclusive"
    data[-1]["grid"][4]["diagnostics"]["passed"]=False
    result=analyze_finite_size(data,settings())
    assert result["status"]=="inconclusive"
    assert "sampling" in str(result["failure_reasons"])


def test_wrong_scaling_form_is_detected_by_residual_or_stability():
    from common.finite_size_scaling import analyze_finite_size
    data=synthetic()
    for size in data:
        for row in size["grid"]:
            correction=7*(row["temperature"]-2.3)**2*(size["supercell_shape"][0]/8)**2
            for chain in row["resampling"]["chains"]:
                for block in chain["means"]: block[1]+=correction
            means=np.concatenate([c["means"] for c in row["resampling"]["chains"]]).mean(axis=0)
            row["binder_cumulant"]["value"]=1-means[1]/(3*means[0]**2)
    result=analyze_finite_size(data,settings())
    assert result["status"]=="inconclusive"
    assert result["scaling_fit"]["p_value"]<.01


def test_explicit_exponents_windows_and_memory_required():
    from common.finite_size_scaling import analyze_finite_size
    data=synthetic()
    for key in ("nu","omega","form","temperature_window","scaled_axes"):
        request=settings();request.pop(key)
        with pytest.raises(ValueError): analyze_finite_size(data,request)
    with pytest.raises(ValueError,match="memory"):
        analyze_finite_size(data,settings(bootstrap_samples=10**10,max_memory_mb=1))


def test_classical_exports_consistent_pooled_blocks_and_independent_streams():
    from test_workflow import cubic_model
    from three_dimensional.workflow import run_three_dimensional_workflow
    result=run_three_dimensional_workflow(cubic_model(),{"task":"classical_monte_carlo",
        "supercell_shape":[2,1,1],"spin_length":1.,"temperatures":[.8,1.6],
        "sweeps":600,"burn_in":100,"seed":317})["calculation"]
    seeds=[]
    for row in result["grid"]:
        block=row["resampling"]
        assert len(block["chains"])==2
        moments=np.concatenate([c["means"] for c in block["chains"]]).mean(axis=0)
        assert row["binder_cumulant"]==pytest.approx(1-moments[1]/(3*moments[0]**2))
        seeds.extend(c["seed"] for c in block["chains"])
        assert row["uniform_susceptibility_stderr"] is not None
    assert len(set(seeds))==len(seeds)
    assert result["comparison_provenance"]["ensemble"]=="classical_sphere"


def _refresh_binder(row):
    mean=np.concatenate([c["means"] for c in row["resampling"]["chains"]]).mean(axis=0)
    row["binder_cumulant"]["value"]=1-mean[1]/(3*mean[0]**2) if mean[0]>0 else None


def test_legal_zero_moment_blocks_are_accepted_but_impossible_moments_rejected():
    from common.finite_size_scaling import analyze_finite_size
    data=synthetic()
    row=data[0]["grid"][0]
    row["resampling"]["chains"][0]["means"][0]=[0.,0.]
    _refresh_binder(row)
    assert "scaling_fit" in analyze_finite_size(data,settings())
    for size in data:
        for row in size["grid"]:
            for chain in row["resampling"]["chains"]:
                for block in chain["means"]: block[1]/=3
            _refresh_binder(row)
    with pytest.raises(ValueError,match="moment"):
        analyze_finite_size(data,settings())


def test_zero_order_has_no_binder_or_critical_temperature():
    from common.finite_size_scaling import analyze_finite_size
    data=synthetic()
    for chain in data[0]["grid"][0]["resampling"]["chains"]:
        chain["means"]=np.zeros((256,2)).tolist()
    _refresh_binder(data[0]["grid"][0])
    result=analyze_finite_size(data,settings())
    assert result["status"]=="inconclusive"


@pytest.mark.parametrize("key",["model_hash","ensemble","energy_units","observable","independent_points","diagnostics"])
def test_provenance_requires_semantic_values_and_actual_boolean_evidence(key):
    from common.finite_size_scaling import analyze_finite_size
    data=synthetic()
    for size in data:
        if key=="diagnostics":
            for row in size["grid"]: row["diagnostics"]["passed"]="false"
        else: size["comparison_provenance"][key]="false" if key=="independent_points" else None
    if key=="diagnostics":
        assert analyze_finite_size(data,settings())["status"]=="inconclusive"
    else:
        with pytest.raises(ValueError): analyze_finite_size(data,settings())


def test_legacy_classical_equilibration_failure_cannot_be_overridden():
    from common.finite_size_scaling import analyze_finite_size
    data=synthetic()
    data[0]["grid"][0]["equilibration"]={"certified":False,"failure_reasons":["independent means disagree"]}
    assert analyze_finite_size(data,settings())["status"]=="inconclusive"


def test_resource_budget_precedes_moment_array_copy(monkeypatch):
    from common import finite_size_scaling as module
    data=synthetic();original=module.np.asarray
    def guarded(value,*args,**kwargs):
        if isinstance(value,list) and len(value)>=8 and isinstance(value[0],list):
            raise AssertionError("large source array copied before budget rejection")
        return original(value,*args,**kwargs)
    monkeypatch.setattr(module.np,"asarray",guarded)
    with pytest.raises(ValueError,match="memory"):
        module.analyze_finite_size(data,settings(max_memory_mb=.01))


def test_quantum_scaling_preflight_honors_nested_memory_and_shape_family():
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"quantum/tests"))
    from test_sse_qmc import measured
    from test_retained_ed import pair_model,canonical
    from quantum.sse_driver import prepare_sse_finite_size
    model=canonical(measured(pair_model(2,[(0,np.array([[0,-.2],[-.2,0]]))],[])))
    options={"supercell_shapes":[[n,1,1] for n in [8,12,18,26]],"temperatures":[2.22,2.26,2.3,2.34,2.38],
        "observable_id":"moment","component":"z","max_memory_mb":512,"scaling":settings(max_memory_mb=.01)}
    with pytest.raises(ValueError,match="memory"): prepare_sse_finite_size(model,options)
    options["scaling"]=settings()
    options["supercell_shapes"][-1]=[26,2,1]
    with pytest.raises(ValueError,match="aspect"): prepare_sse_finite_size(model,options)


@pytest.mark.parametrize("sweeps",[2,3])
def test_short_classical_sampling_remains_explicitly_inconclusive(sweeps):
    from test_workflow import cubic_model
    from three_dimensional.workflow import run_three_dimensional_workflow
    result=run_three_dimensional_workflow(cubic_model(),{"task":"classical_monte_carlo",
        "supercell_shape":[2,1,1],"spin_length":1.,"temperatures":[.8],"sweeps":sweeps,"burn_in":0,"seed":317})
    assert "calculation" in result,result
    assert result["calculation"]["grid"][0]["diagnostics"]["passed"] is False


@pytest.mark.parametrize("bad",[[],False,"bad"])
def test_malformed_scaling_settings_fail_preflight(bad):
    from common.finite_size_scaling import sampling_scaling_preflight
    with pytest.raises(ValueError,match="scaling"):
        sampling_scaling_preflight([[8,1,1],[12,1,1]],[2.3],bad,outer_memory_mb=512,
            chains=2,samples_per_chain=1000,order_momentum=[0,0,0])


def test_classical_scaling_rejects_invalid_measurement_interval_before_sampling():
    from test_workflow import cubic_model
    from three_dimensional.workflow import run_three_dimensional_workflow
    result=run_three_dimensional_workflow(cubic_model(),{"task":"classical_finite_size",
        "supercell_shapes":[[2,1,1],[3,1,1]],"spin_length":1.,"temperatures":[.8],
        "sweeps":100,"burn_in":0,"measurement_interval":0,"scaling":settings()})
    assert result["status"]=="invalid_request"
    assert "measurement_interval" in result["blocker"]


@pytest.mark.parametrize("kind",["classical","quantum"])
def test_actual_public_multi_size_data_reach_scaling_without_false_tc(tmp_path,kind):
    from research.examples import request_for
    from research.workflow import prepare_research_task,execute_research_action
    task=kind+"_finite_size"
    options={"supercell_shapes":[[n,1,1] for n in [2,3,4,5]],
        "temperatures":[.7,.9,1.1,1.3,1.5],"burn_in":300,"sweeps":3000,"seed":211,
        "scaling":settings(nu=1.,omega=1.,min_linear_size=2,temperature_window=[.7,1.5],bootstrap_samples=200)}
    if kind=="classical":
        from test_workflow import cubic_model
        model=cubic_model(-.3);options["spin_length"]=1.
    else:
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"quantum/tests"))
        from test_sse_qmc import measured
        from test_retained_ed import pair_model
        model=measured(pair_model(2,[(0,np.array([[0,-.25],[-.25,0]]))],
            [(0,0,[1,0,0],np.diag([-.2,.2,.2,-.2]))]))
        options.update(quantum_method="sse",chains=2,observable_id="moment",component="z")
    run=tmp_path/kind
    view=prepare_research_task(request_for(model,"Compare finite sizes with an explicit scaling hypothesis.",[task]),run)
    assert view["status"]=="ready",view
    result=execute_research_action(run,{"action_id":"sizes","type":"calculate","task":task,
        "reason":"Measure and assess the complete model.","settings":options},wait=True)
    assert result["scientific_status"]=="inconclusive",result
    calc=result["calculation"]
    assert "scaling_fit" in calc["scaling"],calc["scaling"]
    assert calc["scaling"]["failure_reasons"]
    seeds=[]
    for size in calc["sizes"]:
        assert size["comparison_provenance"]["independent_points"] is True
        for row in size["grid"]:
            assert row["diagnostics"]["passed"] is True,row["diagnostics"]
            seeds.extend(c["seed"] for c in row["resampling"]["chains"])
    assert len(seeds)==len(set(seeds))
