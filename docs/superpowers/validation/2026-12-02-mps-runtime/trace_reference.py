"""Independent full-space spin-one ring Gibbs trace for the runtime control."""
import argparse
import json
from pathlib import Path
import numpy as np
from scipy.special import logsumexp

parser=argparse.ArgumentParser()
parser.add_argument('--directory',type=Path,required=True)
args=parser.parse_args();n=4
z=np.diag([-1.,0.,1.]);raising=np.diag([np.sqrt(2.),np.sqrt(2.)],-1)
components=[(raising+raising.T)/2,(raising-raising.T)/(2j),z]
h=np.zeros((3**n,3**n),complex)
for i in range(n):
    j=(i+1)%n
    for matrix in components:
        term=np.ones((1,1))
        for site in range(n):term=np.kron(term,matrix if site in (i,j) else np.eye(3))
        h+=term
energies=np.linalg.eigvalsh(h);rows=[]
for beta in (.5,1.):
    shifted=energies-energies[0];weight=np.exp(-beta*shifted-logsumexp(-beta*shifted))
    energy=float(weight@energies);heat=float(beta**2*(weight@(energies-energy)**2))
    logz=float(-beta*energies[0]+logsumexp(-beta*shifted))
    rows.append({'beta':beta,'energy_per_site':energy/n,'heat_capacity_per_site':heat/n,
        'entropy_per_site':(logz+beta*energy)/n,'log_partition_function':logz})
comparison={}
for name in ('baseline','candidate','checkpoint','resumed'):
    result=json.loads((args.directory/(name+'.json')).read_text())['result']
    comparison[name]={'status':result['status'],'errors':[
        {key:abs(row[key]['value']-reference[key]) for key in reference if key!='beta'}
        for row,reference in zip(result['grid'],rows)]}
record={'scope':__doc__,'hamiltonian':'sum_i Si.S(i+1), S=1, J=1, periodic N4, ascending Sz; every bond once',
    'reference_method':'independent Cartesian spin-component Kronecker assembly; NumPy full Hermitian eigensystem and stable Gibbs trace',
    'energies':energies.tolist(),'reference_grid':rows,'comparison':comparison}
(args.directory/'dense-reference.json').write_text(json.dumps(record,indent=2,allow_nan=False)+'\n')
print(json.dumps(comparison),flush=True)
assert all(value['status']=='ok' for value in comparison.values())
assert all(error/(n if key=='log_partition_function' else 1)<1e-4 for value in comparison.values()
    for row in value['errors'] for key,error in row.items())
