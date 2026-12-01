#!/usr/bin/env python3
"""ITensor purification vs independently assembled QuSpin and free fermions."""
import argparse,hashlib,importlib.metadata,json,math,os,platform,subprocess,sys,tempfile,time
from pathlib import Path
import numpy as np
from scipy import sparse
from scipy.special import logsumexp,expit
from quspin.basis import spin_basis_1d
from quspin.operators import hamiltonian
SCRIPTS=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SCRIPTS))
from quantum.thermal_mps import prepare_local_purification,_summary
from quantum.dmrg_driver import _julia_command


def finite_case(name,n):
    spin=1. if name=='AKLT' else .5;d=int(2*spin+1)
    basis=spin_basis_1d(n,S='1' if spin==1 else '1/2',pauli=0)
    def op(label,terms):
        return hamiltonian([[label,terms]],[],basis=basis,dtype=np.complex128,
            check_symm=False,check_pcon=False,check_herm=False).tocsr()
    z=np.diag(np.arange(spin,-spin-1,-1));m=np.diag(z)
    plus=np.diag(np.sqrt(spin*(spin+1)-m[1:]*(m[1:]+1)),1)
    x=(plus+plus.T)/2;y=(plus-plus.T)/(2j)
    dot=np.kron(x,x)+np.kron(y,y)+np.kron(z,z)
    terms=[];h=sparse.csr_matrix((d**n,d**n),dtype=complex)
    for i in range(n):
        j=(i+1)%n
        if name=='AKLT':
            pair=dot+dot@dot/3+2*np.eye(9)/3
            bond=op('zz',[[1.,i,j]])+.5*op('+-',[[1.,i,j]])+.5*op('-+',[[1.,i,j]])
            h+=bond+bond@bond/3+sparse.eye(d**n)*2/3
        elif name=='TFIM':
            pair=-np.kron(z,z);h-=op('zz',[[1.,i,j]])
            terms.append(((i,),-.7*x));h-=.7*op('x',[[1.,i]])
        else:
            pair=np.kron(x,x)+np.kron(y,y)
            h+=.5*op('+-',[[1.,i,j]])+.5*op('-+',[[1.,i,j]])
        terms.append(((i,j),pair))
    e=np.linalg.eigvalsh(h.toarray())
    beta=[0.,.5,1.,2.]
    reference=[]
    for b in beta:
        logz=float(logsumexp(-b*e));p=np.exp(-b*e-logz);energy=float(p@e)
        reference.append({'beta':b,'energy':energy,'heat_capacity':float(b*b*(p@(e-energy)**2)),
            'entropy':logz+b*energy,'log_partition_function':logz})
    request={'betas':beta,'mps_beta_step':.1,'mps_maxdim':81 if spin==1 else 64,
        'mps_cutoff':1e-13,'mps_convergence_tolerance':2e-4,'max_memory_mb':2048}
    spec=prepare_local_purification([d]*n,terms,request)
    return {'name':name,'N':n,'spin':spin,'boundary':'periodic','spec':spec,'reference':reference,
        'reference_method':'independent QuSpin full Gibbs spectrum',
        'hamiltonian':'sum[Si.Sj+(Si.Sj)^2/3+2/3]' if name=='AKLT' else
            '-sum Sz_i Sz_j -0.7 sum Sx_i' if name=='TFIM' else 'sum(Sx_i Sx_j+Sy_i Sy_j)'}


def open_xx(n):
    plus=np.array([[0.,1.],[0.,0.]])
    pair=.5*(np.kron(plus,plus.T)+np.kron(plus.T,plus))
    beta=[0.,.5,1.,2.,4.]
    epsilon=np.cos(np.pi*np.arange(1,n+1)/(n+1))
    reference=[]
    for b in beta:
        occupation=expit(-b*epsilon);energy=float(epsilon@(occupation-.5))
        logz=float(np.logaddexp(b*epsilon/2,-b*epsilon/2).sum())
        reference.append({'beta':b,'energy':energy,'heat_capacity':float(np.sum((b*epsilon)**2*occupation*(1-occupation))),
            'entropy':logz+b*energy,'log_partition_function':logz})
    request={'betas':beta,'mps_beta_step':.1,'mps_maxdim':32,'mps_cutoff':1e-12,
        'mps_convergence_tolerance':2e-4,'max_memory_mb':2048}
    spec=prepare_local_purification([2]*n,[((i,i+1),pair) for i in range(n-1)],request)
    return {'name':'open XX','N':n,'spin':.5,'boundary':'open','spec':spec,'reference':reference,
        'reference_method':'finite open-chain free fermions; epsilon_m=cos(pi*m/(N+1))',
        'hamiltonian':'sum(Sx_i Sx_(i+1)+Sy_i Sy_(i+1)); J=1'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--large',action='store_true');args=parser.parse_args()
    cases=[finite_case('TFIM',4),finite_case('XX',6),finite_case('AKLT',4),open_xx(20)]
    if args.large:cases.append(open_xx(40))
    prefix,extra,available,detail=_julia_command();assert available,detail
    payload_path=args.output.with_suffix('.inputs.json');payload_path.write_text(json.dumps({'batch':[c['spec'] for c in cases]}))
    start=time.perf_counter()
    raw_path=args.output.with_suffix('.raw.json');log_path=args.output.with_suffix('.julia.log')
    with raw_path.open('w') as output,log_path.open('w') as log:
        process=subprocess.run(prefix+[str(SCRIPTS/'quantum/run_thermal_mps.jl'),str(payload_path)],
            stdout=output,stderr=log,env={**os.environ,**extra})
    assert process.returncode==0,log_path.read_text()[-5000:]
    raw=json.loads(raw_path.read_text().strip().splitlines()[-1]);results=[]
    for case,calculated in zip(cases,raw):
        result=_summary(case['spec'],calculated);errors={}
        for key in ('energy','heat_capacity','entropy','log_partition_function'):
            errors[key+'_per_site']=max(abs(row[key]['value']-ref[key])/case['N'] for row,ref in zip(result['grid'],case['reference']))
        results.append({**case,'calculation':result,'errors':errors})
        print(json.dumps({'model':case['name'],'N':case['N'],'status':result['status'],'errors':errors}),flush=True)
    report={'host':platform.node(),'python':sys.version,'results':results,'seconds':time.perf_counter()-start,
        'references':[{'url':'https://arxiv.org/abs/cond-mat/0406426','role':'thermal matrix product density operators / purification'},
            {'url':'https://www.math.ucdavis.edu/~bxn/lieb1961.pdf','role':'Lieb-Schultz-Mattis XY-chain free-fermion solution'},
            {'url':'https://journals.aps.org/prl/abstract/10.1103/PhysRevLett.59.799','role':'AKLT model'},
            {'url':'https://quspin.github.io/QuSpin/','role':'independent finite Gibbs reference'}],
        'packages':{k:importlib.metadata.version(k) for k in ('numpy','scipy','quspin')},
        'source_sha256':{str(p.relative_to(SCRIPTS)):hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ('common','quantum','research','three_dimensional') for p in sorted((SCRIPTS/folder).iterdir()) if p.suffix in ('.py','.jl')}}
    args.output.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    assert all(r['calculation']['status']=='ok' and max(r['errors'].values())<2e-4 for r in results)
