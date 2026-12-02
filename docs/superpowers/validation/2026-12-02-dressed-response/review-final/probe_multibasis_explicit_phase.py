import json, numpy as np
from lswt.general_spectral_weights import general_spectral_weights
from quantum.tests.test_retained_ed import encoded
rng=np.random.default_rng(913)
d=3;L=6;positions=np.array([[.13,0,0],[.57,0,0]])
U=[]
for _ in range(2):
 a=rng.normal(size=(d,d))+1j*rng.normal(size=(d,d))
 u,r=np.linalg.qr(a);U.append(u)
D=[np.diag([0.,4.,6.]),np.diag([0.,5.,7.])]
pairs=[]
for R in (0,1):
 t=.12*(rng.normal(size=(2,2))+1j*rng.normal(size=(2,2)))
 k=np.zeros((d*d,d*d),complex)
 for a in range(1,d):
  for b in range(1,d):k[a*d,b]=t[a-1,b-1];k[b,a*d]=t[a-1,b-1].conjugate()
 pairs.append((R,k,t))
bare=[];corrections=[]
for _ in range(2):
 a=.1*(rng.normal(size=(d,d))+1j*rng.normal(size=(d,d)));bare.append(a+a.conj().T)
 a=.1*(rng.normal(size=(d*d,d*d))+1j*rng.normal(size=(d*d,d*d)));corrections.append(a+a.conj().T)
def ser(m):return [[{"real":float(z.real),"imag":float(z.imag)} for z in row] for row in np.asarray(m,complex)]
def ix(cell,site,a):return ((cell%L)*2+site)*2+a-1
H=np.zeros((4*L,4*L),complex)
for cell in range(L):
 for site in range(2):
  for a in range(1,d):H[ix(cell,site,a),ix(cell,site,a)]=D[site][a,a]
 for R,k,t in pairs:
  for a in range(1,d):
   for b in range(1,d):
    i,j=ix(cell,0,a),ix(cell+R,1,b);H[i,j]+=t[a-1,b-1];H[j,i]+=t[a-1,b-1].conjugate()
energies,vectors=np.linalg.eigh(H)
maximum=0.;cases=0;records=[]
for measured in ((0,),(0,1)):
 block={"schema_version":"local-observables/v1","operators":[]}
 for site in measured:
  p=np.kron(U[0],U[1])
  block["operators"].append({"observable_id":"M","site":site,"components":["v"],"units":"u","coordinate_frame":"input",
   "matrices":[encoded(U[site]@bare[site]@U[site].conj().T)],
   "bond_corrections":[{"source":0,"target":1,"translation":[1,0,0],"anchor":"source" if site==0 else "target","order":2,
     "matrices":[encoded(p@corrections[site]@p.conj().T)]}]})
 for cells in (1,2,3):
  for gauge in (False,True):
   payload={"payload_kind":"python_glswt_local_rays","local_dimension":d,"positions":positions.tolist(),"supercell_shape":[cells,1,1],
    "initial_local_rays":[{"cell":[c,0,0],"site":s,"vector":[{"real":float(z.real),"imag":float(z.imag)}
      for z in U[s][:,0]*np.exp(1j*(.17+.31*s+.43*c) if gauge else 0)]} for c in range(cells) for s in range(2)],
    "onsite_terms":[{"site":s,"matrix":ser(U[s]@D[s]@U[s].conj().T)} for s in range(2)],
    "pair_couplings":[{"source":0,"target":1,"R":[R,0,0],"pair_matrix":ser(np.kron(U[0],U[1])@k@np.kron(U[0],U[1]).conj().T)} for R,k,t in pairs]}
   payload["rotating_frame_realization"]={"kind":"site_phase_gauge","supercell_shape":[cells,1,1],
    "supercell_site_phases":[{"cell":[c,0,0],"site":s,"phase":.21+.19*s-.37*c} for c in range(cells) for s in range(2)]}
   payload["quadratic_phase_dressing_mode"]="explicit_block_dressing"
   qs=[1/L,2/L,4/L]
   out=general_spectral_weights(payload,block,[[q,0,0] for q in qs],{"spectral_weights":{"observable_id":"M"}})
   assert out["status"]=="ok",out
   for q,point in zip(qs,out["q_points"]):
    seed=np.zeros(4*L,complex)
    for cell in range(L):
     for site in measured:
      phase=np.exp(-2j*np.pi*q*(cell+positions[site,0]))/np.sqrt(L*len(measured))
      for a in range(1,d):seed[ix(cell,site,a)]+=phase*bare[site][a,0]
      source=cell if site==0 else cell-1
      for a in range(1,d):
       seed[ix(source,0,a)]+=phase*corrections[site][a*d,0]
       seed[ix(source+1,1,a)]+=phase*corrections[site][a,0]
    weights=abs(vectors.conj().T@seed)**2
    errors=[]
    for power in (0,1,2,3):
     expected=np.dot(energies**power,weights)
     actual=sum(b["omega"]**power*b["weight"] for b in point["bands"])
     errors.append(abs(actual-expected))
    maximum=max(maximum,max(errors));cases+=1
    records.append({"measured":measured,"cells":cells,"gauge":gauge,"q":q,"moment_errors":errors})
    assert max(errors)<1e-10,records[-1]
print(json.dumps({"cases":cases,"maximum_moment_error":maximum,"records":records}))
