import itertools, sys, json
from types import SimpleNamespace
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import spsolve
sys.path.insert(0,sys.argv[1]+'/scripts')
from quantum.sse_multilevel import scattering_options, prepare_multilevel_operators
import quantum.sse_multilevel as sm

def audit(q):
 d=3
 sums=np.array([q[0][a]+q[1][b] for a,b in itertools.product(range(d),repeat=2)])
 rng=np.random.default_rng(712)
 w=rng.uniform(.1,1,(9,9)); w=(w+w.T)/2; w[sums[:,None]!=sums[None,:]]=0
 w+=10*np.eye(9)
 kernel={'sites':[0,1],'dimensions':[3,3],'charges':q,'matrix':w}
 states=[]
 for a,b in itertools.product(range(9),repeat=2):
  if w[a,b]>0:
   da=(a//d,a%d); db=(b//d,b%d)
   states.append(da+db+db+da)
 lookup={s:i for i,s in enumerate(states)}
 links=(6,7,4,5,2,3,0,1)
 transition=np.zeros((len(states),len(states)))
 maxwork=0
 for source, codes0 in enumerate(states):
  for start in range(8):
   initial=codes0[start]
   for new0 in range(d):
    if new0==initial:continue
    key0=(codes0,start,new0); keys=[key0]; seen={key0:0}; rows=[]
    index=0
    while index<len(keys):
     codes,entrance,new=keys[index]; vertex,leg=divmod(entrance,4)
     middle=list(codes[4*vertex:4*vertex+4]); assert middle[leg]!=new
     middle[leg]=new
     row=[]
     for option in scattering_options(kernel,middle):
      final=list(codes);final[4*vertex:4*vertex+4]=middle
      ex=4*vertex+option['leg'];final[ex]=option['digit'];nxt=links[ex]
      final=tuple(final)
      done=ex==start or nxt==start
      if ex==start:assert option['digit']==initial
      elif nxt==start:assert option['digit']==final[start]
      if done:
       assert all(final[i]==final[links[i]] for i in range(8))
       target=lookup[final];row.append((True,target,option['probability']))
      else:
       key=(final,nxt,option['digit'])
       if key not in seen:
        seen[key]=len(keys);keys.append(key)
        assert len(keys)<20000
       row.append((False,seen[key],option['probability']))
     rows.append(row);index+=1
    maxwork=max(maxwork,len(keys))
    rr=[];cc=[];dd=[];rhs=np.zeros((len(keys),len(states)))
    for i,row in enumerate(rows):
     rr.append(i);cc.append(i);dd.append(1.)
     for absorbed,j,p in row:
      if absorbed:rhs[i,j]+=p
      else:rr.append(i);cc.append(j);dd.append(-p)
    result=spsolve(csr_matrix((dd,(rr,cc)),shape=(len(keys),len(keys))).tocsc(),rhs)
    transition[source]+=result[0]/(8*(d-1))
 weight=np.array([w[s[2]*d+s[3],s[0]*d+s[1]]**2 for s in states]);weight/=weight.sum()
 flow=weight[:,None]*transition
 return {'charges':q,'closed_states':len(states),'max_open_states':maxwork,
   'row_error':float(abs(transition.sum(1)-1).max()),
   'balance_error':float(abs(flow-flow.T).max()),
   'stationary_error':float(abs(weight@transition-weight).max()),
   'connected_pairs':int(np.count_nonzero(transition>1e-14))}

print(json.dumps([audit([[0,1,2],[0,1,2]]),audit([[0,1,3],[0,2,3]])],indent=2),flush=True)
class AllocationBeforeGuard(Exception):pass
def guarded_range(*args):
 if len(args)==1 and args[0]>10000:raise AllocationBeforeGuard('default charge list constructed before memory guard')
 return range(*args)
sm.range=guarded_range
try:
 prepare_multilevel_operators(SimpleNamespace(site_count=1,local_dimension=10000000,basis_count=1,terms=[]),{},1024**2)
except Exception as exc:
 print('RESOURCE_PROBE',type(exc).__name__,str(exc),flush=True)

