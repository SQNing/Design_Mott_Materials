"""Conditional Binder scaling and crossing drift from independent MC blocks.

No universality class or critical exponent is inferred from a model name.
Shared-size crossing errors are propagated by resampling the original moment
blocks once and carrying each joint replica through every crossing and fit.
"""
import math
import numpy as np
from scipy.stats import chi2

from quantum.retained_operators import integer, positive
from research.contracts import digest


def scaling_settings(request):
    allowed={"form","nu","omega","scaled_axes","temperature_window","min_linear_size",
             "bootstrap_samples","seed","max_memory_mb"}
    if not isinstance(request,dict) or set(request)-allowed:
        raise ValueError("unsupported finite-size scaling settings")
    if request.get("form")!="binder_linear_correction":
        raise ValueError("explicit form=binder_linear_correction is required")
    for key in ("nu","omega","temperature_window","scaled_axes","min_linear_size"):
        if key not in request: raise ValueError("explicit scaling setting required: "+key)
    nu,omega=positive(request["nu"],"nu"),positive(request["omega"],"omega")
    window=request["temperature_window"]
    if not isinstance(window,(list,tuple)) or len(window)!=2:
        raise ValueError("temperature_window must contain two positive endpoints")
    window=[positive(v,"window endpoint") for v in window]
    if window[0]>=window[1]: raise ValueError("temperature_window must be increasing")
    axes=request["scaled_axes"]
    if (not isinstance(axes,list) or not axes or len(set(axes))!=len(axes) or
            any(isinstance(a,bool) or not isinstance(a,int) or a not in (0,1,2) for a in axes)):
        raise ValueError("scaled_axes must explicitly list distinct spatial axes")
    return {"form":request["form"],"nu":nu,"omega":omega,"temperature_window":window,
        "scaled_axes":axes,"min_linear_size":positive(request["min_linear_size"],"min_linear_size"),
        "bootstrap_samples":integer(request.get("bootstrap_samples",999),"bootstrap_samples",200),
        "seed":integer(request.get("seed",0),"seed"),
        "max_memory_mb":positive(request.get("max_memory_mb",512),"max_memory_mb")}


def sampling_scaling_preflight(shapes,temperatures,request,*,outer_memory_mb,chains,samples_per_chain,order_momentum):
    """Known geometry and worst-case retained block budget, before sampling."""
    if not isinstance(request,dict): raise ValueError("scaling settings must be an object")
    memory=min(positive(outer_memory_mb,"max_memory_mb"),positive(request.get("max_memory_mb",outer_memory_mb),"scaling.max_memory_mb"))
    settings=scaling_settings({**request,"max_memory_mb":memory})
    if not shapes: raise ValueError("finite-size shapes are required")
    axes=settings["scaled_axes"];first=shapes[0]
    q=np.asarray(order_momentum,float)
    if q.shape!=(3,) or not np.all(np.isfinite(q)): raise ValueError("invalid order_momentum")
    for shape in shapes:
        if any(shape[a]*first[axes[0]]!=first[a]*shape[axes[0]] for a in axes) or any(
                shape[a]!=first[a] for a in range(3) if a not in axes):
            raise ValueError("finite-size shapes must share a fixed aspect ratio and fixed unscaled axes")
        if not np.allclose(np.asarray(shape)*q,np.rint(np.asarray(shape)*q),atol=1e-10,rtol=0):
            raise ValueError("order momentum must be commensurate with every size")
    temperatures=[positive(t,"temperature") for t in temperatures]
    if not temperatures or len(set(temperatures))!=len(temperatures): raise ValueError("distinct temperatures required")
    chains=integer(chains,"chains",2);samples=integer(samples_per_chain,"samples_per_chain",1)
    # tau >= .5 and block size >= max(ceil(10*tau), samples//64).
    maximum_blocks=chains*(samples//max(5,samples//64))
    points=len(shapes)*len(temperatures);b=settings["bootstrap_samples"]
    estimate=65536+512*points*maximum_blocks+128*b*points+128*b*maximum_blocks+128*points*points
    if estimate>memory*1024**2:
        raise ValueError("finite-size bootstrap memory exceeds requested budget before sampling")
    return settings


def _comparison(sizes,settings):
    if not isinstance(sizes,list) or not sizes: raise ValueError("finite-size data must be a nonempty size list")
    provenance=sizes[0].get("comparison_provenance")
    required={"model_hash","ensemble","boundary","energy_units","observable","order_momentum",
              "binder_definition","independent_points"}
    if not isinstance(provenance,dict) or not required.issubset(provenance):
        raise ValueError("complete model/ensemble/units/observable/independence provenance required")
    if provenance["independent_points"] is not True or provenance["boundary"]!="periodic":
        raise ValueError("scaling requires independent size/temperature runs and periodic boundaries")
    for key in ("model_hash","ensemble"):
        if not isinstance(provenance[key],str) or not provenance[key].strip():
            raise ValueError("nonempty provenance required: "+key)
    unit=provenance["energy_units"]
    unit=unit.get("energy") if isinstance(unit,dict) else unit
    observable=provenance["observable"]
    if not isinstance(unit,str) or not unit.strip(): raise ValueError("explicit energy units required")
    if not isinstance(observable,dict) or not any(isinstance(observable.get(k),str) and observable[k].strip()
            for k in ("id","observable_id","kind")):
        raise ValueError("explicit observable definition required")
    if provenance["binder_definition"]!="1-m4/(3*m2^2)": raise ValueError("unsupported Binder definition")
    q=np.asarray(provenance["order_momentum"],float)
    if q.shape!=(3,) or not np.all(np.isfinite(q)): raise ValueError("invalid order momentum provenance")
    axes=settings["scaled_axes"]
    parsed=[]; seen=set(); first=None; density=None
    for size in sizes:
        if size.get("comparison_provenance")!=provenance: raise ValueError("noncomparable model/units/observable provenance")
        shape=size.get("supercell_shape")
        if not isinstance(shape,(list,tuple)) or len(shape)!=3: raise ValueError("size requires explicit supercell_shape")
        shape=tuple(integer(v,"supercell shape",1) for v in shape)
        if shape in seen: raise ValueError("duplicate finite-size shape")
        seen.add(shape)
        count=integer(size.get("site_count"),"site_count",1)
        if count%math.prod(shape): raise ValueError("site count disagrees with shape")
        if first is None: first=shape;density=count//math.prod(shape)
        if count//math.prod(shape)!=density: raise ValueError("basis site count differs between sizes")
        length=shape[axes[0]]
        if any(shape[a]*first[axes[0]]!=first[a]*length for a in axes) or any(
                shape[a]!=first[a] for a in range(3) if a not in axes):
            raise ValueError("finite-size shapes must share a fixed aspect ratio and fixed unscaled axes")
        if not np.allclose(np.asarray(shape)*q,np.rint(np.asarray(shape)*q),atol=1e-10,rtol=0):
            raise ValueError("order momentum must be commensurate with every size")
        if length>=settings["min_linear_size"]: parsed.append((length,size))
    parsed.sort(key=lambda pair:pair[0])
    return parsed,provenance


def _interval(values):
    return np.quantile(values,[.025,.975]).tolist()


def _parameter(value,samples):
    return {"value":float(value),"stderr":float(np.std(samples,ddof=1)),
            "confidence_interval":_interval(samples),"confidence_level":.95}


def _resource_preflight(sizes,settings):
    """Count JSON records before copying any full moment arrays."""
    points=total_blocks=largest=0
    if not isinstance(sizes,list): raise ValueError("finite-size data must be a size list")
    for size in sizes:
        if not isinstance(size,dict): raise ValueError("finite-size record must be an object")
        for row in size.get("grid",[]):
            if not isinstance(row,dict): raise ValueError("temperature record must be an object")
            points+=1;count=0
            for chain in row.get("resampling",{}).get("chains",[]):
                means=chain.get("means") if isinstance(chain,dict) else None
                if not isinstance(means,(list,tuple)): raise ValueError("resampling means must be a list")
                count+=len(means)
            total_blocks+=count;largest=max(largest,count)
    b=settings["bootstrap_samples"]
    estimate=65536+512*total_blocks+128*b*points+128*b*largest+128*points*points
    if estimate>settings["max_memory_mb"]*1024**2:
        raise ValueError("finite-size bootstrap and input-array memory exceed max_memory_mb before allocation")
    return estimate


def _linear_fit(design,y,replicas,covariance):
    if any(not np.all(np.isfinite(a)) for a in (design,y,replicas,covariance)):
        return {"valid":False,"reason":"nonfinite fit design or statistics; parameters unidentifiable"}
    eigen,vectors=np.linalg.eigh(covariance)
    if not np.all(np.isfinite(eigen)) or eigen[-1]<=0:
        return {"valid":False,"reason":"nonpositive data covariance","covariance_rank":0}
    keep=eigen>eigen[-1]*1e-10
    rank=int(keep.sum())
    diagnostic={"covariance_rank":rank,"degrees_of_freedom":rank-design.shape[1],
                "data_covariance":covariance.tolist()}
    # Do not hide residuals in null-covariance directions by pseudoinversion.
    if rank<len(y): return {**diagnostic,"valid":False,"reason":"data covariance is rank deficient"}
    whitening=(vectors[:,keep]/np.sqrt(eigen[keep])).T
    weighted=whitening@design
    norms=np.linalg.norm(weighted,axis=0)
    if np.any(norms==0): return {**diagnostic,"valid":False,"reason":"unidentifiable zero design column"}
    normalized=weighted/norms
    singular=np.linalg.svd(normalized,compute_uv=False)
    condition=float(singular[0]/singular[-1]) if singular[-1]>0 else float("inf")
    if condition>1e8 or rank<=design.shape[1]:
        return {**diagnostic,"valid":False,"reason":"unidentifiable or insufficient fit rank","design_condition":condition}
    transform=np.linalg.pinv(normalized)@whitening/norms[:,None]
    coefficients=transform@y
    sampled=replicas@transform.T
    residual=whitening@(y-design@coefficients)
    statistic=float(residual@residual)
    return {**diagnostic,"valid":True,"design_condition":condition,"chi_squared":statistic,
        "p_value":float(chi2.sf(statistic,rank-design.shape[1])),"coefficients":coefficients,
        "sampled_coefficients":sampled,"residuals":(y-design@coefficients).tolist(),
        "goodness_scope":"asymptotic Gaussian block errors; covariance estimated from bootstrap"}


def _scaling_fit(lengths,temperatures,binder,replicas,settings):
    reference_length=float(min(lengths));reference_temperature=float(np.mean(settings["temperature_window"]))
    x=(lengths/reference_length)**(1/settings["nu"])
    z=(lengths/reference_length)**(-settings["omega"])
    design=np.column_stack([np.ones(len(x)),(temperatures-reference_temperature)*x,x,z])
    # Sampler provenance requires independent T/size runs. The off-diagonal
    # covariance is exactly zero at the sampling-design level for these data.
    covariance=np.diag(np.var(replicas,axis=0,ddof=1))
    fit=_linear_fit(design,binder,replicas,covariance)
    if not fit["valid"]: return fit,None
    coefficients=fit.pop("coefficients");sampled=fit.pop("sampled_coefficients")
    slope=sampled[:,1]
    if coefficients[1]==0 or np.any(slope==0):
        return {**fit,"valid":False,"reason":"zero temperature slope cannot identify critical temperature"},None
    critical=reference_temperature-coefficients[2]/coefficients[1]
    samples=reference_temperature-sampled[:,2]/slope
    transformed=np.column_stack([sampled[:,0],samples,slope,sampled[:,3]])
    names=["binder_at_criticality","critical_temperature","temperature_slope","correction_amplitude"]
    values=[coefficients[0],critical,coefficients[1],coefficients[3]]
    fit.update(parameters={name:_parameter(value,transformed[:,i]) for i,(name,value) in enumerate(zip(names,values))},
        parameter_order=names,parameter_covariance=np.cov(transformed,rowvar=False).tolist(),
        reference_length=reference_length,reference_temperature=reference_temperature,
        slope_identifiable=bool(abs(coefficients[1])>3*np.std(slope,ddof=1) and not (_interval(slope)[0]<=0<=_interval(slope)[1])),
        form="U=Ustar+a*(T-Tc)*(L/Lref)^(1/nu)+b*(L/Lref)^(-omega)")
    return fit,samples


def _crossings(temperatures,left,right):
    delta=left-right
    candidates=[]
    for i in range(len(temperatures)-1):
        if delta[i]==delta[i+1]==0: return None
        if delta[i]==0: candidates.append(float(temperatures[i]))
        if delta[i]*delta[i+1]<0:
            candidates.append(float(temperatures[i]+(temperatures[i+1]-temperatures[i])*delta[i]/(delta[i]-delta[i+1])))
    if delta[-1]==0: candidates.append(float(temperatures[-1]))
    unique=sorted(set(candidates))
    return unique[0] if len(unique)==1 else None


def _drift_fit(lengths,temperatures,binder,replicas,settings):
    pairs=list(zip(range(len(lengths)-1),range(1,len(lengths))))
    measured=[_crossings(temperatures,binder[i],binder[j]) for i,j in pairs]
    base={"size_pairs":[[float(lengths[i]),float(lengths[j])] for i,j in pairs],
          "pair_selection":"adjacent sizes; full shared-size covariance retained",
          "crossings":measured,"interpolation":"linear within measured temperature brackets"}
    if any(value is None for value in measured):
        return {**base,"valid":False,"reason":"missing or ambiguous crossing in fit window"},None,None
    rows=[];indices=[]
    for ri,replica in enumerate(replicas):
        crossing=[_crossings(temperatures,replica[i],replica[j]) for i,j in pairs]
        if all(value is not None for value in crossing): rows.append(crossing);indices.append(ri)
    fraction=len(rows)/len(replicas)
    base["successful_replica_fraction"]=fraction
    if len(rows)<100:
        return {**base,"valid":False,"reason":"too few joint crossing replicas"},None,None
    rows=np.asarray(rows)
    nu,omega=settings["nu"],settings["omega"]
    x=np.asarray([(lengths[i]**(-omega)-lengths[j]**(-omega))/
        (lengths[j]**(1/nu)-lengths[i]**(1/nu)) for i,j in pairs])
    # Normalize only the amplitude column, retaining Tc as the x=0 intercept.
    scale=float(np.max(abs(x)))
    fit=_linear_fit(np.column_stack([np.ones(len(x)),x/scale]),np.asarray(measured),rows,np.cov(rows,rowvar=False))
    fit={**base,**fit,"drift_coordinate":x.tolist(),"drift_column_scale":scale,
        "form":"Tcross(L1,L2)=Tc+A*(L1^(-omega)-L2^(-omega))/(L2^(1/nu)-L1^(1/nu))"}
    if not fit["valid"]: return fit,None,None
    coeff=fit.pop("coefficients");sampled=fit.pop("sampled_coefficients")
    sampled[:,1]/=scale;coeff[1]/=scale
    fit.update(parameters={"critical_temperature":_parameter(coeff[0],sampled[:,0]),
                           "drift_amplitude":_parameter(coeff[1],sampled[:,1])},
        parameter_order=["critical_temperature","drift_amplitude"],
        parameter_covariance=np.cov(sampled,rowvar=False).tolist(),
        uncertainty_scope="joint moment-block bootstrap; conditional on finding each selected crossing")
    return fit,sampled[:,0],np.asarray(indices)


def analyze_finite_size(sizes,request):
    settings=scaling_settings(request)
    estimate=_resource_preflight(sizes,settings)
    selected,provenance=_comparison(sizes,settings)
    result={"schema_version":"finite-size-scaling/v1","status":"inconclusive",
        "settings":settings,"comparison_provenance":provenance,
        "selected_shapes":[size["supercell_shape"] for _,size in selected],
        "failure_reasons":[],"critical_temperature_certified":False,
        "claim_scope":"conditional on the explicit exponents, scaling form, selected sizes and temperature window",
        "limitations":["Scaling corrections beyond the chosen ansatz and exponent uncertainty are not included.",
            "Bootstrap statistical errors do not remove finite-size or temperature-interpolation bias.",
            "Passing diagnostics is conditional evidence, not proof of a universality class or transition."]}
    failures=result["failure_reasons"]
    if len(selected)<4:
        failures.append("at least four comparable sizes in the selected window are required");return result
    rows_by_size=[];temperatures=None;seeds=set();blocks=[]
    for length,size in selected:
        rows=sorted([r for r in size.get("grid",[]) if settings["temperature_window"][0]<=r["temperature"]<=settings["temperature_window"][1]],key=lambda r:r["temperature"])
        ts=[positive(row["temperature"],"temperature") for row in rows]
        if len(set(ts))!=len(ts): raise ValueError("duplicate temperatures")
        if temperatures is None: temperatures=ts
        if ts!=temperatures: raise ValueError("sizes must share the measured temperature grid in the fit window")
        if any(row.get("diagnostics",{}).get("passed") is not True or
                ("equilibration" in row and row["equilibration"].get("certified") is not True) for row in rows):
            failures.append("sampling diagnostics failed within selected size/temperature window")
        rows_by_size.append(rows)
    if failures: return result
    if len(temperatures)<5:
        failures.append("at least five temperatures are required for window stability checks");return result
    for rows in rows_by_size:
        for row in rows:
            data=row.get("resampling",{})
            if (data.get("schema_version")!="mc-independent-blocks/v1" or
                data.get("columns")!=["order_squared","order_fourth"] or data.get("normalization")!="per measured site"):
                raise ValueError("compatible independent moment-block provenance required")
            integer(data.get("block_size_samples"),"block_size_samples",1)
            chains=data.get("chains",[])
            if len(chains)<2: raise ValueError("at least two independent chains required")
            arrays=[]
            for chain in chains:
                seed=integer(chain.get("seed"),"chain seed")
                if seed in seeds: raise ValueError("reused chain seed across sizes or temperatures violates independent-point provenance")
                seeds.add(seed)
                array=np.asarray(chain.get("means"),float)
                if array.ndim!=2 or array.shape[1]!=2 or len(array)<8 or not np.all(np.isfinite(array)) or np.any(array<0):
                    raise ValueError("at least eight finite nonnegative moment blocks per chain required")
                if np.any(array[:,0]>np.sqrt(array[:,1])*(1+64*np.finfo(float).eps)):
                    raise ValueError("moment blocks violate the fourth-moment Jensen inequality")
                arrays.append(array)
            means=np.concatenate(arrays).mean(axis=0)
            if means[0]==0:
                failures.append("zero order moment leaves the Binder cumulant undefined");return result
            value=1-means[1]/(3*means[0]**2)
            reported=row.get("binder_cumulant")
            reported=reported.get("value") if isinstance(reported,dict) else reported
            if reported is None or not np.isclose(value,reported,rtol=1e-10,atol=1e-12):
                raise ValueError("reported Binder value disagrees with retained moment blocks")
            blocks.append(arrays)
    npoints=len(blocks);replicates=settings["bootstrap_samples"]
    rng=np.random.default_rng(settings["seed"])
    binder=[];sampled=[]
    for chains in blocks:
        total=sum(len(c) for c in chains)
        mean=sum(c.sum(axis=0) for c in chains)/total
        boot=sum(c[rng.integers(len(c),size=(replicates,len(c)))].sum(axis=1) for c in chains)/total
        if np.any(boot[:,0]==0):
            failures.append("bootstrap includes zero order moment; Binder ratio is unresolved");return result
        binder.append(1-mean[1]/(3*mean[0]**2))
        sampled.append(1-boot[:,1]/(3*boot[:,0]**2))
    binder=np.asarray(binder);sampled=np.asarray(sampled).T
    lengths=np.asarray([length for length,_ in selected],float)
    temperature=np.asarray(temperatures)
    lgrid=np.repeat(lengths,len(temperature));tgrid=np.tile(temperature,len(lengths))
    fit,tc=_scaling_fit(lgrid,tgrid,binder,sampled,settings)
    result["scaling_fit"]=fit
    if not fit["valid"]: failures.append(fit["reason"])
    else:
        if not fit["slope_identifiable"]: failures.append("temperature slope cannot identify critical temperature")
        if fit["p_value"]<.01: failures.append("scaling fit fails goodness-of-fit threshold")
        ci=fit["parameters"]["critical_temperature"]["confidence_interval"]
        if ci[0]<settings["temperature_window"][0] or ci[1]>settings["temperature_window"][1]:
            failures.append("critical-temperature interval extends outside the fitted temperature window")
    drift,drift_tc,indices=_drift_fit(lengths,temperature,binder.reshape(len(lengths),-1),
        sampled.reshape(replicates,len(lengths),-1),settings)
    result["crossing_drift_fit"]=drift
    if not drift["valid"]: failures.append(drift["reason"])
    else:
        if drift["successful_replica_fraction"]<.95: failures.append("crossing bootstrap success fraction below 0.95")
        if drift["p_value"]<.01: failures.append("crossing drift fails goodness-of-fit threshold")
        if tc is not None:
            difference=drift_tc-tc[indices]
            error=float(np.std(difference,ddof=1))
            observed=drift["parameters"]["critical_temperature"]["value"]-fit["parameters"]["critical_temperature"]["value"]
            if abs(observed)>3*max(error,1e-14): failures.append("scaling and crossing-drift critical temperatures disagree")
            result["fit_agreement"]={"difference":observed,"paired_bootstrap_stderr":error}
    stability=[]
    for label,mask in (("drop_smallest_size",lgrid>min(lengths)),
                       ("trim_temperature_endpoints",(tgrid>min(temperature))&(tgrid<max(temperature)))):
        altered,altered_tc=_scaling_fit(lgrid[mask],tgrid[mask],binder[mask],sampled[:,mask],settings)
        passed=False;difference=error=None
        if altered["valid"] and tc is not None:
            difference=altered["parameters"]["critical_temperature"]["value"]-fit["parameters"]["critical_temperature"]["value"]
            error=float(np.std(altered_tc-tc,ddof=1))
            passed=bool(altered["slope_identifiable"] and altered["p_value"]>=.01 and abs(difference)<=3*max(error,1e-14))
        stability.append({"variation":label,"passed":passed,"fit":altered,
                          "critical_temperature_change":difference,"paired_bootstrap_stderr":error})
    result["stability"]={"passed":all(s["passed"] for s in stability),"checks":stability}
    if not result["stability"]["passed"]: failures.append("size/window stability is not established")
    result["resampling"]={"unit":"independent within-chain blocks","replicas":replicates,"seed":settings["seed"],
        "point_count":npoints,"estimated_workspace_bytes":estimate,"confidence_method":"95% percentile bootstrap",
        "source_digest":digest([row["resampling"] for rows in rows_by_size for row in rows])}
    result["status"]="inconclusive" if failures else "ok"
    result["critical_temperature_estimated"]=not failures
    return result
