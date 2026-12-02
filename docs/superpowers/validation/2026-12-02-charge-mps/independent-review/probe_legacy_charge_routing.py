import json
from quantum.tests.helpers import chain_model
from common.canonical_hamiltonian import compile_canonical_hamiltonian
from research.adapters import capability_for
from quantum.thermal_driver import uses_generic_thermal
from three_dimensional.workflow import run_three_dimensional_workflow
model=chain_model()
request={'task':'quantum_thermodynamics','spin':.5,'supercell_shape':[2,1,1],
    'temperatures':[1.], 'method':'ftlm','samples':4,'lanczos_steps':8,
    'charge_sectors':[{'name':'N','local_values':[0,1],'total':0}],'seed':1}
cap=capability_for(compile_canonical_hamiltonian(model),'quantum_thermodynamics',
    {k:v for k,v in request.items() if k!='task'})
result=run_three_dimensional_workflow(model,request)
print(json.dumps({'uses_generic':uses_generic_thermal(request),
    'capability':cap,'result':result},default=str))
