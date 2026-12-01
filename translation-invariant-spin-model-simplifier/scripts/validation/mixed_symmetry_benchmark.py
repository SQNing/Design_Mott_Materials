#!/usr/bin/env python3
"""Literature AKLT model: arbitrary local bases and D3 irrep full spectra.

Validation only. QuSpin assembles each spin-one bond independently in its
unrotated physical basis; neither its spectrum nor the exact VBS energy is
an input to the product solver.
"""
import argparse,hashlib,importlib.metadata,json,platform,sys,time
from pathlib import Path
import numpy as np
from scipy import sparse
from scipy.linalg import expm
from quspin.basis import spin_basis_1d
from quspin.operators import hamiltonian
SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS));sys.path.insert(0,str(SCRIPTS/'quantum/tests'))
from test_retained_ed import pair_model,canonical
from quantum.product_sectors import solve_product_ed
from research.contracts import json_safe


def case(n):
    basis=spin_basis_1d(n,S='1',pauli=0)
    oracle=sparse.csr_matrix((basis.Ns,basis.Ns),dtype=complex)
    for i in range(n):
        j=(i+1)%n
        bond=hamiltonian([['zz',[[1.,i,j]]],['+-',[[.5,i,j]]],['-+',[[.5,i,j]]]],[],
            basis=basis,dtype=np.complex128,check_symm=False,check_pcon=False,check_herm=False).tocsr()
        oracle+=bond+bond@bond/3+sparse.eye(basis.Ns)*2/3
    expected=np.linalg.eigvalsh(oracle.toarray())
    plus=np.diag([np.sqrt(2),np.sqrt(2)],1)
    x,y,z=(plus+plus.T)/2,(plus-plus.T)/(2j),np.diag([1.,0.,-1.])
    dot=np.kron(x,x)+np.kron(y,y)+np.kron(z,z)
    pair=dot+dot@dot/3+2*np.eye(9)/3
    u=expm(1j*(.43*x+.27*z+.19*z@z));uu=np.kron(u,u)
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],uu@pair@uu.conj().T)]))
    generators=[{'name':'C3','local_unitary':u@expm(-2j*np.pi*z/3)@u.conj().T},
                {'name':'C2','local_unitary':u@expm(-1j*np.pi*x)@u.conj().T}]
    request={'supercell_shape':[n,1,1],'eigenvalues':'all','max_memory_mb':4096,
        'symmetry_sector':{'generators':json_safe(generators)},'eigenstate_analysis':True}
    start=time.perf_counter();result=solve_product_ed(model,request)
    error=float(np.max(abs(np.asarray(result['eigenvalues'])-expected)))
    assert result['status']=='ok' and result['spectrum_complete'] and error<1e-9
    assert abs(result['eigenvalues'][0])<1e-10
    return {'model':'periodic spin-one AKLT, H=sum[Si.Sj+(Si.Sj)^2/3+2/3]',
        'N':n,'J':1.,'input_local_unitary':json_safe(u),'request':request,'calculation':result,
        'quspin_spectrum':expected.tolist(),'max_energy_error':error,
        'zero_ground_energy_error':abs(result['eigenvalues'][0]),'seconds':time.perf_counter()-start,
        'scope':'Full finite spectrum and D3 row decomposition; not a thermodynamic gap extrapolation.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();results=[case(n) for n in (4,6)]
    report={'host':platform.node(),'python':sys.version,'results':results,
        'references':[{'doi':'10.1103/PhysRevLett.59.799','url':'https://journals.aps.org/prl/abstract/10.1103/PhysRevLett.59.799',
            'role':'AKLT valence-bond Hamiltonian and exact zero-energy ground state in the shifted convention'},
            {'url':'https://quspin.github.io/QuSpin/','role':'independent finite-spectrum assembly'}],
        'packages':{key:importlib.metadata.version(key) for key in ('numpy','scipy','quspin','spglib')},
        'source_sha256':{str(p.relative_to(SCRIPTS)):hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ('common','quantum','research','three_dimensional') for p in sorted((SCRIPTS/folder).glob('*.py'))}}
    args.output.write_text(json.dumps(json_safe(report),indent=2,allow_nan=False)+'\n')
    print(json.dumps([{k:r[k] for k in ('N','max_energy_error','zero_ground_energy_error','seconds')} for r in results],indent=2))
