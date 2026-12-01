#!/usr/bin/env python3
"""Independent QuSpin/Padé audits; no expected answers enter product routing."""
import argparse
import hashlib
import importlib.metadata
import itertools
import json
from pathlib import Path
import platform
import sys
import time
import numpy as np
from scipy.linalg import expm
from quspin.basis import spin_basis_1d
from quspin.operators import hamiltonian

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS)); sys.path.insert(0,str(SCRIPTS/"quantum/tests"))
from test_retained_ed import pair_model,canonical
from helpers import chain_model
from common.canonical_hamiltonian import compile_canonical_hamiltonian
from quantum.thermal_driver import solve_generic_thermodynamics
from quantum.thermal_hamiltonian import local_hamiltonian
from quantum.thermal_trace import thermal_trace
from quantum.sse_driver import solve_sse
from research.contracts import json_safe


def reference(energies,temperatures,n=1):
    delta=energies-energies.min(); rows=[]
    for temperature in temperatures:
        weights=np.exp(-delta/temperature); logz=np.log(weights.sum()); weights/=weights.sum()
        mean=weights@delta
        rows.append({"temperature":temperature,"energy_per_site":float((mean+energies.min())/n),
            "heat_capacity_per_site":float(weights@(delta-mean)**2/(temperature**2*n)),
            "entropy_per_site":float((logz+mean/temperature)/n)})
    return rows


def compare(result,expected,stochastic=False,keys=("energy_per_site","heat_capacity_per_site","entropy_per_site")):
    checks=[]
    for row,ref in zip(result["grid"],expected):
        for key in keys:
            measured=row[key]; error=float(measured["value"]-ref[key]); stderr=measured.get("stderr") or 0.
            limit=max(1e-10,5*stderr) if stochastic else 1e-10
            checks.append({"temperature":row["temperature"],"quantity":key,"difference":error,
                "stderr":stderr,"sigma":abs(error)/stderr if stderr else None,"accepted":abs(error)<limit})
    assert all(c["accepted"] for c in checks),checks
    assert result["status"]=="ok",result.get("convergence",result.get("sampling"))
    return checks


def multiplet_case(n,method):
    spin=spin_basis_1d(n,S="1",pauli=0)
    couplings={"xx":.9,"yy":1.1,"zz":.7,"xy":.31,"yx":-.31}
    static=[[label,[[value,i,(i+1)%n] for i in range(n)]] for label,value in couplings.items()]
    static += [["x",[[.23,i] for i in range(n)]],["z",[[.17,i] for i in range(n)]],
               ["zz",[[.4,i,i] for i in range(n)]]]
    # QuSpin higher-spin bases expose ladder operators rather than x/y strings.
    expansion={"x":(("+",.5),("-",.5)),"y":(("+",-.5j),("-",.5j)),"z":(("z",1.),)}
    ladder=[]
    for label,terms in static:
        for factors in itertools.product(*(expansion[axis] for axis in label)):
            coefficient=np.prod([part[1] for part in factors])
            ladder.append(["".join(part[0] for part in factors),[[coefficient*term[0],*term[1:]] for term in terms]])
    static=ladder
    oracle=hamiltonian(static,[],basis=spin,dtype=np.complex128,check_symm=False,check_pcon=False)
    expected_energies=oracle.eigvalsh()
    plus=np.diag([np.sqrt(2),np.sqrt(2)],-1)
    x,y,z=(plus+plus.T)/2,(plus-plus.T)/(2j),np.diag([-1.,0.,1.])
    axes={"x":x,"y":y,"z":z}
    pair=sum(value*np.kron(axes[label[0]],axes[label[1]]) for label,value in couplings.items())
    onsite=.4*z@z+.23*x+.17*z
    # Rotate out of the spin basis: product route sees generic complex matrices.
    rng=np.random.default_rng(21); u,_=np.linalg.qr(rng.normal(size=(3,3))+1j*rng.normal(size=(3,3)))
    unitary=np.kron(u,u); pair=unitary.conj().T@pair@unitary; onsite=u.conj().T@onsite@u
    model=canonical(pair_model(3,[(0,onsite)],[(0,0,[1,0,0],pair)]))
    request={"supercell_shape":[n,1,1],"temperatures":[.2,.7,2.,10.],"quantum_method":method,
        "random_samples":96,"krylov_steps":100,"krylov_tolerance":1e-9,"seed":23,"max_memory_mb":2048}
    start=time.perf_counter(); result=solve_generic_thermodynamics(model,request)
    expected=reference(expected_energies,request["temperatures"],n)
    return {"name":f"rotated_complex_qutrit_N{n}_{method}","request":request,"result":result,
        "quspin_reference":expected,"checks":compare(result,expected,method=="tpq"),"seconds":time.perf_counter()-start}


def mixed_higher_body_case():
    dims=(2,3,2); rng=np.random.default_rng(51)
    a=rng.normal(size=(12,12))+1j*rng.normal(size=(12,12)); a=.2*(a+a.conj().T)
    op=local_hamiltonian(dims,[((2,0,1),a)])
    states=list(itertools.product(*(range(d) for d in dims)))
    mapping=[s[2]*6+s[0]*3+s[1] for s in states]
    full=a[np.ix_(mapping,mapping)]  # independent index embedding
    request={"temperatures":[.4,1.2,7.],"thermal_method":"exact","return_probabilities":True}
    result=thermal_trace(op,request); comparisons=[]
    for row in result["grid"]:
        beta=1/row["temperature"]; gibbs=expm(-beta*full); rho=gibbs/np.trace(gibbs)
        mean=np.trace(rho@full).real
        heat=beta**2*(np.trace(rho@full@full).real-mean**2)
        p_error=float(np.max(abs(np.asarray(row["basis_probabilities"])-rho.diagonal().real)))
        errors={"energy":abs(row["energy"]["value"]-mean),"heat_capacity":abs(row["heat_capacity"]["value"]-heat),
                "basis_probability":p_error}
        assert max(errors.values())<1e-10,errors
        comparisons.append({"temperature":row["temperature"],"absolute_errors":errors})
    return {"name":"mixed_2_3_2_three_body_vs_scipy_expm","request":request,"result":result,"checks":comparisons}


def sse_case():
    n=4; basis=spin_basis_1d(n,pauli=0)
    oracle=hamiltonian([[a,[[1.,i,(i+1)%n] for i in range(n)]] for a in ("xx","yy","zz")],[],
        basis=basis,dtype=np.float64,check_symm=False,check_pcon=False)
    request={"supercell_shape":[n,1,1],"spin":.5,"temperatures":[.5,1.5],"quantum_method":"sse",
        "burn_in":2000,"sweeps":12000,"chains":4,"seed":81,"max_memory_mb":512}
    start=time.perf_counter(); result=solve_sse(compile_canonical_hamiltonian(chain_model()),request)
    expected=reference(oracle.eigvalsh(),request["temperatures"],n)
    return {"name":"sign_free_SSE_N4","request":request,"result":result,"quspin_reference":expected,
        "checks":compare(result,expected,True,("energy_per_site","heat_capacity_per_site")),"seconds":time.perf_counter()-start}


if __name__=="__main__":
    parser=argparse.ArgumentParser(); parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--with-sse",action="store_true"); args=parser.parse_args()
    cases=[multiplet_case(4,"exact"),multiplet_case(6,"tpq"),mixed_higher_body_case()]
    if args.with_sse:
        cases.append(sse_case())
    report={"host":platform.node(),"python":sys.version,"cases":cases,
        "packages":{name:importlib.metadata.version(name) for name in ("numpy","scipy","quspin","spglib")},
        "source_sha256":{str(p.relative_to(SCRIPTS)):hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ("common","quantum","research","three_dimensional")
            for p in sorted((SCRIPTS/folder).glob("*.py"))},
        "references":["https://quspin.github.io/QuSpin/","https://arxiv.org/abs/1302.3138",
            "https://docs.scipy.org/doc/scipy/reference/generated/scipy.linalg.expm.html"]}
    args.output.write_text(json.dumps(json_safe(report),indent=2,allow_nan=False)+"\n")
    print(json.dumps([{k:case[k] for k in ("name","checks")} for case in cases],indent=2))
