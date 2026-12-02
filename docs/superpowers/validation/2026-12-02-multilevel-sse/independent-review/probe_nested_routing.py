import sys,json
sys.path.insert(0,sys.argv[1]+'/scripts')
from quantum.thermal_driver import uses_generic_thermal
from quantum.tests.helpers import chain_model
from common.canonical_hamiltonian import compile_canonical_hamiltonian
from research.adapters import capability_for
settings={'supercell_shape':[2,1,1],'spin':.5,'method':'ftlm','temperatures':[1.],
 'sse_settings':{'sse_charges':[{'name':'bad','local_values':[0,0]}]}}
print('uses_generic_thermal',uses_generic_thermal(settings))
print(json.dumps(capability_for(compile_canonical_hamiltonian(chain_model()),'quantum_thermodynamics',settings),default=str))

