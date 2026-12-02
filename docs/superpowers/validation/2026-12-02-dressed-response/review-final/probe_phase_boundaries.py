import json,math,numpy as np
from common.accurate_sums import reciprocal_phase
out=[]
for q in (1e-30,-1e-30):
 z=reciprocal_phase([q,0,0],[1.,0,0])
 out.append({"kind":"tiny_q","q":q,"phase":[z.real,z.imag],"relative_imag_error":abs(z.imag/(-2*math.pi*q)-1)})
for cell in (2**53,2**53+1,-2**53-1):
 z=reciprocal_phase([.5,0,0],[0.,0,0],cell=[cell,0,0])
 out.append({"kind":"integer_parity","cell":cell,"expected":-1 if cell%2 else 1,"phase":[z.real,z.imag]})
for position in (.25,.13):
 zs=[reciprocal_phase([1.,0,0],[position,0,0],cell=[cell,0,0]) for cell in range(4)]
 out.append({"kind":"fractional_basis","position":position,"all_cells_exactly_equal":all(z==zs[0] for z in zs),"phase":[zs[0].real,zs[0].imag]})
print(json.dumps(out))
