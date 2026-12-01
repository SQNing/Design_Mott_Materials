#!/usr/bin/env python3
"""Independent finite Heisenberg/AKLT Lehmann, correlation and entropy checks."""
import argparse,hashlib,importlib.metadata,json,platform,sys,time
from pathlib import Path
import numpy as np
from scipy import sparse
from quspin.basis import spin_basis_1d
from quspin.operators import hamiltonian
SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS));sys.path.insert(0,str(SCRIPTS/'quantum/tests'))
from test_retained_ed import pair_model,canonical,encoded
from quantum.product_sectors import solve_product_ed
from research.contracts import json_safe,restore_complex


def bins(energies,weights,tol=1e-8):
    result=[]
    for energy,weight in sorted(zip(energies,weights)):
        if result and abs(energy-result[-1][0])<tol:result[-1][1]+=float(weight)
        else:result.append([float(energy),float(weight)])
    return [row for row in result if row[1]>1e-12]


def case(n,spin):
    start=time.perf_counter();d=int(2*spin+1)
    basis=spin_basis_1d(n,S='1' if spin==1 else '1/2',pauli=0)
    def qop(string,couplings):
        return hamiltonian([[string,couplings]],[],basis=basis,dtype=np.complex128,
            check_symm=False,check_pcon=False,check_herm=False).tocsr()
    oracle=sparse.csr_matrix((basis.Ns,basis.Ns),dtype=complex)
    for i in range(n):
        j=(i+1)%n
        bond=qop('zz',[[1.,i,j]])+.5*qop('+-',[[1.,i,j]])+.5*qop('-+',[[1.,i,j]])
        oracle+=bond+bond@bond/3+sparse.eye(basis.Ns)*2/3 if spin==1 else bond
    energies,vec=np.linalg.eigh(oracle.toarray());ground=vec[:,0]
    raising=qop('+',[[1.,0]])
    oracle_bins=bins(energies-energies[0],abs(vec.conj().T@(raising@ground))**2)
    m=np.arange(spin,-spin-1,-1)
    plus=np.diag(np.sqrt(spin*(spin+1)-m[1:]*(m[1:]+1)),1)
    x,y,z=(plus+plus.T)/2,(plus-plus.T)/(2j),np.diag(m)
    dot=np.kron(x,x)+np.kron(y,y)+np.kron(z,z)
    pair=dot+dot@dot/3+2*np.eye(d*d)/3 if spin==1 else dot
    raw=pair_model(d,[],[(0,0,[1,0,0],pair)])
    raw['physical_observables']={'schema_version':'local-observables/v1','operators':[{
        'observable_id':'spin','site':0,'basis_ref':'basis:retained_local',
        'components':['x','y','z'],'units':'hbar','coordinate_frame':'global_cartesian',
        'matrices':[encoded(a) for a in (x,y,z)]}]}
    charge={'name':'two_M','local_values':(2*m).astype(int).tolist(),'total':0}
    translation=list(range(1,n))+[0]
    request={'supercell_shape':[n,1,1],'max_memory_mb':2048,'eigenvalues':1,
        'charge_sectors':[charge],
        'symmetry_sector':{'generators':[{'name':'T','sites':translation}],
            'characters':{'T':1 if spin==1 else (-1)**(n//2)}},
        'eigenstate_analysis':{'charges':[{'name':'Mx','observable_id':'spin','component':'x'}]},
        'observables':['entanglement','physical_correlations','physical_observables'],
        'eigenstate_transitions':{'operators':[{'name':'Splus_0','terms':[{'sites':[0],'matrix':encoded(plus)}]}],
            'targets':[{'name':'Mplus1','charge_sectors':[{**charge,'total':2}],'eigenvalues':'all'}]}}
    result=solve_product_ed(canonical(raw),request)
    transition=result['eigenstate_transitions']['operators'][0];target=transition['targets'][0]
    actual_bins=bins(np.array(target['energy_differences'])[:,0],np.array(target['weights'])[:,0])
    np.testing.assert_allclose(actual_bins,oracle_bins,atol=1e-10)
    # QuSpin uses decreasing occupation codes; map explicitly to our
    # first-site-major basis ordered by Sz=+S,...,-S.
    dense=np.empty(d**n,complex);dense[d**n-1-np.array(basis.states,dtype=int)]=ground
    p=np.linalg.svd(dense.reshape(d**(n//2),-1),compute_uv=False)**2
    entropy=-sum(v*np.log2(v) for v in p if v>0)
    state=result['eigenstate_analysis']['states'][0]
    measured=state['physical_observables']['operators'][0]
    correlations=np.asarray(restore_complex(measured['correlations']['tensor']))
    corr_ref=np.array([[np.vdot(ground,qop('zz',[[1.,i,j]])@ground) if i!=j else
        np.vdot(ground,qop('z',[[1.,i]])@(qop('z',[[1.,i]])@ground)) for j in range(n)] for i in range(n)])
    errors={'ground_energy':abs(result['eigenvalues'][0]-energies[0]),
        'spectral_gap_bins':float(np.max(abs(np.asarray(actual_bins)[:,0]-np.asarray(oracle_bins)[:,0]))),
        'degenerate_spectral_weights':float(np.max(abs(np.asarray(actual_bins)[:,1]-np.asarray(oracle_bins)[:,1]))),
        'entropy_bits':abs(state['properties']['entanglement']['von_neumann_entropy']-entropy),
        'zz_correlations':float(np.max(abs(correlations[:,2,:,2]-corr_ref))),
        'local_raising_sum_rule':abs(transition['total_strength'][0]-2*spin*(spin+1)/3),
        'unresolved_weight':target['unresolved_strength'][0]}
    assert result['status']=='ok' and max(errors.values())<1e-9,(result['status'],errors)
    return {'model':'AKLT' if spin==1 else 'antiferromagnetic Heisenberg','N':n,'spin':spin,
        'coupling_J':1.,'boundary':'periodic','errors':errors,'quspin_ground_energy':float(energies[0]),
        'quspin_entropy_bits':float(entropy),'quspin_energy_weight_bins':oracle_bins,
        'calculated_energy_weight_bins':actual_bins,'request':request,'calculation':result,
        'seconds':time.perf_counter()-start,
        'scope':'finite periodic chain; complete positive-magnetization target sector, independent full-space QuSpin reference'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    results=[case(n,spin) for spin in (.5,1.) for n in (4,6)]
    report={'host':platform.node(),'python':sys.version,'results':results,
        'references':[{'doi':'10.1103/PhysRevLett.59.799','url':'https://journals.aps.org/prl/abstract/10.1103/PhysRevLett.59.799'},
            {'url':'https://quspin.github.io/QuSpin/','role':'independent complete finite Hamiltonian and operator construction'}],
        'packages':{key:importlib.metadata.version(key) for key in ('numpy','scipy','quspin','spglib')},
        'source_sha256':{str(p.relative_to(SCRIPTS)):hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ('common','quantum','research','three_dimensional') for p in sorted((SCRIPTS/folder).glob('*.py'))}}
    args.output.write_text(json.dumps(json_safe(report),indent=2,allow_nan=False)+'\n')
    print(json.dumps([{k:r[k] for k in ('model','N','errors','seconds')} for r in results],indent=2))
