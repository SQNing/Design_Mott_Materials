"""Finite-temperature purification of complete onsite/pair operator matrices.

Physical and ancilla indices are fused locally. No full Hilbert-space vector is
allocated. Time-step and bond/cutoff refinements are empirical convergence
checks, not rigorous error bounds or a cure for arbitrary entanglement growth.
"""
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import numpy as np
from quantum.retained_operators import integer,positive,pack_matrix
from quantum.finite_groups import check_memory
from quantum.thermal_hamiltonian import _center_dense
from quantum.thermal_trace import thermal_options
from quantum.mps_runtime import MPS_RUNTIME_SETTINGS,runtime_options,checkpoint_job

MPS_SETTINGS={'mps_beta_step','mps_maxdim','mps_cutoff','mps_convergence_tolerance','mps_backend','mps_tdvp_warmup',
    'mps_truncation_tolerance','mps_order','mps_timeout_seconds','charge_sectors','conserved_charges'}|MPS_RUNTIME_SETTINGS
_LOCAL_SETTINGS=MPS_SETTINGS|{'temperatures','betas','max_memory_mb','max_dimension','basis_samples','seed'}


def _dimensions(values):
    if not isinstance(values,(list,tuple)) or not values:
        raise ValueError('local_dimensions must be a nonempty list')
    return [integer(v,'local dimension',1) for v in values]


def prepare_local_purification(local_dimensions,terms,request,*,observables=None,energy_offset=0.,basis_count=None):
    """Prepare a finite tensor model; terms use explicit major-factor site order.

    This low-level entry also accepts mixed local dimensions and open edges.
    Fermionic signs/strings must already be represented by the supplied operators.
    """
    unknown=set(request)-_LOCAL_SETTINGS
    if unknown:raise ValueError('unsupported purification settings: '+','.join(sorted(unknown)))
    runtime=runtime_options(request)
    dims=_dimensions(local_dimensions);n=len(dims)
    memory=positive(request.get('max_memory_mb',512),'max_memory_mb')
    check_memory(1024*n,memory,'purification site metadata')
    temperature=thermal_options({k:v for k,v in request.items() if k in {'temperatures','betas','max_memory_mb','basis_samples','seed'}})
    chi=integer(request.get('mps_maxdim',64),'mps_maxdim',1)
    step=positive(request.get('mps_beta_step',.05),'mps_beta_step')
    cutoff=float(request.get('mps_cutoff',1e-12))
    if not math.isfinite(cutoff) or not 0<=cutoff<1 or isinstance(request.get('mps_cutoff'),bool):
        raise ValueError('mps_cutoff must be finite in [0,1)')
    tolerance=positive(request.get('mps_convergence_tolerance',1e-4),'mps_convergence_tolerance')
    truncation=positive(request.get('mps_truncation_tolerance',1e-8),'mps_truncation_tolerance')
    limit=request.get('max_dimension')
    if limit is not None:
        limit=integer(limit,'max_dimension',1);dimension=1
        for dim in dims:
            dimension*=dim
            if dimension>limit:raise ValueError("purification Hilbert dimension exceeds the user's max_dimension")
    order=request.get('mps_order',list(range(n)))
    if (not isinstance(order,(list,tuple)) or len(order)!=n or any(isinstance(i,bool) or not isinstance(i,int) for i in order)
        or sorted(order)!=list(range(n))):raise ValueError('mps_order must bijectively map all sites')
    inverse={site:i for i,site in enumerate(order)}
    charge=None
    if 'charge_sectors' in request and 'conserved_charges' in request:
        raise ValueError('choose fixed charge_sectors or full-Gibbs conserved_charges, not both')
    if 'charge_sectors' in request or 'conserved_charges' in request:
        from quantum.mps_charges import prepare_mps_charges
        fixed='charge_sectors' in request
        definitions=request['charge_sectors' if fixed else 'conserved_charges']
        charge,terms=prepare_mps_charges(dims,terms,definitions,fixed=fixed,canonical=fixed,
            order=order,memory_mb=memory,basis_count=basis_count,seed=request.get('seed',0))
        initial=charge.get('canonical_bell')
        if initial and initial['maximum_bond_dimension']>chi:
            raise ValueError('mps_maxdim is smaller than the exact canonical Bell bond dimension; increase it to preserve the requested ensemble')
    resident=1024*n+(charge['estimated_workspace_bytes'] if charge else 0);shifts=[float(energy_offset)]
    if not math.isfinite(shifts[0]):raise ValueError('energy_offset must be finite')
    crossing=np.zeros(n+1,dtype=object);gate_bytes=0
    def parse(records,*,hamiltonian):
        nonlocal resident,gate_bytes
        parsed=[];hermitian=True;observable_offsets=[]
        for sites,raw in records:
            sites=tuple(integer(i,'term site') for i in sites)
            if (not sites or (hamiltonian and len(sites) not in (1,2)) or
                    len(set(sites))!=len(sites) or any(i>=n for i in sites)):
                raise ValueError('purification requires onsite/pair Hamiltonian terms and finite-support observables on distinct valid sites')
            dim=math.prod(dims[i] for i in sites)
            resident+=256*dim**2+1024
            check_memory(resident,memory,'purification local matrices and JSON')
            if np.shape(raw)!=(dim,dim):raise ValueError('local matrix shape disagrees with explicit tensor factors')
            if hamiltonian:
                matrix,shift,_=_center_dense(raw);shifts.append(shift)
            else:
                matrix=np.array(raw,complex,copy=True)
                if not np.all(np.isfinite(matrix)):raise ValueError('observable entries must be finite')
                if charge:
                    from quantum.mps_charges import neutral_matrix
                    matrix=neutral_matrix([inverse[i] for i in sites],matrix,charge)
                origin=complex(matrix[0,0]);diagonal=matrix.diagonal().copy()
                np.fill_diagonal(matrix,(diagonal.real-origin.real)+1j*(diagonal.imag-origin.imag))
                observable_offsets.append(origin)
                # Keep every imaginary response; a large scalar must never
                # turn a non-Hermitian observable into a real measurement.
                hermitian &= bool(np.array_equal(matrix,matrix.conj().T))
            mapped=[inverse[i] for i in sites]
            parsed.append({'sites':mapped,'matrix':pack_matrix(matrix)})
            if hamiltonian:
                gate_bytes+=128*dim**4
                if len(sites)==2:
                    left,right=sorted(mapped)
                    rank=dims[sites[0]]**2
                    for i in range(left+1,right+1):crossing[i]+=rank
        scalar=complex(math.fsum(z.real for z in observable_offsets),math.fsum(z.imag for z in observable_offsets))
        if not math.isfinite(scalar.real) or not math.isfinite(scalar.imag):raise ValueError('observable offset is nonfinite')
        return parsed,hermitian and scalar.imag==0,scalar
    compiled,_,_=parse(terms,hamiltonian=True)
    real_h=all(not np.any(t['matrix']['imag']) for t in compiled)
    measured={}
    for name,records in (observables or {}).items():
        if not isinstance(name,str) or not name:raise ValueError('observable names must be nonempty strings')
        local,hermitian,scalar=parse(records,hamiltonian=False)
        measured[name]={'terms':local,'hermitian':hermitian,'scalar_offset':{'real':scalar.real,'imag':scalar.imag}}
    ordered_dims=[dims[i] for i in order];fused=[d*d for d in ordered_dims]
    refined=2*chi
    left=[1]
    for q in fused:left.append(min(refined,left[-1]*q))
    right=[1]*(n+1)
    for i in reversed(range(n)):right[i]=min(refined,right[i+1]*fused[i])
    bonds=[min(left[i],right[i]) for i in range(n+1)]
    tensor_scale=.5 if real_h else 1.
    mps_bytes=128*tensor_scale*sum(fused[i]*bonds[i]*bonds[i+1] for i in range(n))
    mpo_bonds=[int(x)+2 for x in crossing]
    mpo_bytes=128*tensor_scale*sum(fused[i]**2*mpo_bonds[i]*mpo_bonds[i+1] for i in range(n))
    work_bytes=256*tensor_scale*max(fused)**2*max(bonds)**2
    # <H psi|H psi> carries two MPO links and two MPS links at a cut,
    # plus physical-leg intermediates. This can dominate for wide cuts.
    variance_bytes=64*tensor_scale*max(fused)*max((bond*width)**2 for bond,width in zip(bonds,mpo_bonds))
    observable_bytes=256*n*max(fused)**2*sum((2+sum(math.prod(ordered_dims[i]**2 for i in t['sites'][:-1])
        for t in o['terms']))**2 for o in measured.values())
    output_bytes=len(temperature['betas'])*(16384*(len(measured)+1)+128*n*temperature['basis_samples'])
    estimate=resident+gate_bytes+mps_bytes+mpo_bytes+work_bytes+variance_bytes+observable_bytes+output_bytes
    # Checkpoint loading briefly retains a serialized MPS alongside rebuilt
    # operators; streaming serialization avoids a second full byte buffer.
    if runtime['checkpoint_dir'] is not None:estimate+=mps_bytes+output_bytes+65536
    check_memory(estimate,memory,'purification MPO/MPS, gates, refinements and output')
    offset=math.fsum(shifts)
    if not math.isfinite(offset):raise ValueError('total scalar energy offset is nonfinite')
    log_dimension=(charge['log_sector_dimension'] if charge and charge['ensemble']=='fixed_charge'
                   else sum(math.log(d) for d in dims))
    return {'format':'spinforge-purification/v1','site_count':n,'local_dimensions':ordered_dims,
        'input_local_dimensions':dims,'terms':compiled,'observables':measured,'energy_offset':offset,
        'mps_order':list(order),'estimated_workspace_bytes':int(estimate),'log_hilbert_dimension':log_dimension,
        'charge_symmetry':charge,'arithmetic':'real' if real_h else 'complex',
        'runtime':{**runtime,'max_checkpoint_bytes':int(memory*1024**2)},
        'parameters':{'betas':temperature['betas'].tolist(),'beta_step':step,'maxdim':chi,
            'refined_maxdim':refined,'cutoff':cutoff,'convergence_tolerance':tolerance,
            'truncation_tolerance':truncation,'basis_samples':temperature['basis_samples'],'seed':temperature['seed'],
            'backend':str(request.get('mps_backend','gate')),
            'tdvp_warmup_steps':int(request.get('mps_tdvp_warmup',2))}}


def _summary(spec,raw):
    n=spec['site_count'];parameters=spec['parameters'];grids=[];all_converged=True
    for index,beta in enumerate(parameters['betas']):
        rows=[run['grid'][index] for run in raw['runs']]
        coarse,fine,bond=rows
        names=['energy_centered','heat_capacity','entropy','log_partition_function_centered']
        time_differences={k:abs(fine[k]-coarse[k])/n for k in names}
        bond_differences={k:abs(bond[k]-fine[k])/n for k in names}
        def complex_value(record):return complex(record['real'],record['imag'])
        for name in spec['observables']:
            time_differences['observable:'+name]=abs(complex_value(fine['observables'][name])-complex_value(coarse['observables'][name]))
            bond_differences['observable:'+name]=abs(complex_value(bond['observables'][name])-complex_value(fine['observables'][name]))
        diagnostics={
            'time_step_differences':time_differences,'bond_refinement_differences':bond_differences,
            'maximum_relative_discarded_norm':max(r['maximum_relative_discarded_norm'] for r in rows),
            'cumulative_relative_discarded_norm':[r['cumulative_relative_discarded_norm'] for r in rows],
            'maximum_norm_consistency_error':max(r['maximum_norm_consistency_error'] for r in rows),
            'maximum_bond_dimensions':[r['maximum_bond_dimension'] for r in rows],
            'tensor_storage':[r.get('tensor_storage') for r in rows],
            'state_element_types':[r.get('state_element_types') for r in rows],
            'hamiltonian_element_types':[r.get('hamiltonian_element_types') for r in rows],
            'moment_roundoff_bound_per_site':max(r['moment_roundoff_bound'] for r in rows)/n,
            'definition':'time comparison holds bond controls fixed; bond comparison holds the fine time step fixed; extensive differences are per site'}
        converged=(max(time_differences.values(),default=0)<=parameters['convergence_tolerance'] and
            max(bond_differences.values(),default=0)<=parameters['convergence_tolerance'] and
            diagnostics['maximum_relative_discarded_norm']<=parameters['truncation_tolerance'] and
            diagnostics['maximum_norm_consistency_error']<=parameters['truncation_tolerance'] and
            diagnostics['moment_roundoff_bound_per_site']<=parameters['convergence_tolerance'])
        all_converged &= converged
        def value(x,key):return {'value':float(x),'refinement_difference':max(time_differences.get(key,0),bond_differences.get(key,0))*n}
        e=bond['energy_centered'];offset=spec['energy_offset'];logz=bond['log_partition_function_centered']
        row={'beta':beta,'temperature':None if beta==0 else 1/beta,
            'energy':value(math.fsum((e,offset)),'energy_centered'),'energy_centered':value(e,'energy_centered'),
            'heat_capacity':value(bond['heat_capacity'],'heat_capacity'),'entropy':value(bond['entropy'],'entropy'),
            'log_partition_function_centered':value(logz,'log_partition_function_centered'),
            'log_partition_function':value(logz-beta*offset,'log_partition_function_centered'),
            'free_energy':None if beta==0 else value(math.fsum((offset,-logz/beta)),'log_partition_function_centered'),
            'observables':{},'converged':bool(converged),'diagnostics':diagnostics}
        if beta!=0:row['free_energy']['refinement_difference']/=beta
        for key in ('energy','heat_capacity','entropy','free_energy'):
            row[key+'_per_site']=None if row[key] is None else {k:v/n for k,v in row[key].items()}
        for name,metadata in spec['observables'].items():
            centered=complex_value(bond['observables'][name]);scalar=complex_value(metadata['scalar_offset']);z=centered+scalar
            delta=max(time_differences['observable:'+name],bond_differences['observable:'+name])
            row['observables'][name]={'value':float(z.real) if metadata['hermitian'] else {'kind':'complex','re':z.real,'im':z.imag},
                'centered_value':{'kind':'complex','re':centered.real,'im':centered.imag},
                'scalar_offset':{'kind':'complex','re':scalar.real,'im':scalar.imag},'refinement_difference':delta}
        if parameters['basis_samples']:
            samples=bond['basis_samples'];order=spec['mps_order']
            states=[[sample[order.index(i)] for i in range(n)] for sample in samples]
            row['basis_samples']={'states':states,'count':len(states),
                'distribution':('purification_approximate_fixed_charge_gibbs_diagonal' if spec.get('charge_symmetry') and
                    spec['charge_symmetry']['ensemble']=='fixed_charge' else 'purification_approximate_gibbs_diagonal'),
                'site_order':'input site order',
                'limitation':'Born samples share the MPS approximation and time-step bias; refinement differences are not sampling standard errors'}
        grids.append(row)
    return {'schema_version':'thermodynamics/v1','status':'ok' if all_converged else 'inconclusive',
        'method':'mps-purification','converged':bool(all_converged),'site_count':n,
        'local_dimensions':spec['input_local_dimensions'],'mps_order':spec['mps_order'],
        'energy_offset':spec['energy_offset'],'grid':grids,'parameters':parameters,
        'ensemble':spec['charge_symmetry']['ensemble'] if spec.get('charge_symmetry') else 'full_gibbs',
        'charge_symmetry':({k:v for k,v in spec['charge_symmetry'].items() if k not in {'canonical_bell','initial_digits'}}
                           if spec.get('charge_symmetry') else None),
        'backend':{'name':'ITensorMPS/ITensors','mode':'finite-temperature purification','versions':raw.get('versions'),
                   'state_arithmetic':spec['arithmetic']},'execution':raw.get('execution'),
        'estimated_workspace_bytes':spec['estimated_workspace_bytes'],
        'convergence':{'verified':bool(all_converged),'kind':'time-step and bond/cutoff refinement',
            'criteria':{'refinement_tolerance':parameters['convergence_tolerance'],'truncation_tolerance':parameters['truncation_tolerance']},
            'runs':[r['parameters'] for r in raw['runs']]},
        'limitations':['Finite onsite/pair tensor Hamiltonian; local dimension is explicit and does not imply physical spin.',
            'Second-order imaginary-time product formula; three numerical runs compare time step and bond/cutoff separately.',
            'Refinement differences are empirical diagnostics, not rigorous error bars or thermodynamic-limit certification.',
            'No sign-positive weight assumption; entanglement and fused physical/ancilla local dimensions control cost.',
            'Fermionic statistics must already be represented by supplied tensor operators; no implicit Jordan-Wigner strings.']}


def run_purification(spec,*,timeout=None):
    from quantum.dmrg_driver import _julia_command,_DMRG_ENV
    prefix,extra,available,detail=_julia_command()
    if not available or not (_DMRG_ENV/'Manifest.toml').is_file():
        return {'status':'backend-not-connected','method':'mps-purification',
            'blocker':'ITensorMPS Julia environment unavailable: '+detail}
    with checkpoint_job(spec,_DMRG_ENV/'Manifest.toml') as compiled:
        with tempfile.NamedTemporaryFile('w',suffix='.json',delete=False) as handle:
            json.dump(compiled,handle,allow_nan=False);path=handle.name
        env=dict(os.environ);env.update(extra)
        command=prefix+[str(Path(__file__).with_name('run_thermal_mps.jl')),path]
        try:completed=subprocess.run(command,capture_output=True,text=True,env=env,timeout=timeout)
        except subprocess.TimeoutExpired:
            return {'status':'inconclusive','method':'mps-purification','blocker':'user-requested MPS subprocess timeout reached','input_payload_path':path}
    if completed.returncode:
        return {'status':'error','method':'mps-purification','blocker':completed.stderr.strip()[-4000:],'input_payload_path':path}
    raw=json.loads(completed.stdout.strip().splitlines()[-1]);result=_summary(spec,raw)
    result['input_payload_path']=path
    return result


def solve_local_purification(local_dimensions,terms,request,*,observables=None,energy_offset=0.):
    spec=prepare_local_purification(local_dimensions,terms,request,observables=observables,energy_offset=energy_offset)
    timeout=None if request.get('mps_timeout_seconds') is None else positive(request['mps_timeout_seconds'],'mps_timeout_seconds')
    return run_purification(spec,timeout=timeout)
