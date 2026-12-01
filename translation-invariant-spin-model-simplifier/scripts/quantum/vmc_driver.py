"""netket VMC backend driver — stage E.

Mirrors the DMRG/Sunny driver contract: probe the dedicated interpreter
(``.venv-netket``), fail closed with ``backend-not-connected`` when netket
cannot be reached, never fall back silently. The heavy lifting lives in
``run_vmc_netket.py``; this module compiles the opsum payload (shared with
the DMRG route), manages the subprocess, and maps the result onto the
solver response conventions.

Under-optimization is an alarm, not a detail: when the final energy variance
exceeds the tolerance the response is ``inconclusive`` with an explicit
blocker. Optional cross-validation against exact diagonalization
(``crosscheck: true``) reports ``cross_method_inconsistent`` on disagreement
beyond 3 sigma of the Monte Carlo error bar.

Task entry: ``solve_quantum_vmc(system, request)`` (workflow dispatch).
"""

import json
import os
import math
import subprocess
import tempfile
from pathlib import Path

from quantum.ed_solver import solve_quantum_low_energy
from quantum.mpo_compiler import compile_opsum, retained_operator_spec
from quantum.retained_operators import compile_retained_operators, integer, positive
from common.physical_observables import PHYSICAL_NAMES, prepare_physical_measurement, summarize_physical_measurements

_SCRIPT_DIR = Path(__file__).resolve().parent
_VMC_SCRIPT = _SCRIPT_DIR / "run_vmc_netket.py"
_PROJECT_ROOT = _SCRIPT_DIR.parents[1]
_VENV = _PROJECT_ROOT / ".venv-netket"
_VENV_PYTHON = Path(os.environ.get("SPINFORGE_NETKET_PYTHON",str(_VENV / "bin" / "python")))

_CONTRACT = "vmc_ground_state/v1"

# Cross-validation is exact only up to this size (dense ED).
_CROSSCHECK_MAX_SITES = None  # selected ED space is checked against its memory budget

_NETKET_VERSION_CACHE = None

_RETAINED_SETTINGS = {
    "supercell_shape", "boundary", "backend", "seed", "max_memory_mb", "observables",
    "spin", "spin_length", "sz_total", "momentum", "compare_sectors", "ansatz",
    "rbm_alpha", "vmc_sampler", "vmc_exact_threshold", "vmc_n_iter", "vmc_n_samples",
    "vmc_final_samples", "vmc_n_chains", "vmc_learning_rate", "vmc_sr_diag_shift",
    "vmc_variance_tol", "vmc_timeout_seconds", "crosscheck", "crosscheck_tolerance",
    "observable_momenta",
}


def compile_retained_vmc(model, request):
    """Finite-graph full local operators; no spin mapping or ED size restriction."""
    unknown = set(request) - _RETAINED_SETTINGS
    if unknown:
        raise ValueError("unsupported retained-local VMC settings: " + ",".join(sorted(unknown)))
    if any(request.get(k) is not None for k in ("spin", "spin_length", "sz_total", "momentum")) or request.get("compare_sectors"):
        raise ValueError("retained-local VMC needs an explicit charge/spin representation; none is inferred")
    requested = request.get("observables", True)
    if not isinstance(requested, bool) and (not isinstance(requested, (list, tuple)) or
            any(k not in {"local_density_matrices"} | PHYSICAL_NAMES for k in requested)):
        raise ValueError("retained-local observable operator required or unsupported")
    if request.get("ansatz", "rbm") not in {"rbm", "rbm_multival"}:
        raise ValueError("retained-local ansatz must be rbm or rbm_multival (complex multivalue RBM)")
    choice = request.get("vmc_sampler", "auto")
    if choice not in {"auto", "full_sum", "metropolis", "exact"}:
        raise ValueError("vmc_sampler must be auto, full_sum, metropolis, or exact")
    if not isinstance(request.get("crosscheck", False), bool):
        raise ValueError("crosscheck must be boolean")
    for key, default in (("rbm_alpha", 2), ("vmc_exact_threshold", 20000),
                         ("vmc_n_iter", 300), ("vmc_n_samples", 2048),
                         ("vmc_final_samples", 8192), ("vmc_n_chains", 16)):
        integer(request.get(key, default), key, 1)
    integer(request.get("seed", 0), "seed")
    for key, default in (("vmc_learning_rate", .02), ("vmc_sr_diag_shift", .01),
                         ("vmc_variance_tol", 1e-3),
                         ("crosscheck_tolerance", 1e-6)):
        positive(request.get(key, default), key)
    if request.get("vmc_timeout_seconds") is not None:
        positive(request["vmc_timeout_seconds"],"vmc_timeout_seconds")
    memory = positive(request.get("max_memory_mb", 512), "max_memory_mb") * 1024 ** 2
    operators = compile_retained_operators(model, request.get("supercell_shape"),
        boundary=request.get("boundary", "periodic"), max_memory_mb=memory / 1024 ** 2)
    n, d = operators.site_count, operators.local_dimension
    threshold = int(request.get("vmc_exact_threshold", 20000))
    # Do not exponentiate an unbounded user-supplied size or call n_states on
    # Hilbert spaces too large to enumerate. Sampling needs neither operation.
    enumerable = n <= threshold.bit_length() and d ** n <= threshold
    if choice == "auto":
        choice = "full_sum" if enumerable else "metropolis"
    if choice in {"full_sum", "exact"}:
        if n*math.log(d)>math.log(max(memory/(64*n),1)):
            raise ValueError("enumeration workspace exceeds max_memory_mb")
        if "vmc_exact_threshold" in request and d**n>threshold:
            raise ValueError("enumeration workspace exceeds the user's vmc_exact_threshold")
    n_inputs = n * d
    hidden = int(request.get("rbm_alpha", 2)) * n_inputs
    parameters = (n_inputs + 1) * hidden + n_inputs
    states = d ** n if choice in {"full_sum", "exact"} else 0
    chains = 1 if choice == "exact" else int(request.get("vmc_n_chains", 16))
    batch = max(int(request.get("vmc_n_samples", 2048)),
                int(request.get("vmc_final_samples", 8192)))
    batch = math.ceil(batch / chains) * chains
    if choice == "full_sum":
        batch = states
    # Matrix-free QGT is selected explicitly in the worker. Include neural
    # activations, connected configurations, and (for full sums) sparse H.
    connectivity = sum(d ** len(sites) for sites, _ in operators.terms) + 1
    estimated = (operators.estimated_operator_bytes + 256 * parameters +
                 64 * batch * (n_inputs + hidden + connectivity * n) +
                 64 * min(batch, 128) * connectivity * (n_inputs + hidden) +
                 64 * states * (n + connectivity))
    if choice == "exact":
        # ExactSampler resets its PDF through an unchunked nk.nn.to_array;
        # MCState.chunk_size does not bound this separate enumeration.
        estimated += 64 * states * (n_inputs + hidden)
    if estimated > memory:
        raise ValueError("retained-local VMC workspace exceeds max_memory_mb before allocation")
    physical = prepare_physical_measurement(model, {**request, "max_memory_mb": (memory - estimated) / 1024 ** 2})
    if physical:
        estimated += physical["estimated_workspace_bytes"]
        query_connections = max(d ** len(q["sites"]) for q in physical["queries"])
        estimated += (64 * states if choice == "full_sum" else
                      64 * batch * query_connections * n +
                      64 * min(batch, 128) * query_connections * (n_inputs + hidden))
        if estimated > memory:
            raise ValueError("retained-local VMC physical measurement workspace exceeds max_memory_mb")
    spec = retained_operator_spec(operators, list(range(n)), "finite_periodic_graph")
    spec.update(estimated_workspace_bytes=estimated, units=model.get("units", {}),
                vmc_sampler=choice, variational_parameter_count=parameters, physical_measurement=physical)
    return spec


def _not_connected(detail):
    return {
        "status": "backend-not-connected",
        "backend": {"name": "netket", "mode": "VMC"},
        "blocker": detail,
        "limitations": ["VMC backend requires the .venv-netket interpreter "
                        "with netket installed; no silent fallback to another "
                        "backend."],
    }


def _probe_netket():
    """(python_path, available, detail). Version probe is cached per process."""
    global _NETKET_VERSION_CACHE
    if not _VENV_PYTHON.is_file():
        return (None, False, "netket venv missing: %s (create with "
                "`python3.11 -m venv %s && %s -m pip install netket`)"
                % (_VENV, _VENV, _VENV_PYTHON))
    if _NETKET_VERSION_CACHE is None:
        try:
            completed = subprocess.run(
                [str(_VENV_PYTHON), "-c",
                 "import netket, jax; print(netket.__version__ + ' / jax ' "
                 "+ jax.__version__)"],
                capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            return (str(_VENV_PYTHON), False, "netket import probe timed out")
        if completed.returncode != 0:
            return (str(_VENV_PYTHON), False,
                    "netket import failed: " + completed.stderr.strip()[-500:])
        _NETKET_VERSION_CACHE = completed.stdout.strip()
    return (str(_VENV_PYTHON), True, _NETKET_VERSION_CACHE)


def _spin_index_workspace(n,d,sz_total,memory):
    """NetKet 3.x constrained-sum index peak, before any enumeration.

    Its index first enumerates combinations of bounded-occupation slots and
    gathers a (combinations, particles, sites) temporary, then deduplicates.
    The final sector dimension alone is not a storage bound.
    """
    if sz_total is None:
        return 0
    particles=int(round(n*(d-1)/2-float(sz_total)))  # descending physical-m basis
    if particles==0:
        return 128*n
    slots=n*(d-1)
    unit=32*(particles*n+particles+2*n+4)
    generic_count=d**n
    generic_bytes=64*generic_count*(n+2)
    copies=1
    k=min(particles,slots-particles)
    for i in range(1,k+1):
        copies=copies*(slots-k+i)//i
        if copies>=generic_count:
            return generic_bytes  # NetKet selects its generic index on a tie, too
        if copies*unit>memory and generic_bytes>memory:
            return int(memory)+1  # an early lower bound already exceeds budget
    return 16*n*n*(d-1)+copies*unit


def compile_spin_vmc(system,request):
    """Same complete spin operators, with sampling-specific resource checks."""
    from quantum.ed_sectors import basis_dimension
    spec=compile_opsum(system,float(request["spin"]),request)
    n,d=spec["site_count"],spec["local_dim"]
    memory=positive(request.get("max_memory_mb",512),"max_memory_mb")*1024**2
    choice=request.get("vmc_sampler","auto")
    automatic=choice=="auto"
    if choice not in {"auto","exact","full_sum","metropolis"}:
        raise ValueError("vmc_sampler must be auto, exact, full_sum or metropolis")
    threshold=integer(request.get("vmc_exact_threshold",20000),"vmc_exact_threshold",1)
    dimension=basis_dimension(n,float(request["spin"]),request.get("sz_total"))
    index_bytes=0
    fallback=None
    if choice=="auto":
        choice="exact" if dimension<=threshold else "metropolis"
    if choice in {"full_sum","exact"}:
        if dimension>memory/max(64*n,1):
            raise ValueError("VMC enumeration workspace exceeds max_memory_mb")
        if "vmc_exact_threshold" in request and dimension>threshold:
            raise ValueError("VMC enumeration exceeds the user's vmc_exact_threshold")
        index_bytes=_spin_index_workspace(n,d,request.get("sz_total"),memory)
        if index_bytes>memory:
            if automatic:
                choice,index_bytes,fallback="metropolis",0,"exact-sampler index workspace exceeds max_memory_mb"
            else:
                raise ValueError("NetKet constrained index enumeration workspace exceeds max_memory_mb")
    alpha=integer(request.get("rbm_alpha",2),"rbm_alpha",1)
    ansatz=request.get("ansatz","rbm")
    if ansatz not in {"rbm","rbm_multival","jastrow"}:
        raise ValueError("unknown VMC ansatz")
    inputs=n*d if ansatz=="rbm_multival" else n
    hidden=alpha*inputs
    parameters=(inputs+1)*hidden+inputs if ansatz!="jastrow" else n*n
    batch=max(integer(request.get("vmc_n_samples",2048),"vmc_n_samples",1),
              integer(request.get("vmc_final_samples",8192),"vmc_final_samples",1))
    chains=integer(request.get("vmc_n_chains",16),"vmc_n_chains",1)
    batch=math.ceil(batch/chains)*chains
    integer(request.get("vmc_n_iter",300),"vmc_n_iter",1)
    states=dimension if choice in {"full_sum","exact"} else 0
    if choice=="full_sum":
        batch=states
    connectivity=1+len(spec["bonds"])*d*d
    estimate=(index_bytes+192*d*d+96*len(spec["bonds"])*d**4+256*parameters+
        64*batch*(inputs+hidden+connectivity*n)+64*min(batch,128)*connectivity*(inputs+hidden)+
        64*states*(n+connectivity)+(64*states*(inputs+hidden) if choice=="exact" else 0))
    if request.get("observables",True):
        estimate+=1024*n*n
    if estimate>memory:
        if automatic and choice in {"full_sum","exact"}:
            result=compile_spin_vmc(system,{**request,"vmc_sampler":"metropolis"})
            result["sampling_selection_reason"]="exact-sampler workspace exceeds max_memory_mb"
            return result
        raise ValueError("spin VMC workspace exceeds max_memory_mb before allocation")
    spec.update(vmc_sampler=choice,estimated_workspace_bytes=estimate,
                estimated_index_workspace_bytes=index_bytes,sampling_selection_reason=fallback)
    return spec


def _crosscheck(system, spin, energy_per_site, energy_stderr, n_sites,request=None):
    """Exact-diagonalization reference comparison (small systems only)."""
    request=request or {}
    try:
        reference = solve_quantum_low_energy(system, {
            "spin": spin, "eigenvalues": 1, "observables": [],
            "sz_total":request.get("sz_total"),"max_memory_mb":request.get("max_memory_mb",512)})
    except (ValueError,MemoryError) as exc:
        return {"consistent":None,"blocker":"reference ED unavailable: "+str(exc)}
    if reference.get("status") != "ok":
        return {"consistent": None,
                "blocker": "reference ED unavailable: "
                           + str(reference.get("blocker"))}
    ref_e = float(reference["energy_per_site"])
    delta = energy_per_site - ref_e
    sigma = max(float(energy_stderr or 0.0) / n_sites, 1e-12)
    z_score = abs(delta) / sigma
    # Jastrow/RBM are variational: E_vmc >= E_exact must hold; a significant
    # undershoot signals a bug rather than noise.
    consistent = (z_score < 3.0) and (delta > -3.0 * sigma)
    return {
        "reference_method": "exact-diagonalization",
        "reference_energy_per_site": ref_e,
        "delta_per_site": delta,
        "z_score": z_score,
        "consistent": bool(consistent),
    }


def _retained_crosscheck(model, request, energy_per_site, energy_stderr, n_sites):
    from quantum.retained_ed import prepare_retained_ed, solve_retained_low_energy
    settings = {"supercell_shape": request["supercell_shape"], "eigenvalues": 1,
                "observables": False, "max_memory_mb": request.get("max_memory_mb", 512)}
    try:
        prepare_retained_ed(model, settings)
        reference = solve_retained_low_energy(model, settings)
    except (ValueError, TypeError) as exc:
        return {"consistent": None, "blocker": "reference ED unavailable: " + str(exc)}
    if reference.get("status") != "ok":
        return {"consistent": None, "blocker": "reference ED unavailable: " + str(reference.get("blocker"))}
    ref_e = float(reference["energy_per_site"])
    delta = energy_per_site - ref_e
    sigma = energy_stderr / n_sites
    tolerance = max(float(request.get("crosscheck_tolerance", 1e-6)), 3 * sigma)
    return {"reference_method": "exact-diagonalization", "reference_energy_per_site": ref_e,
            "delta_per_site": delta, "energy_stderr_per_site": sigma,
            "absolute_tolerance_per_site": tolerance,
            "z_score": abs(delta) / sigma if sigma > 0 else None,
            "consistent": bool(abs(delta) <= tolerance)}


def solve_quantum_vmc(system, request):
    """Complex variational state of the supplied complete finite Hamiltonian."""
    retained = isinstance(system, dict) and system.get("schema_version") == "canonical-hamiltonian/v1"
    spin = None if retained else float(request["spin"])
    python_path, netket_ok, detail = _probe_netket()
    if not netket_ok:
        return _not_connected(detail)

    try:
        spec = compile_retained_vmc(system, request) if retained else compile_spin_vmc(system,request)
    except ValueError as exc:
        return {"status": "invalid_request", "task": "quantum_vmc_ground_state",
                "blocker": str(exc)}
    n = spec["site_count"]
    ansatz = "rbm_multival" if retained else str(request.get("ansatz", "rbm"))
    spec["parameters"] = {
        "ansatz": ansatz,
        "rbm_alpha": int(request.get("rbm_alpha", 2)),
        "sampler": spec.get("vmc_sampler", str(request.get("vmc_sampler", "auto"))),
        "exact_threshold": int(request.get("vmc_exact_threshold", 20000)),
        "n_iter": int(request.get("vmc_n_iter", 300)),
        "n_samples": int(request.get("vmc_n_samples", 2048)),
        "final_samples": int(request.get("vmc_final_samples", 8192)),
        "n_chains": int(request.get("vmc_n_chains", 16)),
        "learning_rate": float(request.get("vmc_learning_rate", 0.02)),
        "sr_diag_shift": float(request.get("vmc_sr_diag_shift", 0.01)),
        # Per-site variance budget: a converged RBM/Jastrow optimum reaches
        # ~1e-4..1e-3 per site; anything larger is under-optimized.
        "variance_tol": float(request.get("vmc_variance_tol", 1e-3)) * n,
        "seed": int(request.get("seed", 0)),
        "observables": (request.get("observables", True) is True or
                        "local_density_matrices" in (request.get("observables") or []))
                       if retained else bool(request.get("observables", True)),
    }

    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8",
                                     delete=False) as handle:
        payload_path = Path(handle.name)
        json.dump(spec, handle)
    timeout = None if request.get("vmc_timeout_seconds") is None else positive(request["vmc_timeout_seconds"],"vmc_timeout_seconds")
    try:
        completed = subprocess.run([python_path, str(_VMC_SCRIPT),
                                    str(payload_path)],
                                   capture_output=True, text=True,
                                   timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"status": "inconclusive",
                "backend": {"name": "netket", "mode": "VMC"},
                "blocker": "vmc subprocess exceeded timeout_seconds=%g" % timeout}
    if completed.returncode != 0:
        return {"status": "error",
                "backend": {"name": "netket", "mode": "VMC"},
                "error": {"code": "vmc-subprocess-failed",
                          "message": completed.stderr.strip()[-2000:]}}
    result = json.loads(completed.stdout.strip().splitlines()[-1])

    variance = float(result["variance"])
    converged = bool(result["converged"])
    energy_per_site = float(result["energy_per_site"])
    energy_stderr = float(result.get("energy_stderr") or 0.0)

    crosscheck = None
    blocker = None
    if request.get("crosscheck", False):
        crosscheck = (_retained_crosscheck(system, request, energy_per_site, energy_stderr, n)
                      if retained else _crosscheck(system, spin, energy_per_site, energy_stderr, n,request))
        if crosscheck and crosscheck.get("consistent") is False:
            blocker = ("cross_method_inconsistent: VMC E/N=%.10f vs ED "
                       "%.10f" % (energy_per_site, crosscheck["reference_energy_per_site"]))
    if not result["optimization_converged"]:
        blocker = ("under-optimized: final energy variance %.3e exceeds "
                   "variance_tol %.3e; increase vmc_n_iter or check the ansatz"
                   % (variance, spec["parameters"]["variance_tol"]))
    elif not result["sampling"]["convergence"]["verified"]:
        blocker = "sampling_not_converged: inspect chain agreement and effective sample count; increase sampling"
    elif not result["physical_sampling_verified"]:
        blocker = "physical_observable_sampling_not_converged: inspect each estimator's chain and effective-sample checks"

    observables = result.get("observables")
    physical = spec.get("physical_measurement")
    measured = result.get("physical_values", [])
    physical_result = summarize_physical_measurements(physical,
        [complex(z["real"], z["imag"]) for z in measured],
        state="optimized variational state; " + result["sampling"]["method"],
        standard_errors=result.get("physical_standard_errors")) if physical else None
    if physical_result:
        physical_result["sampling"] = {"verified": result["physical_sampling_verified"],
                                       "query_diagnostics": result["physical_sampling_checks"],
                                       "query_definition": "physical_measurement.queries in the saved input payload"}
    return {
        "status": "ok" if blocker is None else "inconclusive",
        "schema_version": _CONTRACT,
        "method": "vmc-netket-" + ansatz,
        "backend": {"name": "netket", "mode": "VMC",
                    "environment": str(_VENV_PYTHON.parent.parent),"python":str(_VENV_PYTHON), "versions": detail},
        **({"local_dimension": spec["local_dim"], "term_mapping": spec["term_mapping"],
            "onsite_term_count": spec["onsite_term_count"], "pair_term_count": spec["pair_term_count"],
            "estimated_workspace_bytes": spec["estimated_workspace_bytes"]} if retained else {"spin": spin}),
        "input_payload_path": str(payload_path),
        "supercell_shape": spec["supercell_shape"],
        "site_count": n,
        "conserve_sz": spec["conserve_sz"],
        "has_u1_symmetry":spec.get("has_u1_symmetry"),"sz_total":spec.get("sz_total"),
        "site_order":spec["mps_order"],
        "estimated_workspace_bytes":spec["estimated_workspace_bytes"],
        "ansatz": ansatz,
        "n_parameters": int(result.get("n_parameters", 0)),
        "energy": float(result["energy"]),
        "energy_per_site": energy_per_site,
        "energy_stderr": energy_stderr,
        "energy_stderr_per_site": energy_stderr / n,
        "sampling": result.get("sampling"),
        "converged": converged,
        "blocker": blocker,
        "claim_level": ("variational_upper_bound" if result["sampling"]["method"] == "full_sum"
                        else "variational_energy_estimate"),
        "convergence": {
            "variance": variance,
            "variance_tol": spec["parameters"]["variance_tol"],
            "optimization_converged": result["optimization_converged"],
            "sampling_verified": result["sampling"]["convergence"]["verified"],
            "physical_sampling_verified": result["physical_sampling_verified"],
            "energy_trajectory": result.get("energy_trajectory") or [],
            "criteria": {"variance": "variance < variance_tol", "sampling": result["sampling"]["convergence"]},
        },
        "observables": observables,
        "physical_observables": physical_result,
        "cross_validation": crosscheck,
        "parameters": spec["parameters"],
        "limitations": [
            "Variational finite-cluster result; no thermodynamic-limit or global-minimum certificate.",
            "The exact ansatz expectation is an upper bound; a sampled energy can fluctuate below it.",
            "Sampling error excludes variational bias. Small variance alone can also describe an excited state.",
        ],
        "warnings": ([] if blocker is None else [blocker]),
    }
