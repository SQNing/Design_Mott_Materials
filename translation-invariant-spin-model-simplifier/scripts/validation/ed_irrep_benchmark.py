#!/usr/bin/env python3
"""Audit: N/Sz + momentum + reflection + spin-inversion against QuSpin."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import sys
import time
import numpy as np
from quspin.basis import spin_basis_1d
from quspin.operators import hamiltonian

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
sys.path.insert(0,str(SCRIPTS/"quantum"/"tests"))
from helpers import chain_model
from three_dimensional.workflow import run_three_dimensional_workflow
from test_retained_ed import pair_model,canonical
from quantum.product_sectors import solve_product_ed


def compare(n):
    basis=spin_basis_1d(n,Nup=n//2,kblock=0,pblock=1,zblock=1,pauli=0)
    edges=[[1.,i,(i+1)%n] for i in range(n)]
    ladder=[[.5,i,(i+1)%n] for i in range(n)]
    oracle=hamiltonian([["zz",edges],["+-",ladder],["-+",ladder]],[],basis=basis,dtype=np.float64)
    expected=np.sort(oracle.eigsh(k=2,which="SA",return_eigenvectors=False,tol=1e-12))
    settings={"task":"quantum_low_energy","spin":.5,"supercell_shape":[n,1,1],"sz_total":0,
        "momentum":[0,0,0],"eigenvalues":2,"max_memory_mb":16384,"seed":7,"tolerance":1e-12,
        "symmetry_sector":{"generators":[{"name":"reflection","sites":list(range(n-1,-1,-1))},
            {"name":"spin_flip","local_permutation":[1,0]}],"characters":{"reflection":1,"spin_flip":1}}}
    start=time.perf_counter()
    result=run_three_dimensional_workflow(chain_model(),settings)
    if result["status"]!="ok":
        raise RuntimeError(str(result))
    calculation=result["calculation"]
    error=float(np.max(abs(expected-np.asarray(calculation["eigenvalues"]))))
    assert error<1e-9 and basis.Ns==calculation["sector"]["sector_dimension"],(error,basis.Ns,calculation)
    return {"N":n,"request":settings,"calculation":calculation,"quspin_dimension":int(basis.Ns),
        "quspin_eigenvalues":expected.tolist(),"max_energy_error":error,"spinforge_seconds":time.perf_counter()-start}


def retained_compare():
    n=6
    basis=spin_basis_1d(n,S="1",Nup=n)
    edges=[[1.,i,(i+1)%n] for i in range(n)]
    ladder=[[.5,i,(i+1)%n] for i in range(n)]
    oracle=hamiltonian([["zz",edges],["+-",ladder],["-+",ladder]],[],basis=basis,dtype=np.float64)
    expected=oracle.eigvalsh()
    plus=np.diag([np.sqrt(2),np.sqrt(2)],-1)
    x,y,z=(plus+plus.T)/2,(plus-plus.T)/(2j),np.diag([-1.,0.,1.])
    pair=np.kron(x,x)+np.kron(y,y)+np.kron(z,z)
    model=canonical(pair_model(3,[],[(0,0,[1,0,0],pair)]))
    settings={"supercell_shape":[n,1,1],"eigenvalues":"all","max_memory_mb":1024,
        "charge_sectors":[{"name":"N","local_values":[0,1,2],"total":n}],
        "symmetry_sector":{"generators":[{"name":"T","sites":list(range(1,n))+[0]},
                                           {"name":"P","sites":list(range(n-1,-1,-1))}]}}
    start=time.perf_counter()
    calculation=solve_product_ed(model,settings)
    error=float(np.max(abs(expected-np.asarray(calculation["eigenvalues"]))))
    assert error<1e-9 and calculation["spectrum_complete"]
    assert calculation["sector"]["sector_dimension"]==basis.Ns
    return {"N":n,"local_dimension":3,"request":settings,"calculation":calculation,
        "quspin_dimension":int(basis.Ns),"quspin_eigenvalues":expected.tolist(),"max_energy_error":error,
        "spinforge_seconds":time.perf_counter()-start}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--large",action="store_true")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    results=[compare(n) for n in ([12,24] if args.large else [12])]+[retained_compare()]
    report={"host":platform.node(),"python":sys.version,
        "packages":{name:importlib.metadata.version(name) for name in ("numpy","scipy","quspin","spglib")},
        "source_sha256":{str(p.relative_to(SCRIPTS)):hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ("common","quantum","three_dimensional") for p in sorted((SCRIPTS/folder).glob("*.py"))},
        "reference":"https://quspin.github.io/QuSpin/generated/quspin.basis.spin_basis_1d.html","results":results}
    args.output.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps([{k:r[k] for k in ("N","quspin_dimension","max_energy_error","spinforge_seconds")} for r in results],indent=2))
