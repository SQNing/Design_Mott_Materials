#!/usr/bin/env python3
"""Audit corrected response on a finite transverse-field Ising ring.

The public model route computes the response without literature identifiers.
Full occupation-basis embedding and a dense Lehmann trace are test-only oracles.
Pair corrections below are explicitly specified probes, not claimed coefficients
from Pfeuty or from an electronic downfolding calculation.
"""
import argparse
import hashlib
import importlib.metadata
import json
import platform
import sys
import time
from pathlib import Path

import numpy as np

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
from quantum.tests.test_dressed_observables import corrected_model,embed
from quantum.tests.test_retained_ed import canonical,run_ed
from quantum.tests.test_dressed_response import exact_operator
from quantum.dmrg_driver import solve_quantum_dmrg
from research.contracts import restore_complex


def run(directory,sites):
    raw,bare,left,right=corrected_model()
    raw['provenance']={'source':'Explicit finite TFIM response audit; generic retained model'}
    h=sum(embed(bare[0],[i],sites)+embed(np.kron(bare[1],bare[1]),[i,(i+1)%sites],sites) for i in range(sites))
    energies,states=np.linalg.eigh(h);ground=states[:,0]
    base={'observable_id':'moment','component':'b','momenta':[[0.,0.,0.],[1/sites,0.,0.],[.5,0.,0.]],
        'frequency_grid':np.linspace(-2.,18.,401).tolist(),'broadening':{'kind':'lorentzian','gamma':.2}}
    ed_request={'supercell_shape':[sites,1,1],'eigenvalues':1,'observables':False,
        'dynamics':{**base,'lanczos_steps':2**sites}}
    start=time.perf_counter();ed,_=run_ed(directory/'ed',raw,**ed_request)
    ed_seconds=time.perf_counter()-start
    mps_request={'supercell_shape':[sites,1,1],'dmrg_sweeps':16,'dmrg_maxdim':32,'dmrg_cutoff':1e-14,
        'dmrg_variance_tol':1e-12,'dmrg_energy_tol':1e-13,'observables':False,
        'mps_order':list(range(0,sites,2))+list(range(1,sites,2)),'seed':31,
        'dynamics':{**base,'time_step':.01,'time_steps':100,'maxdim':32,'cutoff':1e-13,
            'convergence_tolerance':.003,'broadening':{'kind':'lorentzian','gamma':8.}}}
    # The intentionally non-geometric ordering also exercises ordered pair MPOs.
    start=time.perf_counter();mps=solve_quantum_dmrg(canonical(raw),mps_request)
    mps_seconds=time.perf_counter()-start
    record={'model':raw,'sites':sites,'hamiltonian_convention':'H=sum_i (Z_i + X_i X_(i+1)), Pauli eigenvalues +/-1; periodic even ring',
        'observable_convention':'O_i=X_i+0.07 Y_i X_(i+1)-0.09 X_(i-1) Z_i; source and target anchors explicit',
        'operator_scope':'Complete explicitly supplied low-energy probe; coefficients are audit inputs, not extracted from the reference paper',
        'ed_request':ed_request,'ed_result':ed,'mps_request':mps_request,'mps_result':mps,
        'seconds':{'ed':ed_seconds,'mps':mps_seconds},'oracle_energies':energies.tolist(),
        'independent_critical_even_ring_energy':float(-2/np.sin(np.pi/(2*sites)))}
    # Preserve raw failed calculations too, before assessing their status.
    output=directory/'tfim-response.json'
    output.write_text(json.dumps(record,indent=2,allow_nan=False)+'\n')
    assert ed['scientific_status']=='usable_within_scope',ed
    assert mps['status']=='ok',mps
    ed_points=ed['calculation']['observables']['dynamic']['response']['q_points']
    mps_points=mps['observables']['dynamic']['response']['q_points']
    comparisons=[]
    for ep,mp in zip(ed_points,mps_points):
        acted=exact_operator(bare,left,right,sites,ep['q'][0])@ground
        seed=acted-np.vdot(ground,acted)*ground
        weights=abs(states.conj().T@seed)**2;gaps=energies-energies[0]
        grid=np.asarray(base['frequency_grid']);gamma=base['broadening']['gamma']
        spectrum=np.sum(weights[:,None]*gamma/np.pi/((grid[None,:]-gaps[:,None])**2+gamma**2),axis=0)
        times=np.asarray(mp['times']);correlation=np.sum(weights[:,None]*np.exp(-1j*gaps[:,None]*times),axis=0)
        comparisons.append({'q':ep['q'],'oracle_weight':float(weights.sum()),
            'ed_spectrum_max_error':float(np.max(abs(np.asarray(ep['spectral_density'])-spectrum))),
            'ed_weight_error':abs(ep['sum_rule']['equal_time_connected']-float(weights.sum())),
            'mps_weight_error':abs(mp['sum_rule']['equal_time_connected']-float(weights.sum())),
            'mps_correlation_max_error':float(np.max(abs(np.asarray(restore_complex(mp['correlation']))-correlation))),
            'mps_correlation_relative_error':float(np.max(abs(np.asarray(restore_complex(mp['correlation']))-correlation))/weights.sum())})
    record['comparisons']=comparisons
    record['ground_energy_errors']={'mps_vs_dense':abs(mps['energy']-float(energies[0])),
        'dense_vs_free_fermion':abs(float(energies[0])-record['independent_critical_even_ring_energy'])}
    record['reference']={'url':'https://doi.org/10.1016/0003-4916(70)90270-8',
        'title':'Pfeuty (1970), The one-dimensional Ising model with a transverse field',
        'scope':'TFIM model family and free-fermion solution; even critical ring energy uses the stated Pauli convention. Dressed spectral oracle is our finite full-space calculation.'}
    record['environment']={'host':platform.node(),'python':sys.version,
        'packages':{name:importlib.metadata.version(name) for name in ('numpy','scipy')}}
    record['source_sha256']={str(p.relative_to(SCRIPTS)):hashlib.sha256(p.read_bytes()).hexdigest()
        for folder in ('common','quantum','research','lswt') for p in sorted((SCRIPTS/folder).iterdir()) if p.suffix in ('.py','.jl')}
    record['source_sha256'][str(Path(__file__).relative_to(SCRIPTS))]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    output.write_text(json.dumps(record,indent=2,allow_nan=False)+'\n')
    print(json.dumps({'ground_energy_errors':record['ground_energy_errors'],'comparisons':comparisons}),flush=True)
    assert max(record['ground_energy_errors'].values())<1e-9
    assert all(row['ed_spectrum_max_error']<1e-9 and row['ed_weight_error']<1e-10
        and row['mps_weight_error']<1e-8 and row['mps_correlation_relative_error']<3e-4 for row in comparisons)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,required=True)
    parser.add_argument('--sites',type=int,default=6)
    args=parser.parse_args()
    if args.sites<4 or args.sites%2:parser.error('this finite-ring audit requires even --sites >=4')
    args.directory.mkdir(parents=True,exist_ok=True)
    run(args.directory,args.sites)
