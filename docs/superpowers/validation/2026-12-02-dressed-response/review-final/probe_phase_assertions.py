import math, numpy as np
from common.accurate_sums import reciprocal_phase
for cell in (2**53+1,-2**53-1,np.int64(2**53+1)):
    assert reciprocal_phase([.5,0,0],[0.,0,0],cell=[cell,0,0]) == -1
for q in (1e-30,-1e-30):
    assert reciprocal_phase([q,0,0],[1.,0,0]).imag == -2*math.pi*q
for pos in (.25,.13):
    ref=reciprocal_phase([1.,0,0],[pos,0,0])
    assert all(reciprocal_phase([1.,0,0],[pos,0,0],cell=[cell,0,0])==ref for cell in (0,1,2,3,2**53+1))
print("PASS integer parity, signed tiny momentum, exact reciprocal periods")
