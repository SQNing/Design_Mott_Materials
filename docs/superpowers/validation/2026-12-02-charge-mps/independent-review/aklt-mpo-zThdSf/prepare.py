import json,numpy as np
from quantum.tests.test_retained_ed import pair_model,canonical,dense_reference
from quantum.mpo_compiler import compile_retained_opsum
n=4;d=3;order=[2,0,3,1]
z=np.diag([-1.,0.,1.]);plus=np.sqrt(2)*np.diag(np.ones(2),-1)
dot=np.kron(z,z)+.5*(np.kron(plus,plus.T)+np.kron(plus.T,plus))
pair=dot+dot@dot/3+2*np.eye(9)/3
raw=pair_model(d,[],[(0,0,[1,0,0],pair)])
expected=dense_reference(d,[n,1,1],1,[],[(0,0,[1,0,0],pair)])
expected=expected.reshape([d]*(2*n)).transpose(order+[n+i for i in order]).reshape(d**n,d**n)
settings={'supercell_shape':[n,1,1],'mps_order':order,'observables':False,'dmrg_maxdim':16}
specs=[compile_retained_opsum(canonical(raw),settings),
       compile_retained_opsum(canonical(raw),{**settings,'charge_sectors':[{'name':'Sz','local_values':[-1,0,1],'total':0}]})]
with open('payload.json','w') as f:json.dump({'specs':specs,'expected':{'real':expected.real.tolist(),'imag':expected.imag.tolist()}},f)
