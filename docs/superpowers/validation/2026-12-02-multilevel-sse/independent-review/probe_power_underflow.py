import sys,json,numpy as np
sys.path.insert(0,sys.argv[1]+'/scripts')
from quantum.sse_multilevel import _measurement,constant_columns
from quantum.sse_driver import _estimator
count=4096
kernel={'sites':[0],'matrix':np.diag([1.,2.,3.]),'dimensions':[3],'charges':[[0,1,2]]}
plan={'moment_values':np.zeros((1,3)),'moment_offsets':np.array([1e-80]),
 'order_phases':np.ones(1,complex),'correlation_pairs':[],'beta':1.,
 'kernels':[kernel],'site_count':1,'measured_site_count':1,'constant_offset':0.}
row=_measurement(np.array([0]),np.zeros((count,4),int),np.zeros(count,int),[kernel],plan)
print(json.dumps({'source':sys.argv[1],'n':count,'observed_order2':row[7],'observed_order4':row[8],
 'representable_expected_order4':float((1e-80)**4),
 'binder':float(_estimator(np.array(row),plan,1.)[5]),
 'expected_binder':2/3,'analytic_constant_columns':sorted(constant_columns(plan))},indent=2))

