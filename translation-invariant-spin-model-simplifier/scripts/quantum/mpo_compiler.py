"""MPO compiler: canonical periodic spin model -> ITensor OpSum JSON spec.

Shared stage D/E asset. Input is the same ``PeriodicSpinSystem`` the ED
backend consumes (bilinear 3x3 exchange bonds on a periodic supercell), so
every backend sees an identical Hamiltonian. Output is a versioned JSON
document (``spinforge-opsum/v1``) consumed by the Julia DMRG driver; the
spec carries an explicit 1D MPS site ordering so 2D strip geometries get a
deterministic snake path.

The spin route keeps its existing OpSum contract. The retained-local route
uses spinforge-local-operators/v1 with complete local matrices and explicit
tensor-factor/site ordering; it never assigns a spin to retained levels.
"""

import math
import itertools
from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from quantum.ed_solver import _check_u1_conservation, _grouped_bonds
from quantum.retained_operators import compile_retained_operators, integer, positive, pack_matrix
from common.physical_observables import PHYSICAL_NAMES, prepare_physical_measurement

_OPSUM_FORMAT = "spinforge-opsum/v1"
_SPINS = ("Sx", "Sy", "Sz")


def validate_spin_variational_request(request):
    """Reject physical restrictions that the spin MPS/VMC routes cannot apply."""
    from quantum.mps_runtime import MPS_RUNTIME_SETTINGS
    if set(request)&MPS_RUNTIME_SETTINGS:
        raise ValueError('purification runtime controls require a thermal MPS task')
    if 'conserved_charges' in request:
        raise ValueError('conserved_charges is a thermal MPS control; spin DMRG/VMC supports explicit sz_total only')
    from quantum.sse_runtime import RUNTIME_SETTINGS
    if set(request)&({'sse_charges'}|RUNTIME_SETTINGS):
        raise ValueError('sse_charges and SSE runtime controls require an explicit SSE task, not spin DMRG/VMC')
    if request.get("boundary","periodic")!="periodic":
        raise ValueError("MPS/VMC spin compilation currently supports periodic boundary only")
    for key in ("momentum","compare_sectors","charge_sectors","symmetry_sector","symmetry_sectors"):
        if request.get(key) not in (None,[],False):
            raise ValueError("spin MPS/VMC does not implement "+key+"; only explicit sz_total sectors are connected")


def mps_site_order(system,request=None):
    """Deterministic 1D MPS ordering of the periodic supercell.

    Finite cells in any spatial direction use a snake path. The longest
    direction is traversed slowly, so smaller cross sections stay together.
    A user-supplied order is a bijection of the original cluster site indices.

    Returns (order, geometry) where order[mps_index] = system site index.
    """
    request=request or {}
    validate_spin_variational_request(request)
    shape=tuple(int(v) for v in system.shape)
    basis = system.basis_count
    cells = np.asarray(system.cells)
    memory=positive(request.get("max_memory_mb",512),"max_memory_mb")*1024**2
    if 512*system.site_count>memory:
        raise ValueError("MPS site-order workspace exceeds max_memory_mb")
    if request.get("mps_order") is not None:
        order=request["mps_order"]
        if (not isinstance(order,(list,tuple)) or len(order)!=system.site_count or
            any(isinstance(i,bool) or not isinstance(i,int) for i in order) or
            sorted(order)!=list(range(system.site_count))):
            raise ValueError("mps_order must be a bijective permutation of all cluster sites")
        return np.asarray(order,int),"custom"
    axes=sorted(range(3),key=lambda a:(-shape[a],a))
    def walk(level):
        if level==3:
            return [()]
        tail=walk(level+1)
        return [(i,)+rest for i in range(shape[axes[level]])
                for rest in (tail if i%2==0 else tail[::-1])]
    cell_of = {tuple(int(v) for v in cell): idx for idx, cell in enumerate(cells)}
    order=[]
    for coordinates in walk(0):
        cell=[0,0,0]
        for axis,value in zip(axes,coordinates):
            cell[axis]=value
        index=cell_of[tuple(cell)]
        order.extend(range(index*basis,(index+1)*basis))
    spatial=sum(length>1 for length in shape)
    geometry="chain" if spatial<=1 else "strip" if spatial==2 else "finite_3d"
    return np.asarray(order,dtype=int),geometry


def compile_opsum(system, spin, request=None):
    """Compile to the spinforge-opsum/v1 JSON document.

    ``request`` keys: none required; reserved for future onsite fields.
    Raises ValueError on out-of-scope input (fail-closed, caller maps to
    invalid_request).
    """
    request=request or {}
    d = int(round(2 * float(spin) + 1))
    if d < 2 or abs(d - (2 * float(spin) + 1)) > 1e-12:
        raise ValueError("spin must be a positive integer or half-integer")
    grouped = _grouped_bonds(system)
    try:
        _check_u1_conservation(grouped)
        conserve_sz = True
    except ValueError:
        conserve_sz = False

    sz_total=request.get("sz_total")
    initial=None
    if sz_total is not None:
        from quantum.ed_sectors import _target_digit_sum
        if not conserve_sz:
            raise ValueError("requested sz_total is not conserved by the complete Hamiltonian")
        _,up_sum=_target_digit_sum(system.site_count,spin,sz_total)
        # Julia SpinS uses descending m, hence this many downward steps.
        remaining=system.site_count*(d-1)-up_sum
        initial=[]
        for _ in range(system.site_count):
            digit=min(d-1,remaining)
            initial.append(digit)
            remaining-=digit
        np.random.default_rng(int(request.get("seed",0))).shuffle(initial)
    order, geometry = mps_site_order(system,request)
    mps_of = np.empty(system.site_count, dtype=int)
    mps_of[order] = np.arange(system.site_count)

    bonds = []
    for (i, j), matrix in sorted(grouped.items(), key=lambda kv: kv[0]):
        matrix = np.asarray(matrix, dtype=float)
        terms = []
        for a in range(3):
            for b in range(3):
                coefficient = float(matrix[a, b])
                if coefficient != 0:
                    terms.append([_SPINS[a], _SPINS[b], coefficient])
        if terms:
            bonds.append({"source": int(mps_of[i]), "target": int(mps_of[j]),
                          "terms": terms})
    bonds.sort(key=lambda bond: (min(bond["source"], bond["target"]),
                                 max(bond["source"], bond["target"])))
    max_range = max((abs(b["target"] - b["source"]) for b in bonds), default=0)
    return {
        "format": _OPSUM_FORMAT,
        "site_count": system.site_count,
        "spin": float(spin),
        "local_dim": d,
        "geometry": geometry,
        "supercell_shape": [int(v) for v in system.shape],
        "has_u1_symmetry":conserve_sz,
        "conserve_sz":sz_total is not None,
        "sz_total":None if sz_total is None else float(sz_total),
        "initial_spin_digits":initial,
        "mps_order": [int(v) for v in order],
        "max_bond_range": max_range,
        "bonds": bonds,
    }


_RETAINED_DMRG_SETTINGS = {
    "supercell_shape", "boundary", "backend", "seed", "max_memory_mb", "observables",
    "dmrg_sweeps", "dmrg_maxdim", "dmrg_cutoff", "dmrg_noise", "dmrg_energy_tol",
    "dmrg_variance_tol", "dmrg_truncation_tol", "dmrg_timeout_seconds",
    "spin", "spin_length", "sz_total", "momentum", "compare_sectors",
    "observable_momenta",
    "dynamics",
    "mps_order",
    "charge_sectors",
}


def estimate_spin_mps_workspace(spec,request):
    """Conservative MPO/MPS storage estimate; no geometry or width cutoff."""
    n,d=spec["site_count"],spec["local_dim"]
    maxdim=integer(request.get("dmrg_maxdim",200),"dmrg_maxdim",1)
    integer(request.get("dmrg_sweeps",12),"dmrg_sweeps",1)
    memory=positive(request.get("max_memory_mb",512),"max_memory_mb")*1024**2
    if n//2<=maxdim.bit_length():
        maxdim=min(maxdim,d**(n//2))
    crossing=np.zeros(n+1,dtype=np.int64)
    for bond in spec["bonds"]:
        lo,hi=sorted([bond["source"],bond["target"]])
        crossing[lo]+=len(bond["terms"])
        crossing[hi]-=len(bond["terms"])
    width=int(np.cumsum(crossing).max(initial=0))+2
    estimate=64*n*(d*d*width*width+d*maxdim*maxdim)+64*maxdim*maxdim*d*d*width
    estimate+=64*d*maxdim*maxdim*width*width  # environment plus both physical-leg intermediates in <H^2>
    if request.get("observables",True):
        estimate+=512*n*n+4096*n  # complex correlation arrays and JSON graphs
    if estimate>memory:
        raise ValueError("spin DMRG MPO/MPS workspace exceeds max_memory_mb; adjust bond dimension, ordering or memory budget")
    return {"estimated_workspace_bytes":estimate,"mpo_channel_upper_bound":width,"effective_maxdim_bound":maxdim}


def retained_operator_spec(operators, order, geometry):
    """Serialize shared operator matrices once and map every finite instance."""
    order = np.asarray(order, dtype=int)
    mps_of = np.empty(operators.site_count, dtype=int)
    mps_of[order] = np.arange(operators.site_count)
    names, matrices, terms = {}, {}, []
    for sites, matrix in operators.terms:
        key = id(matrix)
        if key not in names:
            name = "local:%d" % len(matrices)
            names[key] = name
            matrices[name] = pack_matrix(matrix)
        terms.append({"sites": [int(mps_of[i]) for i in sites], "operator_ref": names[key]})
    return {"format": "spinforge-local-operators/v1", "site_count": operators.site_count,
            "local_dim": operators.local_dimension, "supercell_shape": list(operators.shape),
            "geometry": geometry, "conserve_sz": False, "boundary": "periodic",
            "mps_order": order.tolist(), "operator_matrices": matrices, "terms": terms,
            "term_mapping": operators.term_mapping, "onsite_term_count": operators.onsite_term_count,
            "pair_term_count": operators.pair_term_count,
            "basis_convention": "input retained basis; first tensor factor is the first listed site"}


def compile_retained_opsum(model, request):
    """Validate and compile complete retained operators for an MPS solver."""
    unknown = set(request) - _RETAINED_DMRG_SETTINGS
    if unknown:
        raise ValueError("unsupported retained-local DMRG settings: " + ",".join(sorted(unknown)))
    if any(request.get(k) is not None for k in ("spin", "spin_length", "sz_total", "momentum")) or request.get("compare_sectors"):
        raise ValueError("retained-local DMRG needs an explicit charge/spin representation; none is inferred")
    requested = request.get("observables", True)
    if not isinstance(requested, bool) and (not isinstance(requested, (list, tuple)) or
            any(k not in {"entanglement", "local_density_matrices"} | PHYSICAL_NAMES for k in requested)):
        raise ValueError("retained-local observable operator required or unsupported")
    for key, default in (("dmrg_sweeps", 12), ("dmrg_maxdim", 200)):
        integer(request.get(key, default), key, 1)
    integer(request.get("seed", 0), "seed")
    for key, default in (("dmrg_energy_tol", 1e-10), ("dmrg_variance_tol", 1e-6),
                         ("dmrg_truncation_tol", 1e-10)):
        positive(request.get(key, default), key)
    if request.get("dmrg_timeout_seconds") is not None:
        positive(request["dmrg_timeout_seconds"],"dmrg_timeout_seconds")
    for key, default in (("dmrg_cutoff", 1e-12), ("dmrg_noise", 0.)):
        value = request.get(key, default)
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) < 0:
            raise ValueError(key + " must be finite and nonnegative")
    memory = positive(request.get("max_memory_mb", 512), "max_memory_mb") * 1024 ** 2
    operators = compile_retained_operators(model, request.get("supercell_shape"),
        boundary=request.get("boundary", "periodic"), max_memory_mb=memory / 1024 ** 2)
    system = SimpleNamespace(shape=operators.shape, basis_count=operators.basis_count,
        site_count=operators.site_count, cells=list(itertools.product(*(range(n) for n in operators.shape))))
    order, geometry = mps_site_order(system,{k:v for k,v in request.items() if k != 'charge_sectors'})
    charge = None
    if 'charge_sectors' in request:
        if request.get('dynamics'):
            raise ValueError('charge-conserving MPS dynamics needs explicit target charge channels; only static measurements are connected')
        from quantum.mps_charges import prepare_mps_charges
        charge, terms = prepare_mps_charges([operators.local_dimension]*operators.site_count,
            operators.terms,request['charge_sectors'],fixed=True,order=order.tolist(),
            basis_count=operators.basis_count,seed=request.get('seed',0),
            memory_mb=(memory-operators.estimated_operator_bytes)/1024**2)
        operators = replace(operators,terms=terms)
    spec = retained_operator_spec(operators, order, geometry)
    spec['charge_symmetry'] = charge
    # An exact block decomposition uses at most d^2 product strings per pair.
    # Bound MPO channels by the number crossing each MPS cut, before constructing
    # either the MPO or the MPS. Actual SVD-compressed MPOs can be smaller.
    n, d = operators.site_count, operators.local_dimension
    crossing = np.zeros(n + 1, dtype=int)
    for term in spec["terms"]:
        if len(term["sites"]) == 2:
            lo, hi = sorted(term["sites"])
            crossing[lo] += d * d
            crossing[hi] -= d * d
    width = int(np.cumsum(crossing).max()) + 2
    maxdim = int(request.get("dmrg_maxdim", 200))
    if n // 2 <= maxdim.bit_length():
        maxdim = min(maxdim, d ** (n // 2))
    estimated = (operators.estimated_operator_bytes +
                 64 * n * (d * d * width * width + d * maxdim * maxdim) +
                 64 * maxdim * maxdim * d * d * width+
                 64 * d * maxdim * maxdim * width * width)
    if charge:
        estimated += charge['estimated_workspace_bytes']
    if requested:
        estimated+=4096*n
        if requested is True or "local_density_matrices" in requested:
            estimated+=1024*n*d*d
    if estimated > memory:
        raise ValueError("retained-local DMRG workspace exceeds max_memory_mb before allocation")
    physical = prepare_physical_measurement(model, {**request, "max_memory_mb": (memory - estimated) / 1024 ** 2})
    if physical:
        estimated += physical["estimated_workspace_bytes"]
        measurement_width = 2 + max((d**(2*(len(q["sites"])-1)) for q in physical["queries"]), default=0)
        estimated += (64 * n * d * d * measurement_width ** 2 +
                      64 * maxdim * maxdim * d * d * measurement_width)
        if estimated > memory:
            raise ValueError("retained-local DMRG physical measurement workspace exceeds max_memory_mb")
        mps_of = np.argsort(order)
        for query in physical["queries"]:
            query["sites"] = [int(mps_of[i]) for i in query["sites"]]
            if charge:
                from quantum.mps_charges import neutral_matrix
                from common.physical_observables import query_matrix
                query['matrix'] = pack_matrix(neutral_matrix(query['sites'],query_matrix(query),charge))
        if charge:
            physical['charge_selection_rule'] = 'only the total-charge-neutral part of each complete query contributes in the specified sector'
    spec["physical_measurement"] = physical
    from quantum.dynamical_response import prepare_dynamics
    dynamics = prepare_dynamics(model, request, backend="mps", remaining_memory_mb=(memory-estimated)/1024**2)
    if dynamics:
        chi = max(maxdim, dynamics["parameters"]["maxdim"])
        if n//2 <= chi.bit_length():
            chi = min(chi, d**(n//2))
        mps_of = np.argsort(order)
        # Pair corrections can increase the response MPO width beyond the
        # width-two onsite sum. Bound the exact O|psi> seed and its connected
        # subtraction before constructing or applying that MPO.
        widths=[2]*(n+1)
        for local in dynamics['local_operators']:
            mapped=[int(mps_of[i]) for i in local['sites']]
            if len(mapped)==2:
                a,b=sorted(mapped)
                for cut in range(a+1,b+1):widths[cut]+=d*d
        seed_bonds=[]
        for cut,width_at_cut in enumerate(widths):
            bound=chi*(width_at_cut+1);power=min(cut,n-cut)
            seed_bonds.append(min(bound,d**power) if power<=bound.bit_length() else bound)
        estimated += dynamics['estimated_workspace_bytes']+512*d*sum(seed_bonds[i]*seed_bonds[i+1] for i in range(n))
        estimated += 256*d*d*sum(widths[i]*widths[i+1] for i in range(n))
        estimated += 256*d*max(seed_bonds)**2
        estimated += 256*chi**2*d**2*width + 256*n*d*d*4
        estimated += 64*len(spec["terms"])*d**4
        if estimated > memory:
            raise ValueError("MPS dynamics workspace exceeds max_memory_mb")
        from quantum.dynamical_response import fourier_terms,fourier_identity
        from research.contracts import json_safe
        dynamics['fourier_operators']=[{
            'terms':[{'sites':[int(mps_of[i]) for i in sites],'matrix':pack_matrix(matrix)}
                for sites,matrix in fourier_terms(dynamics,q)],
            'identity_offset':json_safe(fourier_identity(dynamics,q))} for q in dynamics['momenta']]
        dynamics['response_mpo_width_bound']=max(widths)
        for local in dynamics["local_operators"]:
            local["site"] = int(mps_of[local["site"]])
            local['sites']=[int(mps_of[i]) for i in local['sites']]
    spec["dynamics"] = dynamics
    spec["estimated_workspace_bytes"] = estimated
    spec["units"] = model.get("units", {})
    return spec
