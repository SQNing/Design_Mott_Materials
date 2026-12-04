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
import numpy as np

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
    "rbm_alpha", "mlp_hidden_dims", "gcnn_layers", "gcnn_features", "vmc_restarts", "vmc_sampler", "vmc_exact_threshold",
    "vmc_n_iter", "vmc_n_samples", "vmc_final_samples", "vmc_n_chains",
    "vmc_learning_rate", "vmc_sr_diag_shift", "vmc_variance_tol", "vmc_timeout_seconds",
    "crosscheck", "crosscheck_tolerance", "observable_momenta",
    "charge_sectors", "symmetry_sector", "vmc_device", "require_gpu",
}

_RETAINED_ANSATZE = {"rbm", "rbm_multival", "mlp", "mlp_modphase", "rbm_modphase", "gcnn"}
_SPIN_ANSATZE = _RETAINED_ANSATZE | {"jastrow"}


def _compile_vmc_space_symmetry(sym_spec, terms, n, d, memory_mb):
    """Certify pure site-permutation spatial symmetry generators and build 1D character group table."""
    from quantum.discrete_sectors import parse_generators, certify_generators
    from research.contracts import restore_complex

    generators = parse_generators(sym_spec, n, d)
    certs = certify_generators(terms, d, generators)
    gen_chars = restore_complex(sym_spec.get("characters") or {})
    if not isinstance(gen_chars, dict):
        raise ValueError("VMC symmetry_sector characters must be a dict mapping generator names to unit-modulus 1D characters")
    parsed_gens = []
    for name, sites, local_perm, local_phases in generators:
        if not np.array_equal(local_perm, np.arange(d)) or np.max(abs(local_phases - 1.0)) > 1e-10:
            raise ValueError("VMC spatial symmetry projection currently supports pure site-permutation generators")
        chi = complex(gen_chars.get(name, 1.0))
        if not np.isfinite(chi.real) or not np.isfinite(chi.imag) or abs(abs(chi) - 1.0) > 1e-10:
            raise ValueError(f"VMC symmetry character for {name} must have unit modulus")
        parsed_gens.append((sites.astype(int), chi))

    # Build group closure of (site_perm, 1D character)
    max_order = sym_spec.get("max_group_order", 256)
    identity = tuple(range(n))
    elements = {identity: 1.0 + 0.0j}
    frontier = [identity]
    while frontier:
        nxt = []
        for perm in frontier:
            chi_a = elements[perm]
            for g_sites, chi_b in parsed_gens:
                prod = tuple(int(g_sites[perm[i]]) for i in range(n))
                chi_prod = chi_a * chi_b
                if prod in elements:
                    if abs(elements[prod] - chi_prod) > 1e-8:
                        raise ValueError("supplied 1D characters are inconsistent with the symmetry group relations")
                else:
                    elements[prod] = chi_prod
                    nxt.append(prod)
                    if max_order is not None and len(elements) > max_order:
                        raise ValueError(f"VMC symmetry group exceeds max_group_order={max_order}")
        frontier = nxt

    perms_list = [list(p) for p in elements.keys()]
    chars_list = [{"real": float(c.real), "imag": float(c.imag)} for c in elements.values()]
    return {
        "group_order": len(perms_list),
        "group_perms": perms_list,
        "group_chars": chars_list,
        "certificates": certs,
    }


def _find_valid_charge_states(n, d, charges, totals, max_states=32):
    """Find up to ``max_states`` valid product configurations in the target charge sector via DP."""
    k = len(charges)
    zero = (0,) * k
    suffix = [None] * (n + 1)
    suffix[n] = {zero}
    for i in range(n - 1, -1, -1):
        cur = set()
        for rem in suffix[i + 1]:
            for digit in range(d):
                cur.add(tuple(rem[a] + charges[a][i][digit] for a in range(k)))
        suffix[i] = cur
    if totals not in suffix[0]:
        raise ValueError("selected VMC charge sector is empty")
    found = []
    path = [0] * n
    def dfs(i, rem):
        if len(found) >= max_states:
            return
        if i == n:
            found.append(list(path))
            return
        for digit in range(d):
            nxt = tuple(rem[a] - charges[a][i][digit] for a in range(k))
            if nxt in suffix[i + 1]:
                path[i] = digit
                dfs(i + 1, nxt)
                if len(found) >= max_states:
                    return
    dfs(0, totals)
    return found


def compile_retained_vmc(model, request):
    """Finite-graph full local operators; supports open/periodic, general charges, and spatial symmetry."""
    unknown = set(request) - _RETAINED_SETTINGS
    if unknown:
        raise ValueError("unsupported retained-local VMC settings: " + ",".join(sorted(unknown)))
    if any(request.get(k) is not None for k in ("spin", "spin_length", "sz_total", "momentum")) or request.get("compare_sectors"):
        raise ValueError("retained-local VMC needs an explicit charge/spin representation; none is inferred")
    boundary = request.get("boundary", "periodic")
    if boundary not in {"periodic", "open"}:
        raise ValueError("VMC boundary must be periodic or open")
    requested = request.get("observables", True)
    if not isinstance(requested, bool) and (not isinstance(requested, (list, tuple)) or
            any(k not in {"local_density_matrices"} | PHYSICAL_NAMES for k in requested)):
        raise ValueError("retained-local observable operator required or unsupported")
    ansatz = request.get("ansatz", "rbm")
    if ansatz not in _RETAINED_ANSATZE:
        raise ValueError("retained-local ansatz must be one of: " + ", ".join(sorted(_RETAINED_ANSATZE)))
    choice = request.get("vmc_sampler", "auto")
    if choice not in {"auto", "full_sum", "metropolis", "exact"}:
        raise ValueError("vmc_sampler must be auto, full_sum, metropolis, or exact")
    if not isinstance(request.get("crosscheck", False), bool):
        raise ValueError("crosscheck must be boolean")
    for key, default in (("rbm_alpha", 2), ("vmc_restarts", 1), ("vmc_exact_threshold", 20000),
                         ("vmc_n_iter", 300), ("vmc_n_samples", 2048),
                         ("vmc_final_samples", 8192), ("vmc_n_chains", 16)):
        integer(request.get(key, default), key, 1)
    if "mlp_hidden_dims" in request:
        hd = request["mlp_hidden_dims"]
        if not isinstance(hd, (list, tuple)) or not hd or any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in hd):
            raise ValueError("mlp_hidden_dims must be a nonempty list of positive integers")
    integer(request.get("seed", 0), "seed")
    for key, default in (("vmc_learning_rate", .02), ("vmc_sr_diag_shift", .01),
                         ("vmc_variance_tol", 1e-3),
                         ("crosscheck_tolerance", 1e-6)):
        positive(request.get(key, default), key)
    if request.get("vmc_timeout_seconds") is not None:
        positive(request["vmc_timeout_seconds"],"vmc_timeout_seconds")
    memory = positive(request.get("max_memory_mb", 512), "max_memory_mb") * 1024 ** 2
    operators = compile_retained_operators(model, request.get("supercell_shape"),
        boundary=boundary, max_memory_mb=memory / 1024 ** 2)
    n, d = operators.site_count, operators.local_dimension
    charge_spec = None
    if request.get("charge_sectors") is not None:
        from quantum.product_sectors import charge_labels, certify_charges
        records = request["charge_sectors"]
        if not isinstance(records, list) or not records:
            raise ValueError("charge_sectors must be a nonempty list")
        charges, totals = charge_labels(records, n, d, operators.basis_count)
        certs = certify_charges(operators.terms, d, charges, records)
        init_states = _find_valid_charge_states(n, d, charges, totals, max_states=max(32, int(request.get("vmc_n_chains", 16))))
        charge_spec = {
            "names": [r["name"] for r in records],
            "totals": list(totals),
            "charge_tables": charges,
            "certificates": certs,
            "initial_states": init_states,
        }
    space_sym = None
    if request.get("symmetry_sector") is not None:
        space_sym = _compile_vmc_space_symmetry(request["symmetry_sector"], operators.terms, n, d, memory / 1024 ** 2)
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
    physical = prepare_physical_measurement(model, {**request, "max_memory_mb": (memory - estimated) / 1024 ** 2}) if boundary == "periodic" else None
    if physical:
        estimated += physical["estimated_workspace_bytes"]
        query_connections = max(d ** len(q["sites"]) for q in physical["queries"])
        estimated += (64 * states if choice == "full_sum" else
                      64 * batch * query_connections * n +
                      64 * min(batch, 128) * query_connections * (n_inputs + hidden))
        if estimated > memory:
            raise ValueError("retained-local VMC physical measurement workspace exceeds max_memory_mb")
    spec = retained_operator_spec(operators, list(range(n)), "finite_" + boundary + "_graph")
    spec.update(estimated_workspace_bytes=estimated, units=model.get("units", {}),
                boundary=boundary, charge_symmetry=charge_spec, space_symmetry=space_sym,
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
    if ansatz not in _SPIN_ANSATZE:
        raise ValueError("unknown VMC ansatz")
    integer(request.get("vmc_restarts",1),"vmc_restarts",1)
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


def _vmc_device(request):
    device = str(request.get("vmc_device", "auto"))
    if device not in ("auto", "cpu", "gpu"):
        raise ValueError("vmc_device must be 'auto', 'cpu' or 'gpu'")
    return device


def _gpu_available(python_path):
    """Ask the NetKet/JAX interpreter which device platforms it sees."""
    try:
        completed = subprocess.run(
            [python_path, "-c",
             "import jax; print(','.join(sorted({d.platform for d in jax.devices()})))"],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False
    if completed.returncode != 0:
        return False
    platforms = {part.strip() for part in completed.stdout.strip().split(",") if part.strip()}
    return "gpu" in platforms


def solve_quantum_vmc(system, request):
    """Complex variational state of the supplied complete finite Hamiltonian."""
    retained = isinstance(system, dict) and system.get("schema_version") == "canonical-hamiltonian/v1"
    spin = None if retained else float(request["spin"])
    python_path, netket_ok, detail = _probe_netket()
    if not netket_ok:
        return _not_connected(detail)
    try:
        device = _vmc_device(request)
    except ValueError as exc:
        return {"status": "invalid_request", "task": "quantum_vmc_ground_state",
                "blocker": str(exc)}
    if bool(request.get("require_gpu", False)) and not _gpu_available(python_path):
        return {"status": "gpu-unavailable", "task": "quantum_vmc_ground_state",
                "backend": {"name": "netket", "mode": "VMC"},
                "blocker": "require_gpu requested but JAX reports no GPU device; "
                           "run on a GPU host or drop require_gpu"}

    try:
        spec = compile_retained_vmc(system, request) if retained else compile_spin_vmc(system,request)
    except ValueError as exc:
        return {"status": "invalid_request", "task": "quantum_vmc_ground_state",
                "blocker": str(exc)}
    n = spec["site_count"]
    requested_ansatz = str(request.get("ansatz", "rbm"))
    ansatz = "rbm_multival" if (retained and requested_ansatz == "rbm") else requested_ansatz
    spec["parameters"] = {
        "ansatz": ansatz,
        "rbm_alpha": int(request.get("rbm_alpha", 2)),
        "mlp_hidden_dims": list(request["mlp_hidden_dims"]) if "mlp_hidden_dims" in request else [2 * n, n],
        "restarts": int(request.get("vmc_restarts", 1)),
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
        "device": device,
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
        "device": device,
        "device_report": result.get("device_report"),
        "method": "vmc-netket-" + ansatz,
        "backend": {"name": "netket", "mode": "VMC",
                    "environment": str(_VENV_PYTHON.parent.parent),"python":str(_VENV_PYTHON), "versions": detail},
        **({"local_dimension": spec["local_dim"], "term_mapping": spec["term_mapping"],
            "onsite_term_count": spec["onsite_term_count"], "pair_term_count": spec["pair_term_count"],
            "estimated_workspace_bytes": spec["estimated_workspace_bytes"]} if retained else {"spin": spin}),
        "input_payload_path": str(payload_path),
        "supercell_shape": spec["supercell_shape"],
        "boundary": spec.get("boundary", "periodic"),
        "site_count": n,
        "conserve_sz": spec["conserve_sz"],
        "charge_symmetry": ({k: v for k, v in spec["charge_symmetry"].items() if k not in {"charge_tables", "initial_states"}}
                            if spec.get("charge_symmetry") else None),
        "space_symmetry": ({"group_order": spec["space_symmetry"]["group_order"], "certificates": spec["space_symmetry"]["certificates"]}
                           if spec.get("space_symmetry") else None),
        "restarts": result.get("restarts"),
        "restart_energy_spread": result.get("restart_energy_spread", 0.0),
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
