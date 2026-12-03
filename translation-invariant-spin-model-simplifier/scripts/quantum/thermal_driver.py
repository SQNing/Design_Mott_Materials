"""Complete-model finite-temperature routing, including sign-problem alternatives."""
import math
import numpy as np
from quantum.retained_operators import compile_retained_operators,integer,positive,retained_layout
from quantum.thermal_hamiltonian import ThermalHamiltonian,local_hamiltonian
from quantum.thermal_trace import thermal_options,thermal_workspace,thermal_trace
from quantum.thermal_mps import MPS_SETTINGS

_GENERIC={"temperatures","betas","thermal_method","max_memory_mb","max_dimension",
    "random_samples","krylov_steps","krylov_tolerance","thermal_exact_threshold",
    "basis_samples","return_probabilities","seed"}
_SETTINGS=_GENERIC|MPS_SETTINGS|{"supercell_shape","boundary","backend","quantum_method","method","spin",
    "task","symmetry_repair","observables","observable_momenta","observable_components",
    "sse_settings","symmetry_sector"}


def uses_generic_thermal(request,*,retained=False):
    """New default; preserve explicit legacy FTLM/TPQ integration requests."""
    if retained or set(request)&MPS_SETTINGS or any(k in request for k in ("quantum_method","thermal_method","basis_samples",
            "return_probabilities","random_samples","krylov_steps","thermal_exact_threshold",
            "charge_sectors","conserved_charges","symmetry_sector","sse_settings")):
        return True
    if request.get("method") in {"ftlm","tpq","both"}:
        return False
    legacy={"samples","lanczos_steps","fields","staggered_momentum","bootstrap_samples",
            "tpq_slice_beta","sz_sectors","beta_grid_size"}
    return not bool(legacy & set(request))


def _bounded_power(base,exponent,ceiling):
    """Exact when affordable, ceiling+1 otherwise; never builds a huge integer."""
    result=1
    while exponent:
        if exponent&1:
            result*=base
            if result>ceiling:
                return ceiling+1
        exponent//=2
        if exponent:
            base=min(base*base,ceiling+1)
    return result


def _spin_system(model,request):
    from common.hamiltonian_symmetry_gate import run_hamiltonian_symmetry_gate,SymmetryGateRequest
    from three_dimensional.spin_payload import global_spin_payload
    from three_dimensional.spin_system import PeriodicSpinSystem
    gate=run_hamiltonian_symmetry_gate(model,SymmetryGateRequest(repair=False))
    if gate["status"]!="ok":
        raise ValueError("complete-model structural symmetry validation failed: "+str(gate.get("blocker",gate["status"])))
    return PeriodicSpinSystem(global_spin_payload(gate),request["supercell_shape"])


def _spin_hamiltonian(system,spin,memory):
    from quantum.ed_sectors import spin_dimension,spin_digit_data
    from quantum.ed_solver import _grouped_bonds
    d=spin_dimension(spin)
    if 192*d**4+512*system.site_count>memory*1024**2:
        raise ValueError("local spin operator workspace exceeds max_memory_mb")
    d,m,up,_=spin_digit_data(spin)
    plus=np.diag(up[:-1],-1)
    matrices=[(plus+plus.T)/2,(plus-plus.T)/(2j),np.diag(m)]
    terms=[]
    for sites,couplings in _grouped_bonds(system).items():
        matrix=np.zeros((d*d,d*d),complex)
        for a in range(3):
            for b in range(3):
                if couplings[a,b]!=0:
                    matrix+=couplings[a,b]*np.kron(matrices[a],matrices[b])
        terms.append((sites,matrix))
    return local_hamiltonian([d]*system.site_count,terms,max_memory_mb=memory)


def prepare_thermal(model,request):
    """Preflight resources and route without allocating a Hilbert-space vector."""
    unknown=set(request)-_SETTINGS
    if unknown:
        raise ValueError("unsupported generic thermal settings: "+",".join(sorted(unknown)))
    if request.get("backend","python") not in {"python","auto","thermal","quantum-thermal-python"}:
        raise ValueError("generic thermal task/backend mismatch")
    if request.get("boundary","periodic")!="periodic":
        raise ValueError("canonical thermal route currently requires periodic boundary")
    selectors=[request[k] for k in ("quantum_method","thermal_method","method") if k in request]
    if len(set(selectors))>1:
        raise ValueError("conflicting thermal method selectors")
    method=selectors[0] if selectors else "auto"
    if method=='purification':method='mps'
    if method not in {"auto","exact","tpq","mps"}:
        raise ValueError("generic quantum_method must be auto, exact, tpq or mps; use explicit SSE route for sse")
    mps_only=MPS_SETTINGS-{'charge_sectors','conserved_charges'}
    if method in {'exact','tpq'} and set(request)&mps_only:
        raise ValueError('MPS controls require quantum_method mps or auto')
    charge_requested=bool(set(request)&{'charge_sectors','conserved_charges'})
    sym_requested=request.get('symmetry_sector') is not None
    if method=='mps' and sym_requested:
        raise ValueError('MPS purification does not support discrete symmetry_sector; use exact or tpq')
    use_sector_trace=(method in {'exact','tpq'} and (charge_requested or sym_requested)) or (method=='auto' and sym_requested)
    if (method=='mps' or charge_requested) and not use_sector_trace:
        unused=set(request)&{'random_samples','krylov_steps','krylov_tolerance','thermal_exact_threshold','sse_settings'}
        if unused:raise ValueError('explicit MPS does not use these TPQ/SSE controls: '+','.join(sorted(unused)))
    if use_sector_trace:
        if set(request)&mps_only:
            raise ValueError('symmetry-blocked exact/TPQ does not use MPS controls')
        if request.get('sse_settings'):
            raise ValueError('symmetry-blocked exact/TPQ does not use SSE controls')
    options_request={k:v for k,v in request.items() if k in _GENERIC}
    options_request["thermal_method"]='auto' if method=='mps' else method
    options=thermal_options(options_request); memory=options["memory"]/1024**2
    spaces={s.get("kind") for s in model.get("local_hilbert",{}).get("classical_spaces",{}).values()}
    if spaces=={"complex_projective_space"}:
        if "spin" in request:
            raise ValueError("thermal retained levels do not infer or accept a spin assignment")
        d,shape,basis_count,n=retained_layout(model,request.get("supercell_shape"))
        system=None
    elif spaces=={"unit_vector_sphere"}:
        from quantum.ed_sectors import spin_dimension
        if "spin" not in request:
            raise ValueError("ordinary thermal route requires explicit spin")
        d=spin_dimension(request["spin"])
        shape=request.get("supercell_shape")
        if not isinstance(shape,(list,tuple)) or len(shape)!=3:
            raise ValueError("supercell_shape requires three positive integers")
        shape=tuple(integer(x,"supercell_shape entry",1) for x in shape)
        n=math.prod(shape)*len(model["lattice_structure"]["basis_sites"])
        system=None
    else:
        raise ValueError("unsupported complete-model local Hilbert spaces")
    if not n:
        raise ValueError("thermal model requires explicit sites")
    if 512*n>options["memory"]:
        raise ValueError("thermal site metadata exceeds max_memory_mb")
    limit=request.get("max_dimension")
    if limit is not None:
        limit=integer(limit,"max_dimension",1)
        if _bounded_power(d,n,limit)>limit:
            raise ValueError("thermal Hilbert space exceeds the user's max_dimension")
    dimension=_bounded_power(d,n,int(options["memory"]))
    exact_dimension=dimension if dimension<=options["memory"] else None
    selection={"requested":method,"dimension":exact_dimension,"sse_eligible":None,
        "hilbert_dimension":{"local_dimension":d,"site_count":n,"expression":f"{d}**{n}",
                             "log10":n*math.log10(d),"exact":exact_dimension}}
    sse_request=None
    physical_requested=request.get("observables",True)
    if not isinstance(physical_requested,bool) and (not isinstance(physical_requested,(list,tuple)) or
            any(x not in {"physical_observables","physical_correlations"} for x in physical_requested)):
        raise ValueError("generic thermal observables require supplied physical_observables/physical_correlations")
    if spaces=={"unit_vector_sphere"} and physical_requested not in (True,False,[]):
        raise ValueError("ordinary thermal physical operators must use the explicit retained-local representation")
    sse_controls=request.get("sse_settings",{})
    from quantum.sse_driver import compile_sse
    allowed_sse_controls={"burn_in","sweeps","measurement_interval","chains","loop_updates",
        "expansion_tail_tolerance","rhat_limit","min_effective_samples","sse_charges"}
    from quantum.sse_runtime import RUNTIME_SETTINGS
    allowed_sse_controls |= RUNTIME_SETTINGS
    if not isinstance(sse_controls,dict) or set(sse_controls)-allowed_sse_controls:
        raise ValueError("sse_settings may only contain SSE sampling controls and vertex charge definitions")
    explicit_sse_runtime=bool(set(sse_controls)&RUNTIME_SETTINGS)
    from quantum.mps_runtime import MPS_RUNTIME_SETTINGS,runtime_options
    explicit_mps_runtime=bool(set(request)&MPS_RUNTIME_SETTINGS)
    if explicit_mps_runtime:runtime_options(request)
    if use_sector_trace:
        if explicit_sse_runtime:raise ValueError('SSE runtime controls require selecting the SSE backend')
        if explicit_mps_runtime:raise ValueError('MPS runtime controls require selecting the MPS backend')
        from quantum.thermal_sectors import prepare_sector_thermal
        return prepare_sector_thermal(model,request,spaces=spaces,d=d,shape=shape,n=n,selection=selection)
    if method=='mps' or charge_requested:
        if explicit_sse_runtime:raise ValueError('SSE runtime controls require selecting the SSE backend')
        return _prepare_model_mps(model,request,spaces,d,shape,n,selection)
    if method=="auto" and "betas" not in request:
        sse_request={k:request[k] for k in ("supercell_shape","boundary","temperatures","spin","max_memory_mb","seed") if k in request}
        sse_request.update(sse_controls,quantum_method="sse")
        try:
            compile_sse(model,sse_request)
            selection["sse_eligible"]=True
        except (ValueError,TypeError,KeyError,OverflowError) as exc:
            selection.update(sse_eligible=False,sse_rejection=str(exc))
    descriptor=ThermalHamiltonian(None,dimension,0.,None,0,{})
    try:
        generic_method,_=thermal_workspace(descriptor,options)
    except ValueError:
        generic_method=None
    explicit_measurement=bool(model.get("physical_observables")) and bool(physical_requested)
    sse_can_measure=not (options["basis_samples"] or options["probabilities"] or explicit_measurement or request.get("observable_momenta"))
    if method=="auto" and generic_method!="exact" and selection["sse_eligible"] and sse_can_measure:
        if explicit_mps_runtime:raise ValueError('MPS runtime controls require selecting the MPS backend')
        selection.update(selected="sse",reason="complete Hamiltonian passed supported-vertex and sign checks")
        return {"method":"sse","sse_request":sse_request,"selection":selection}
    if explicit_sse_runtime:raise ValueError('SSE runtime controls require selecting the SSE backend; '+str(selection.get('sse_rejection','auto selected a different trace method')))
    if method=='auto' and generic_method is None:
        return _prepare_model_mps(model,request,spaces,d,shape,n,selection)
    if explicit_mps_runtime:raise ValueError('MPS runtime controls require selecting the MPS backend')
    # Full-model generic vector route: complete arbitrary local matrices, no sign restriction.
    thermal_workspace(descriptor,options)
    if spaces=={"complex_projective_space"}:
        compiled=compile_retained_operators(model,shape,max_memory_mb=memory)
        h=local_hamiltonian([d]*n,compiled.terms,max_memory_mb=memory)
        mapping=compiled.term_mapping
    else:
        system=_spin_system(model,request)
        h=_spin_hamiltonian(system,request["spin"],memory)
        mapping=[{"term_ref":t["term_ref"],"instances":math.prod(shape)} for t in model["terms"]]
    from common.physical_observables import prepare_physical_measurement,query_matrix
    plan=None; observables={}; plan_bytes=0
    if spaces=={"complex_projective_space"}:
        plan=prepare_physical_measurement(model,{**request,"max_memory_mb":max((options["memory"]-h.storage_bytes)/1024**2,1e-30)})
        if plan:
            plan_bytes=plan["estimated_workspace_bytes"]
            thermal_workspace(h,options,2*plan_bytes,2*len(plan["queries"]))
            for i,query in enumerate(plan["queries"]):
                matrix=query_matrix(query)
                for label,part in (("real",(matrix+matrix.conj().T)/2),("imag",(matrix-matrix.conj().T)/(2j))):
                    observables[f"query:{i}:{label}"]=local_hamiltonian([d]*n,[(query["sites"],part)],max_memory_mb=memory)
    h.storage_bytes+=plan_bytes
    generic_method,estimated=thermal_workspace(h,options,sum(x.storage_bytes for x in observables.values()),len(observables))
    selection.update(selected=generic_method,reason="complete finite-Hilbert-space trace; no positive-weight assumption")
    options_request["thermal_method"]=generic_method
    return {"method":generic_method,"hamiltonian":h,"request":options_request,"observables":observables,
        "physical_plan":plan,"selection":selection,"site_count":n,"shape":shape,"term_mapping":mapping,
        "estimated_workspace_bytes":estimated,"units":model.get("units",{"energy":"input coefficient units"})}


def solve_generic_thermodynamics(model,request):
    plan=prepare_thermal(model,request)
    if plan["method"]=="sse":
        from quantum.sse_driver import solve_sse
        result=solve_sse(model,plan["sse_request"])
    elif plan['method'] in {'sector_exact','sector_tpq'}:
        from quantum.thermal_sectors import solve_sector_thermodynamics
        result=solve_sector_thermodynamics(plan)
    elif plan['method']=='mps':
        from quantum.thermal_mps import run_purification
        timeout=None if request.get('mps_timeout_seconds') is None else positive(request['mps_timeout_seconds'],'mps_timeout_seconds')
        result=run_purification(plan['spec'],timeout=timeout)
        result.update(supercell_shape=list(plan['shape']),units=plan['units'],term_mapping=plan['term_mapping'])
        if plan['physical_plan'] and result.get('grid'):
            from common.physical_observables import summarize_physical_measurements
            from research.contracts import restore_complex
            for row in result['grid']:
                values=[restore_complex(row['observables'][f'query:{i}']['value']) for i in range(len(plan['physical_plan']['queries']))]
                row['physical_observables']=summarize_physical_measurements(plan['physical_plan'],values,
                    state='finite-temperature MPS purification; see separate time-step and bond refinement diagnostics')
    else:
        result=thermal_trace(plan["hamiltonian"],plan["request"],observables=plan["observables"])
        n=plan["site_count"]
        result.update(site_count=n,supercell_shape=list(plan["shape"]),units=plan["units"],term_mapping=plan["term_mapping"])
        from common.physical_observables import summarize_physical_measurements
        for row in result["grid"]:
            for key in ("energy","heat_capacity","entropy"):
                row[key+"_per_site"]={k:v/n for k,v in row[key].items()}
            row["free_energy_per_site"]=(None if row["free_energy"] is None else
                                          {k:v/n for k,v in row["free_energy"].items()})
            if plan["physical_plan"]:
                values=[]; errors=[]
                for i in range(len(plan["physical_plan"]["queries"])):
                    real=row["observables"][f"query:{i}:real"]; imag=row["observables"][f"query:{i}:imag"]
                    values.append(real["value"]+1j*imag["value"])
                    errors.append(math.hypot(real["stderr"],imag["stderr"]))
                row["physical_observables"]=summarize_physical_measurements(plan["physical_plan"],values,
                    state="finite-temperature Gibbs ensemble" if plan["method"]=="exact" else "stochastic thermal trace estimate",
                    standard_errors=errors)
    result["method_selection"]=plan["selection"]
    result.setdefault("schema_version","thermodynamics/v1")
    return result


def _prepare_model_mps(model,request,spaces,d,shape,n,selection):
    from types import SimpleNamespace
    from quantum.mpo_compiler import mps_site_order
    from quantum.thermal_mps import prepare_local_purification,_LOCAL_SETTINGS
    from quantum.finite_groups import check_memory
    from common.physical_observables import prepare_physical_measurement,query_matrix
    memory=positive(request.get('max_memory_mb',512),'max_memory_mb')
    if request.get('return_probabilities'):
        raise ValueError('MPS does not enumerate full basis probabilities; use basis_samples or an affordable exact/TPQ trace')
    if spaces=={'complex_projective_space'}:
        compiled=compile_retained_operators(model,shape,max_memory_mb=memory)
        terms=compiled.terms;mapping=compiled.term_mapping
        geometry=SimpleNamespace(shape=shape,basis_count=compiled.basis_count,site_count=n,cells=list(np.ndindex(*shape)))
        physical=prepare_physical_measurement(model,request)
    else:
        from quantum.discrete_sectors import spin_local_terms
        geometry=_spin_system(model,request)
        check_memory(128*d**4*max(1,len(geometry.source))+1024*n,memory,'MPS physical spin matrices')
        terms=spin_local_terms(geometry,request['spin']);physical=None
        mapping=[{'term_ref':t['term_ref'],'instances':math.prod(shape)} for t in model['terms']]
    order,kind=mps_site_order(geometry,{k:v for k,v in request.items() if k not in {'charge_sectors','conserved_charges'}})
    settings={k:v for k,v in request.items() if k in _LOCAL_SETTINGS};settings['mps_order']=order.tolist()
    queries={f'query:{i}':[(q['sites'],query_matrix(q))] for i,q in enumerate(physical['queries'])} if physical else {}
    spec=prepare_local_purification([d]*n,terms,settings,observables=queries,basis_count=geometry.basis_count)
    extra=physical['estimated_workspace_bytes'] if physical else 0
    spec['estimated_workspace_bytes']+=extra
    check_memory(spec['estimated_workspace_bytes'],memory,'MPS and physical measurement plan')
    selection.update(selected='mps',reason=('explicit charge/ensemble controls require block-sparse purification'
        if spec.get('charge_symmetry') else 'complete local-matrix purification; Hilbert vectors are not allocated'))
    return {'method':'mps','spec':spec,'physical_plan':physical,'selection':selection,'geometry':kind,
        'site_count':n,'shape':shape,'term_mapping':mapping,'units':model.get('units',{'energy':'input coefficient units'})}
