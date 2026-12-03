"""Finite-temperature SSE of complete, explicitly verified local matrices."""
from copy import deepcopy
import hashlib
import itertools
import json
import math
from pathlib import Path

import numpy as np
from scipy.stats import poisson

from common.mc_statistics import independent_blocks, jackknife_blocks
from common.physical_observables import validate_physical_observables
from quantum.retained_operators import compile_retained_operators, integer, positive
from quantum.sse_qmc import sample_sse_chain
from research.contracts import json_safe, restore_complex
from quantum.sse_runtime import RUNTIME_SETTINGS,runtime_options,SSERuntime

_SETTINGS = {"supercell_shape","boundary","backend","quantum_method","temperatures",
    "max_memory_mb","seed","burn_in","sweeps","measurement_interval","chains","loop_updates",
    "observable_id","component","order_momentum","correlation_pairs","spin",
    "expansion_tail_tolerance","rhat_limit","min_effective_samples","sse_charges"}|RUNTIME_SETTINGS


def _input_workspace(model,memory):
    """Bound input decoding/copies and JSON provenance before allocating them.

    Walk with iterators, not a flattened node list. Repeated references count
    repeatedly because JSON and complex decoding expand them as a value tree.
    The input itself and interpreter baseline are not charged to this workspace.
    """
    stack=[iter([model])];estimate=0
    while stack:
        try:value=next(stack[-1])
        except StopIteration:stack.pop();continue
        estimate+=512
        if isinstance(value,dict):stack.append(itertools.chain(value.keys(),value.values()))
        elif isinstance(value,(list,tuple)):stack.append(iter(value))
        elif isinstance(value,np.ndarray):estimate+=256*value.size
        elif isinstance(value,str):estimate+=16*len(value)
        elif isinstance(value,int):estimate+=4*value.bit_length()
        if estimate>memory:raise ValueError('SSE input-copy and provenance workspace exceeds max_memory_mb')
    return estimate


def _local_model(model, request):
    spaces = model.get("local_hilbert",{}).get("classical_spaces",{})
    ordinary = bool(spaces) and all(s.get("kind") == "unit_vector_sphere" for s in spaces.values())
    if not ordinary:
        if "spin" in request:
            raise ValueError("SSE never infers a physical spin for retained levels")
        return model, False
    from quantum.ed_sectors import spin_dimension
    if 'spin' not in request:raise ValueError('ordinary-spin SSE requires explicit spin')
    d=spin_dimension(request['spin']);s=float(request['spin'])
    if 256*d**4*max(1,len(model['terms']))>positive(request.get('max_memory_mb',512),'max_memory_mb')*1024**2:
        raise ValueError('SSE local spin matrix memory exceeds max_memory_mb')
    binary = deepcopy(model)
    for s in binary["local_hilbert"]["classical_spaces"].values():
        s.update(kind="complex_projective_space",dimension=d)
    s=float(request['spin']);m=s-np.arange(d);plus=np.diag(np.sqrt(s*(s+1)-m[1:]*(m[1:]+1)),1)
    spin = [(plus+plus.T)/2,(plus-plus.T)/(2j),np.diag(m)]
    from common.hamiltonian_symmetry_action import _local_frames
    frames = _local_frames(model["lattice_structure"])
    for term in binary["terms"]:
        if term["operator_family"] not in {"bilinear_exchange_tensor","bilinear_exchange_matrix"} or term["arity"] != 2:
            raise ValueError("SSE spin route requires complete bilinear exchange terms")
        coefficients = np.asarray(restore_complex(term["coefficient"]),complex)
        if coefficients.shape != (3,3): raise ValueError("SSE exchange requires a 3x3 tensor")
        if term.get("coordinate_convention") == "local_frames":
            left,right = [frames.get(member["site"],np.eye(3)) for member in term["cluster"]]
            if any(not np.allclose(f.T@f,np.eye(3),atol=1e-10) or not np.isclose(np.linalg.det(f),1) for f in (left,right)):
                raise ValueError("SSE local spin frames must be proper rotations")
            coefficients = left @ coefficients @ right.T
        elif term.get("coordinate_convention","global_crystallographic") not in {"global_crystallographic","global_cartesian"}:
            raise ValueError("unsupported SSE spin coordinate convention")
        term["coefficient"] = sum(coefficients[a,b]*np.kron(spin[a],spin[b]) for a in range(3) for b in range(3))
        term["operator_family"] = "pair_matrix"
        term["coefficient_representation"] = "full_pair_operator"
    return binary, True


def compile_sse(model, request):
    unknown = set(request)-_SETTINGS
    if unknown: raise ValueError("unsupported SSE settings: "+",".join(sorted(unknown)))
    if request.get("quantum_method","sse") not in {"sse","qmc","directed_loop"}:
        raise ValueError("SSE quantum_method must be sse, qmc, or directed_loop")
    temperature = [positive(t,"temperature") for t in request.get("temperatures",[])]
    if not temperature or len(set(temperature)) != len(temperature):
        raise ValueError("SSE requires distinct positive temperatures")
    sampling = {key:integer(request.get(key,default),key,minimum) for key,default,minimum in
        (("seed",0,0),("burn_in",1000,0),("sweeps",4000,4),("measurement_interval",1,1),("chains",4,2))}
    runtime=runtime_options(request,sampling['chains'])
    samples = math.ceil(sampling["sweeps"]/sampling["measurement_interval"])
    if samples < 4: raise ValueError("SSE requires at least four samples per chain")
    memory = positive(request.get("max_memory_mb",512),"max_memory_mb")*1024**2
    if 128*samples*9*sampling["chains"] > memory:
        raise ValueError("SSE sampling memory exceeds max_memory_mb")
    input_bytes=_input_workspace(model,memory)
    binary, ordinary = _local_model(model,{**request,'max_memory_mb':(memory-input_bytes)/1024**2})
    operators = compile_retained_operators(binary,request.get("supercell_shape"),
        boundary=request.get("boundary","periodic"),max_memory_mb=(memory-input_bytes)/1024**2)
    n = operators.site_count;d=operators.local_dimension
    multilevel=d!=2 or 'sse_charges' in request
    extra={}
    if multilevel:
        from quantum.sse_multilevel import prepare_multilevel_operators
        extra=prepare_multilevel_operators(operators,request,memory-input_bytes-operators.estimated_operator_bytes)
        kernels=extra['kernels'];gauge=np.asarray(extra['gauge'],int)
        offset=extra['constant_offset'];norm_bound=extra['norm_bound']
        algorithm='multilevel_directed_loop'
    else:
        transverse = False
        terms = []
        combined = {}
        for sites,matrix in operators.terms:
            if len(sites)==2 and sites[0]>sites[1]:
                sites=sites[::-1]; matrix=matrix.reshape(2,2,2,2).transpose(1,0,3,2).reshape(4,4)
            combined[sites] = combined.get(sites,0)+matrix
        for sites,matrix in combined.items():
            if np.any(matrix.imag): raise ValueError("SSE complex matrix elements are unsupported")
            h = matrix.real
            if not np.array_equal(h,h.T): raise ValueError("SSE requires symmetric real matrices")
            off = h-np.diag(np.diag(h))
            if len(sites) == 1:
                transverse |= bool(off[0,1])
            else:
                off = off.copy(); off[1,2] = off[2,1] = 0
                if np.any(off): raise ValueError("SSE unsupported pair offdiagonal elements; none dropped")
            terms.append((sites,h))
        algorithm = "ising_cluster" if transverse else "directed_loop"
        gauge = np.zeros(n,int)
        graph = [[] for _ in range(n)]
        if not transverse:
            for sites,h in terms:
                if len(sites)==2 and h[1,2]:
                    i,j = sites; sign = -int(np.sign(h[1,2]))
                    graph[i].append((j,sign)); graph[j].append((i,sign))
            for root in range(n):
                if gauge[root]: continue
                gauge[root]=1; stack=[root]
                while stack:
                    i=stack.pop()
                    for j,sign in graph[i]:
                        expected=gauge[i]*sign
                        if gauge[j] and gauge[j]!=expected: raise ValueError("SSE sign problem: inconsistent exchange gauge on finite periodic graph")
                        if not gauge[j]: gauge[j]=expected; stack.append(j)
        else:
            gauge[:] = 1
            for sites,h in terms:
                if len(sites)==1 and h[0,1]: gauge[sites[0]] = -int(np.sign(h[0,1]))
        kernels, offset, norm_bound = [], 0., 0.
        for sites,h in terms:
            h = h.copy()
            # Center before diagonalization: a large scalar must not obscure the
            # eigenvalue padding or turn an exchange kernel non-PSD numerically.
            scalar=float(h[0,0]); h -= scalar*np.eye(len(h)); offset += scalar
            if not np.all(np.isfinite(h)): raise ValueError("SSE local energy range exceeds floating-point representation")
            if transverse:
                if len(sites)==1:
                    if h[0,0] != h[1,1]: raise ValueError("SSE transverse-Ising cluster rules do not support longitudinal fields")
                    field = abs(h[0,1]); shift = float(h[0,0]+field)
                    k = field*np.ones((2,2))
                else:
                    if h[1,2]: raise ValueError("SSE mixed transverse-field and exchange offdiagonal vertices unsupported")
                    if h[0,0]!=h[3,3] or h[1,1]!=h[2,2]:
                        raise ValueError("SSE transverse-Ising pairs require spin-flip symmetric diagonal matrices")
                    shift = float(max(np.diag(h))); k = shift*np.eye(4)-h
            else:
                if len(sites)==2: h[1,2] = h[2,1] = -abs(h[1,2])
                if np.array_equal(h, h[0,0]*np.eye(len(h))):
                    offset += float(h[0,0]); continue
                eigen = np.linalg.eigvalsh(h)
                # Positive diagonal padding improves ergodicity; every added scalar
                # is subtracted back through the exact Hamiltonian constant.
                shift = float(eigen[-1]+.25*(eigen[-1]-eigen[0]))
                k = shift*np.eye(len(h))-h
            offset += shift
            if np.any(k < 0): raise ValueError("SSE kernel is not nonnegative")
            if np.any(k):
                kernels.append({"sites":list(sites),"matrix":k})
                norm_bound += float(np.linalg.eigvalsh(k)[-1])
    tolerance = positive(request.get("expansion_tail_tolerance",1e-12),"expansion_tail_tolerance")
    if tolerance > 1e-8: raise ValueError("expansion_tail_tolerance must be <= 1e-8")
    mu = norm_bound/min(temperature)
    if not math.isfinite(mu) or mu*1024 > memory: raise ValueError("SSE expansion memory exceeds max_memory_mb")
    quantile = poisson.isf(tolerance,mu) if mu else 0
    if not np.isfinite(quantile): raise ValueError("SSE expansion tail tolerance below numerical resolution")
    capacity = max(32,int(quantile)+1)
    tail = float(poisson.sf(capacity,mu)) if mu else 0.
    # Since each K is PSD, the expansion order is a positive mixture of
    # Poisson distributions with means <= beta*sum ||K_b||. This bounds the
    # omitted partition weight (not arbitrary unbounded observable moments).
    offsets, slopes = np.zeros(n),np.zeros(n)
    moment_values=np.zeros((n,d))
    bond_corrections=[]
    identifier = request.get("observable_id")
    component = request.get("component")
    definition = None
    selected = []
    if ordinary:
        if identifier not in (None,"spin") or component not in (None,"z"):
            raise ValueError("ordinary SSE measures explicit spin z only")
        offsets[:]=0; slopes[:]=.5; selected=list(range(n))
        moment_values[:]=float(request['spin'])-np.arange(d)
        definition={"observable_id":"spin","component":"z","units":"hbar","coordinate_frame":"global_cartesian"}
    elif identifier is not None:
        from common.physical_observables import physical_local_terms
        block = validate_physical_observables(model)
        records = [op for op in (block or {}).get("operators",[]) if op["observable_id"]==identifier]
        if not records: raise ValueError("SSE requested physical observable is missing")
        has_bond_corrections = any(op.get("bond_corrections") for op in records)
        for ci, cell in enumerate(itertools.product(*(range(s) for s in operators.shape))):
            for op in records:
                if component not in op["components"]: raise ValueError("SSE requires an explicit physical component")
                axis = op["components"].index(component)
                anchor = ci*operators.basis_count+op["site"]
                if has_bond_corrections:
                    local_terms = physical_local_terms(op, cell, operators.shape, operators.basis_count)[axis]
                else:
                    local_terms = [((anchor,), np.asarray(op["matrices"][axis], complex))]
                onsite_diag = np.zeros(d, float)
                for support, raw_mat in local_terms:
                    matrix = np.asarray(raw_mat, complex)
                    if np.any(matrix.imag) or np.any(matrix-np.diag(np.diag(matrix))):
                        raise ValueError("SSE response estimator requires real diagonal supplied observables and bond corrections")
                    diag = matrix.diagonal().real
                    if len(support) == 1 and support[0] == anchor:
                        onsite_diag += diag
                    elif len(support) == 1:
                        bond_corrections.append({"anchor": int(anchor), "sites": [int(support[0])], "diag": diag.tolist()})
                    elif len(support) == 2:
                        bond_corrections.append({"anchor": int(anchor), "sites": [int(support[0]), int(support[1])], "diag": diag.reshape(d, d).tolist()})
                    else:
                        raise ValueError("SSE bond-corrected observable supports at most 2-site terms")
                if multilevel:
                    origin=float(onsite_diag[0])
                    offsets[anchor]=origin if origin and np.all((onsite_diag/origin>=.5)&(onsite_diag/origin<=2.)) else 0.
                    moment_values[anchor]=onsite_diag-offsets[anchor]
                else:
                    offsets[anchor]=onsite_diag.mean()
                    slopes[anchor]=(onsite_diag[0]-onsite_diag[1])/2
                    moment_values[anchor]=onsite_diag-offsets[anchor]
                selected.append(anchor)
        definition={k:records[0][k] for k in ("observable_id","units","coordinate_frame")}
        definition.update(component=component,projection=[r.get("projection",{}) for r in records],
                          has_bond_corrections=has_bond_corrections)
    elif component is not None or "order_momentum" in request or request.get("correlation_pairs"):
        raise ValueError("SSE physical measurements require observable_id and component; no moment inferred")
    q = np.asarray(request.get("order_momentum",[0,0,0]),float)
    if q.shape != (3,) or not np.all(np.isfinite(q)): raise ValueError("order_momentum must be a finite 3-vector")
    positions = [np.asarray(cell)+np.asarray(site["position"]) for cell in itertools.product(
        *(range(s) for s in operators.shape)) for site in model["lattice_structure"]["basis_sites"]]
    phases = np.exp(2j*np.pi*np.asarray(positions)@q)
    if multilevel or bond_corrections:
        # Fourth moments are sampled explicitly; reject an overflowing unit
        # scale before the worker instead of emitting nonfinite statistics.
        bond_mag = math.fsum(float(np.max(abs(np.asarray(b["diag"], float)))) for b in bond_corrections)
        magnitude=math.fsum([bond_mag, *(float(np.max(abs(row)))+abs(float(offset)) for row,offset in zip(moment_values,offsets))])
        if not math.isfinite(magnitude) or magnitude>np.finfo(float).max**.25/4:
            raise ValueError('SSE moment units overflow fourth-moment estimators; rescale the supplied observable')
    pairs = request.get("correlation_pairs",[])
    if not isinstance(pairs,list): raise ValueError("correlation_pairs must list global site-index pairs")
    for pair in pairs:
        if not isinstance(pair,(list,tuple)) or len(pair)!=2: raise ValueError("invalid correlation_pairs")
        for index in pair:
            if integer(index,"correlation site") not in selected: raise ValueError("correlation site has no supplied observable")
    estimated = input_bytes + operators.estimated_operator_bytes + 2048*capacity + 8192*len(kernels) + 128*n
    cache_budget=min(int(memory)//8,4096*len(kernels)*d**4) if multilevel else 0
    estimated+=extra.get('estimated_workspace_bytes',0)+cache_budget+256*n*d
    estimated += 128*samples*(9+len(pairs))*sampling["chains"] + 2048*len(temperature)*sampling["chains"]*64*(9+len(pairs))
    # Parent/worker plans, sample buffers and IPC can coexist. This deliberately
    # overcounts shared logical data; the interpreter baseline is separate.
    if runtime['workers']>1:estimated*=runtime['workers']+1
    if estimated > memory: raise ValueError("SSE workspace and result memory exceed max_memory_mb")
    rhat = positive(request.get("rhat_limit",1.05),"rhat_limit")
    effective = positive(request.get("min_effective_samples",50),"min_effective_samples")
    if not 1 < rhat <= 1.1 or effective < 50: raise ValueError("SSE diagnostics require 1 < rhat_limit <= 1.1 and effective samples >= 50")
    return {"site_count":n,"local_dimension":d,"supercell_shape":list(operators.shape),"kernels":kernels,
        "algorithm":algorithm,"gauge":gauge.tolist(),"constant_offset":offset,"string_length":capacity,
        "charge_certificate":extra.get('charge_certificate'),"loop_charge":extra.get('loop_charge'),
        "moment_values":moment_values,"scattering_cache_budget_bytes":cache_budget,
        "expansion_tail_bound":tail,"expansion_poisson_mean_bound":mu,"estimated_workspace_bytes":estimated,
        "loop_updates":integer(request.get("loop_updates",n),"loop_updates",1),
        "moment_offsets":offsets,"moment_slopes":slopes,"order_phases":phases,"order_momentum":q.tolist(),
        "bond_corrections":bond_corrections,
        "correlation_pairs":pairs,"physical_definition":definition,"measured_site_count":len(selected),
        "sampling":sampling,"runtime":runtime,"temperatures":temperature,"rhat_limit":rhat,"min_effective":effective,
        "model_hash":hashlib.sha256(json.dumps(json_safe(model),sort_keys=True).encode()).hexdigest(),
        "units":model.get("units") or {"energy":"input coefficient units; absolute unit unspecified"},
        "term_mapping":operators.term_mapping}


def _constant_columns(plan):
    if plan.get("bond_corrections"):
        return {0,1} if not plan["kernels"] else set()
    if plan['algorithm']=='multilevel_directed_loop':
        from quantum.sse_multilevel import constant_columns
        return constant_columns(plan)
    slopes, offsets = plan["moment_slopes"],plan["moment_offsets"]
    active = np.flatnonzero(slopes)
    constant = {0,1} if not plan["kernels"] else set()
    if len(active)==0: constant.update(range(2,9))
    if len(active)==1:
        constant.update((3,4,5))
        if plan["algorithm"]=="directed_loop" and not any(len(k["sites"])==2 and k["matrix"][1,2] for k in plan["kernels"]): constant.add(6)
    if len(active)==1 and np.dot(plan["order_phases"],offsets)==0: constant.update((7,8))
    # For conserved uniform moments, the Kubo estimator equals beta*M^2.
    conserved = all(len(k["sites"])==2 and (not k["matrix"][1,2] or slopes[k["sites"][0]]==slopes[k["sites"][1]])
                    or len(k["sites"])==1 and not k["matrix"][0,1] for k in plan["kernels"])
    if 3 in constant and conserved: constant.add(6)
    for column,(i,j) in enumerate(plan["correlation_pairs"],9):
        if (slopes[i]==slopes[j]==0) or (i==j and offsets[i]*slopes[i]==0): constant.add(column)
    return constant


def _estimator(means,plan,beta):
    n,n2,m,m2,m4,absolute,kubo,o2,o4 = means[:9]
    sites, measured = plan["site_count"],max(1,plan["measured_site_count"])
    return np.array([(plan["constant_offset"]-n/beta)/sites,(n2-n*n-n)/sites,
        math.fsum([float(m),*plan["moment_offsets"]])/measured,(kubo-beta*m*m)/measured,o2/measured**2,
        1-o4/(3*o2*o2) if o2>0 else np.nan,*means[9:]])


def solve_sse(model,request):
    plan = compile_sse(model,request)
    with SSERuntime(plan) as runtime:
        return _solve_sse_plan(plan,runtime)


def _solve_sse_plan(plan,runtime):
    sampling = plan["sampling"]
    grid=[]
    for ti,temperature in enumerate(plan["temperatures"]):
        chains, runs = [],[]
        for samples,run in runtime.chains(ti):
            chains.append(samples); runs.append(run)
        blocks,diagnostics = independent_blocks(chains,constant_columns=_constant_columns(plan),
            rhat_limit=plan["rhat_limit"],min_effective=plan["min_effective"])
        values,errors = jackknife_blocks(blocks,lambda m:_estimator(m,plan,1/temperature))
        if values is None:
            values = _estimator(np.concatenate(chains).mean(axis=0),plan,1/temperature)
            errors = [None]*len(values)
        def record(i):
            return {"value":float(values[i]) if np.isfinite(values[i]) else None,
                "stderr":float(errors[i]) if errors[i] is not None and np.isfinite(errors[i]) else None}
        row = {"temperature":temperature,"energy_per_site":record(0),"heat_capacity_per_site":record(1),
               "diagnostics":diagnostics,"chains":runs,
               "entropy_per_site":{"value":None,"stderr":None,"note":"not measured by this SSE estimator"}}
        if plan["physical_definition"]:
            row.update(moment_per_measured_site=record(2),uniform_susceptibility_per_site=record(3),
                order_parameter_squared=record(4),binder_cumulant=record(5),
                correlations=[{"sites":pair,**record(6+i)} for i,pair in enumerate(plan["correlation_pairs"])])
            row["resampling"]={"schema_version":"mc-independent-blocks/v1",
                "columns":["order_squared","order_fourth"],"normalization":"per measured site",
                "block_size_samples":diagnostics["block_size_samples"],
                "chains":[{"seed":run["seed"],"means":(b[:,[7,8]]/np.array([
                    plan["measured_site_count"]**2,plan["measured_site_count"]**4])).tolist()}
                    for b,run in zip(blocks,runs)]}
        grid.append(row)
    passed=all(row["diagnostics"]["passed"] for row in grid)
    return {"status":"ok" if passed else "inconclusive","method":"quantum-sse-"+plan["algorithm"],
        "grid":grid,"execution":runtime.report(),"site_count":plan["site_count"],"local_dimension":plan['local_dimension'],"supercell_shape":plan["supercell_shape"],
        "physical_definition":plan["physical_definition"],"order_momentum":plan["order_momentum"],
        "model_hash":plan["model_hash"],"units":plan["units"],"sampling":{**sampling,"equilibration_verified":passed},
        "comparison_provenance":{"model_hash":plan["model_hash"],"ensemble":"quantum_sse",
            "boundary":"periodic","energy_units":plan["units"],"observable":plan["physical_definition"],
            "order_momentum":plan["order_momentum"],"binder_definition":"1-m4/(3*m2^2)","independent_points":True},
        "compilation":{k:plan[k] for k in ("algorithm","gauge","constant_offset","term_mapping",
            "string_length","expansion_tail_bound","expansion_poisson_mean_bound","estimated_workspace_bytes",
            "charge_certificate","loop_charge","scattering_cache_budget_bytes")},
        "thermodynamics_v1":{"schema_version":"thermodynamics/v1","source":"quantum_sse",
            "grid":grid,"equilibration_certified":passed},
        "definitions":{"temperature":"model energy units, k_B=1","heat_capacity_per_site":"(Var(n)-mean(n))/N",
            "susceptibility":"connected imaginary-time Kubo integral per measured site",
            "order":"sum exp(2pi i q.r_i) supplied local moment / measured site count",
            "binder_cumulant":"1 - <|order|^4> / (3 <|order|^2>^2)"},
        "limitations":["Finite periodic cluster; no thermodynamic-limit claim.",
            ("Multilevel loops require a certified nondegenerate additive charge and real nonnegative gauged vertices; diagonal supplied moments."
             if plan['algorithm']=='multilevel_directed_loop' else "Verified real binary XXZ or transverse-Ising vertices and diagonal supplied moments."),
            "SSE samples actual operator strings; no ED substitution. Errors are block jackknife estimates.",
            "Expansion bound controls omitted partition weight; sampling diagnostics cannot prove equilibration."]}


def prepare_sse_finite_size(model,request):
    """Validate every requested finite graph before launching a worker."""
    runtime=runtime_options(request,integer(request.get('chains',4),'chains',2))
    shapes=request.get("supercell_shapes")
    if not isinstance(shapes,list) or len(shapes)<2:
        raise ValueError("quantum_finite_size requires at least two supercell_shapes")
    if any(not isinstance(s,(list,tuple)) or len(s)!=3 for s in shapes):
        raise ValueError("supercell_shapes must contain three positive integers per size")
    shapes=[tuple(integer(v,"supercell shape",1) for v in shape) for shape in shapes]
    if len(set(shapes))!=len(shapes): raise ValueError("duplicate supercell_shapes")
    if "supercell_shape" in request: raise ValueError("use supercell_shapes for quantum_finite_size")
    if request.get("scaling") is not None:
        from common.finite_size_scaling import sampling_scaling_preflight
        sampling_scaling_preflight(shapes,request.get("temperatures",[]),request["scaling"],
            outer_memory_mb=request.get("max_memory_mb",512),chains=integer(request.get("chains",4),"chains",2),
            samples_per_chain=math.ceil(integer(request.get("sweeps",4000),"sweeps",4)/integer(request.get("measurement_interval",1),"measurement_interval",1)),
            order_momentum=request.get("order_momentum",[0,0,0]))
    base={k:v for k,v in request.items() if k not in {"supercell_shapes","scaling"}}
    if runtime['checkpoint_dir']:base['checkpoint_dir']=runtime['checkpoint_dir']
    seed=integer(base.get("seed",0),"seed")
    requests=[];estimate=0
    for index,shape in enumerate(shapes):
        size_seed=int(np.random.SeedSequence([seed,index,88169]).generate_state(1)[0])
        sub={**base,"supercell_shape":list(shape),"seed":size_seed}
        if base.get('checkpoint_dir'):
            sub['checkpoint_dir']=str(Path(base['checkpoint_dir'])/('size-'+'x'.join(map(str,shape))))
        plan=compile_sse(model,sub)
        if not plan["physical_definition"]: raise ValueError("quantum finite-size analysis requires a supplied order observable")
        estimate+=plan["estimated_workspace_bytes"]
        if estimate>positive(request.get("max_memory_mb",512),"max_memory_mb")*1024**2:
            raise ValueError("quantum finite-size combined result/workspace memory exceeds max_memory_mb")
        requests.append(sub)
    return requests


def solve_sse_finite_size(model,request):
    requests=prepare_sse_finite_size(model,request)
    from quantum.sse_runtime import finite_size_checkpoints
    plans=(compile_sse(model,sub) for sub in requests) if request.get('checkpoint_dir') else []
    directory=(str(Path(request['checkpoint_dir']).expanduser().resolve())
               if request.get('checkpoint_dir') else None)
    with finite_size_checkpoints(plans,directory,request.get('resume',False)) as initialized:
        sizes=[solve_sse(model,{**sub,'resume':True} if initialized else sub) for sub in requests]
    result={"status":"ok" if all(s["status"]=="ok" for s in sizes) else "inconclusive",
        "method":"quantum-sse-finite-size-comparison","sizes":sizes,
        "sampling":{"equilibration_verified":all(s["sampling"]["equilibration_verified"] for s in sizes)},
        "critical_temperature_certified":False,
        "limitations":["Finite-size samples alone do not determine a transition; specify a scaling form and exponents."]}
    if request.get("scaling") is not None:
        from common.finite_size_scaling import analyze_finite_size
        memory=min(positive(request.get("max_memory_mb",512),"max_memory_mb"),
                   positive(request["scaling"].get("max_memory_mb",request.get("max_memory_mb",512)),"scaling.max_memory_mb"))
        scaling=analyze_finite_size(sizes,{**request["scaling"],"max_memory_mb":memory})
        result.update(status=scaling["status"],scaling=scaling,limitations=scaling["limitations"])
    return result
