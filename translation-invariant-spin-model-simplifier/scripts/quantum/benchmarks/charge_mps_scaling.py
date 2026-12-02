"""Audit-only scaling controls; numerical execution belongs on studio2.

Product solvers receive ordinary explicit matrices, never a reference energy.
XX: Lieb, Schultz and Mattis, Ann. Phys. 16, 407 (1961).
AKLT: Affleck et al., Phys. Rev. Lett. 59, 799 (1987).
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import resource
import sys
import time

import numpy as np
from scipy.special import expit, logsumexp

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from quantum.tests.test_retained_ed import canonical,pair_model


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('case',choices=['xx-dmrg','aklt-dmrg','xx-thermal','canonical-spin1'])
    parser.add_argument('--sites',type=int,required=True)
    parser.add_argument('--charge',action='store_true')
    parser.add_argument('--maxdim',type=int,default=64)
    parser.add_argument('--sweeps',type=int,default=12)
    parser.add_argument('--noise',type=float,default=0.)
    parser.add_argument('--beta-step',type=float,default=.1)
    parser.add_argument('--betas',type=float,nargs='+',default=[.5,1.,2.])
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();n=args.sites
    sources=Path(__file__).resolve().parents[1]
    hashes={path.name:hashlib.sha256(path.read_bytes()).hexdigest() for name in
        ['mps_charges.py','charge_mps.jl','mpo_compiler.py','thermal_mps.py','thermal_driver.py',
         'dmrg_driver.py','run_dmrg_itensor.jl','run_thermal_mps.jl','local_matrix_products.jl']
        for path in [sources/name]}
    hashes['benchmarks/charge_mps_scaling.py']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    started=time.perf_counter();reference=None
    if args.case.endswith('dmrg'):
        from quantum.dmrg_driver import solve_quantum_dmrg
        if args.case=='xx-dmrg':
            d=2;pair=np.zeros((4,4));pair[1,2]=pair[2,1]=.5
            if n%2:raise ValueError('this audit uses even XX rings at half filling')
            count=n//2;momenta=2*np.pi*(np.arange(n)+(0.5 if count%2==0 else 0.))/n
            reference=float(np.sort(np.cos(momenta))[:count].sum())
            definition={'name':'N','local_values':[0,1],'total':count}
        else:
            d=3;z=np.diag([-1.,0.,1.]);p=np.sqrt(2.)*np.diag(np.ones(2),-1)
            dot=np.kron(z,z)+.5*(np.kron(p,p.T)+np.kron(p.T,p))
            pair=dot+(dot@dot)/3+2*np.eye(9)/3;reference=0.
            definition={'name':'Sz','local_values':[-1,0,1],'total':0}
        model=canonical(pair_model(d,[],[(0,0,[1,0,0],pair)]))
        request={'supercell_shape':[n,1,1],'dmrg_sweeps':args.sweeps,
            'dmrg_maxdim':args.maxdim,'dmrg_variance_tol':1e-7,'dmrg_noise':args.noise,
            'dmrg_cutoff':1e-13,'observables':False,'max_memory_mb':65536,'seed':31}
        if args.charge:request['charge_sectors']=[definition]
        result=solve_quantum_dmrg(model,request)
        comparison={'reference_energy':reference,'energy_error_per_site':
                    None if 'energy' not in result else (result['energy']-reference)/n}
    else:
        from quantum.thermal_mps import solve_local_purification
        request={'betas':args.betas,'mps_maxdim':args.maxdim,'mps_beta_step':args.beta_step,
                 'mps_convergence_tolerance':1e-4,'max_memory_mb':65536,'seed':31}
        if args.case=='xx-thermal':
            d=2;pair=np.zeros((4,4));pair[1,2]=pair[2,1]=.5
            terms=[((i,i+1),pair) for i in range(n-1)]
            if args.charge:request['conserved_charges']=[{'name':'N','local_values':[0,1]}]
            eps=np.cos(np.pi*np.arange(1,n+1)/(n+1))
            reference=[]
            for beta in args.betas:
                f=expit(-beta*eps)
                reference.append({'energy':float(eps@f),'log_partition_function':float(np.logaddexp(0,-beta*eps).sum()),
                                  'heat_capacity':float(beta**2*np.dot(eps**2,f*(1-f)))})
        else:
            if not args.charge:raise ValueError('canonical-spin1 requires --charge; this ensemble was previously unsupported')
            d=3;terms=[((i,),np.diag([.7,0.,.7])) for i in range(n)]
            request['charge_sectors']=[{'name':'Sz','local_values':[-1,0,1],'total':0}]
            # Independent multinomial coefficient: k up, k down, n-2k zero.
            energies=1.4*np.arange(n//2+1)
            counts=np.array([math.lgamma(n+1)-2*math.lgamma(k+1)-math.lgamma(n-2*k+1)
                             for k in range(n//2+1)])
            reference=[]
            for beta in args.betas:
                logz=float(logsumexp(counts-beta*energies));p=np.exp(counts-beta*energies-logz)
                e=float(p@energies)
                reference.append({'energy':e,'log_partition_function':logz,
                                  'heat_capacity':float(beta**2*(p@(energies**2)-e**2))})
        result=solve_local_purification([d]*n,terms,request)
        comparison=[]
        for row,exact in zip(result.get('grid',[]),reference):
            comparison.append({'beta':row['beta'],'reference':exact,'errors_per_site':
                {key:(row[key]['value']-value)/n for key,value in exact.items()}})
    record={'case':args.case,'site_count':n,'charge_enabled':args.charge,
        'hilbert_dimension_expression':f'{d}**{n}','request':request,
        'wall_seconds_including_backend_startup':time.perf_counter()-started,
        'max_child_rss_bytes_macos':resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
        'comparison':comparison,'result':result,'source_hashes_at_start':hashes,
        'environment':{'host':os.uname().nodename,'python':sys.version},
        'resource_scope':'one case per process; child peak includes Julia runtime/JIT; tensor summary excludes solver temporaries'}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(record,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:v for k,v in record.items() if k not in {'result','request','environment','source_hashes_at_start'}}))
    if result.get('status')!='ok':sys.exit(2)


if __name__=='__main__':main()
