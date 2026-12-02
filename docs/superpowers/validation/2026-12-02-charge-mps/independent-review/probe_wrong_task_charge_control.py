import json
from quantum.tests.helpers import kitaev_chain_model
from common.canonical_hamiltonian import compile_canonical_hamiltonian
from quantum.thermal_driver import _spin_system
from quantum.mpo_compiler import compile_opsum
model=compile_canonical_hamiltonian(kitaev_chain_model())
request={'supercell_shape':[2,1,1],'spin':.5,
    'conserved_charges':[{'name':'N','local_values':[0,1]}]}
spec=compile_opsum(_spin_system(model,request),.5,request)
print(json.dumps({'accepted':True,'requested_charge':request['conserved_charges'],
    'conserve_sz':spec['conserve_sz'],'has_charge_symmetry':'charge_symmetry' in spec}))
