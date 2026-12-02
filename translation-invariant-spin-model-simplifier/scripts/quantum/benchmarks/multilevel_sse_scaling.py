"""Audit-only multilevel SSE / MPS / independent QuSpin comparisons.

Run each case in its own process on studio2; no reference enters a solver.
Heisenberg thermodynamics: Xiang, PRB 58, 9142 (1998).
Directed loops: Syljuasen and Sandvik, PRE 66, 046701 (2002).
"""
import argparse
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import resource
import sys
import time
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('case',choices=['spin1','spin3half','su3'])
    parser.add_argument('--method',choices=['sse','mps','quspin'],default='sse')
    parser.add_argument('--shape',nargs=3,type=int,required=True)
    parser.add_argument('--betas',nargs='+',type=float,default=[.5,1.])
    parser.add_argument('--sweeps',type=int,default=8000)
    parser.add_argument('--burn-in',type=int,default=1000)
    parser.add_argument('--chains',type=int,default=4)
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--sse-memory-mb',type=float)
    parser.add_argument('--checkpoint-dir',type=Path)
    parser.add_argument('--checkpoint-interval',type=int,default=100)
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--seed',type=int,default=41031)
    parser.add_argument('--order-momentum',nargs=3,type=float)
    parser.add_argument('--maxdim',type=int,default=48)
    parser.add_argument('--beta-step',type=float,default=.1)
    parser.add_argument('--mps-memory-mb',type=float)
    parser.add_argument('--tolerance',type=float,default=1e-5)
    parser.add_argument('--folded-order',action='store_true')
    parser.add_argument('--mps-checkpoint-dir',type=Path)
    parser.add_argument('--mps-checkpoint-interval',type=int,default=10)
    parser.add_argument('--mps-resume',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();n=math.prod(args.shape);d=4 if args.case=='spin3half' else 3
    if args.method!='sse' and (args.workers!=1 or args.checkpoint_dir or args.resume or args.checkpoint_interval!=100 or args.sse_memory_mb is not None or args.order_momentum is not None):
        raise ValueError('SSE settings require --method sse')
    if args.method!='mps' and (args.mps_checkpoint_dir or args.mps_resume or args.mps_checkpoint_interval!=10 or args.mps_memory_mb is not None):
        raise ValueError('MPS runtime flags require --method mps')
    if args.mps_resume and not args.mps_checkpoint_dir:raise ValueError('--mps-resume requires --mps-checkpoint-dir')
    if any(s<1 for s in args.shape) or n<2:raise ValueError('positive nontrivial shape required')
    sources=Path(__file__).resolve().parents[1]
    hashes={p.relative_to(sources.parent).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ['quantum','common'] for p in (sources.parent/folder).glob('*.py')}
    hashes.update({p.relative_to(sources.parent).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sources.glob('*.jl')})
    hashes['benchmark']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    # Explicit periodic graph; length-two directions have two translated bonds.
    cells=list(itertools.product(*(range(s) for s in args.shape)));index={c:i for i,c in enumerate(cells)}
    directions=[axis for axis,s in enumerate(args.shape) if s>1];bonds=[]
    for cell in cells:
        for axis in directions:
            target=list(cell);target[axis]=(target[axis]+1)%args.shape[axis]
            bonds.append((index[cell],index[tuple(target)]))
    spin=(d-1)/2;m=np.arange(d)-spin;z=np.diag(m)
    p=np.diag(np.sqrt(spin*(spin+1)-m[:-1]*(m[:-1]+1)),-1)
    pair=np.kron(z,z)+.5*(np.kron(p,p.T)+np.kron(p.T,p))
    if args.case=='su3':pair=-np.eye(d*d).reshape(d,d,d,d).transpose(1,0,2,3).reshape(d*d,d*d)
    started=time.perf_counter()
    if args.method=='quspin':
        if args.case=='su3':raise ValueError('QuSpin reference here is the Heisenberg model only')
        from quspin.basis import spin_basis_1d
        from quspin.operators import hamiltonian
        basis=spin_basis_1d(n,S='3/2' if d==4 else '1',pauli=0)
        full=hamiltonian([['zz',[[1.,i,j] for i,j in bonds]],
                          ['+-',[[.5,i,j] for i,j in bonds]],
                          ['-+',[[.5,i,j] for i,j in bonds]]],[],basis=basis,dtype=np.float64,
                          check_symm=False,check_herm=False,check_pcon=False).toarray()
        energies=np.linalg.eigvalsh(full);grid=[]
        for beta in args.betas:
            shifted=energies-energies[0];weights=np.exp(-beta*shifted);weights/=weights.sum()
            e=float(weights@energies);c=float(beta**2*(weights@(energies-e)**2))
            grid.append({'beta':beta,'energy_per_site':e/n,'heat_capacity_per_site':c/n})
        request={'periodic_bonds':bonds,'spin':spin,'betas':args.betas}
        result={'status':'ok','method':'independent QuSpin full-spectrum trace','grid':grid,
                'dimension':len(energies),'basis':'standard descending spin-z; unitary-equivalent to SSE ascending basis'}
    elif args.method=='mps':
        from quantum.thermal_mps import solve_local_purification
        request={'betas':args.betas,'mps_maxdim':args.maxdim,'mps_beta_step':args.beta_step,
                 'mps_convergence_tolerance':args.tolerance,'max_memory_mb':65536 if args.mps_memory_mb is None else args.mps_memory_mb,'seed':args.seed,
                 'conserved_charges':[{'name':'Q','local_values':list(range(d))}]}
        if args.folded_order:
            request['mps_order']=[v for i in range((n+1)//2) for v in
                                  ([i,n-1-i] if i!=n-1-i else [i])]
        if args.mps_checkpoint_dir:
            request.update(mps_checkpoint_dir=str(args.mps_checkpoint_dir),mps_resume=args.mps_resume,
                           mps_checkpoint_interval=args.mps_checkpoint_interval)
        result=solve_local_purification([d]*n,[((i,j),pair) for i,j in bonds],request)
    else:
        from quantum.tests.test_retained_ed import canonical,pair_model,encoded
        from quantum.sse_driver import solve_sse
        translations=[np.eye(3,dtype=int)[axis].tolist() for axis in directions]
        raw=pair_model(d,[],[(0,0,t,pair) for t in translations])
        raw['physical_observables']={'schema_version':'local-observables/v1','operators':[
            {'observable_id':'moment','site':0,'basis_ref':'basis:retained_local',
             'components':['z'],'units':'dimensionless' if args.case=='su3' else 'hbar',
             'coordinate_frame':'global_cartesian','matrices':[encoded(z)]}]}
        model=canonical(raw)
        request={'supercell_shape':args.shape,'temperatures':[1/b for b in args.betas],
                 'quantum_method':'sse','observable_id':'moment','component':'z',
                 'burn_in':args.burn_in,'sweeps':args.sweeps,'chains':args.chains,
                 'seed':args.seed,'max_memory_mb':4096 if args.sse_memory_mb is None else args.sse_memory_mb,
                 'correlation_pairs':[[0,1]],'workers':args.workers}
        if args.order_momentum is not None:
            request['order_momentum']=args.order_momentum
        if args.checkpoint_dir:
            request.update(checkpoint_dir=str(args.checkpoint_dir),resume=args.resume,
                           checkpoint_interval=args.checkpoint_interval)
        elif args.resume:raise ValueError('--resume requires --checkpoint-dir')
        result=solve_sse(model,request)
    record={'case':args.case,'method':args.method,'site_count':n,'shape':args.shape,
            'local_dimension':d,'hilbert_dimension_expression':f'{d}**{n}','request':request,
            'wall_seconds':time.perf_counter()-started,
            'self_peak_rss_bytes_macos':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            'child_peak_rss_bytes_macos':resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
            'total_cpu_seconds':sum(r.ru_utime+r.ru_stime for r in
                [resource.getrusage(resource.RUSAGE_SELF),resource.getrusage(resource.RUSAGE_CHILDREN)]),
            'result':result,'source_hashes_at_start':hashes,
            'environment':{'host':os.uname().nodename,'python':sys.version,'numpy':np.__version__},
            'resource_scope':'one case per coordinator; self RSS includes Python; child RSS is the largest child high-water mark, not simultaneous aggregate; MPS child includes Julia/JIT; CPU seconds sum coordinator and waited-for children; compare serial/parallel only in sequential benchmark jobs'}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(record,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:record[k] for k in ['case','method','site_count','shape','wall_seconds',
                     'self_peak_rss_bytes_macos','child_peak_rss_bytes_macos']}),flush=True)
    print('STATUS',result['status'],flush=True)
    if result['status']!='ok':sys.exit(2)


if __name__=='__main__':main()
