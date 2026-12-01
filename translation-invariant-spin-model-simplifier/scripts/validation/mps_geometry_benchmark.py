#!/usr/bin/env python3
"""Audit actual ITensor/NetKet ground-state routes against independent QuSpin."""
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
from quspin.basis import spin_basis_1d
from quspin.operators import hamiltonian

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
sys.path.insert(0,str(SCRIPTS/"quantum/tests"))
from helpers import spin_bond_model
from three_dimensional.workflow import run_three_dimensional_workflow


def run_case(name,shape,couplings,method,**settings):
    cells=list(itertools.product(*(range(x) for x in shape)))
    lookup={c:i for i,c in enumerate(cells)}
    edges=[]
    bonds=[]
    for axis,xyz in couplings:
        translation=[0,0,0]; translation[axis]=1
        bonds.append((0,0,translation,np.diag(xyz)))
        for i,c in enumerate(cells):
            target=list(c); target[axis]=(target[axis]+1)%shape[axis]
            edges.append((i,lookup[tuple(target)],xyz))
    basis=spin_basis_1d(len(cells),pauli=0)
    oracle=hamiltonian([[op,[[xyz[a],i,j] for i,j,xyz in edges]]
        for a,op in enumerate(("xx","yy","zz"))],[],basis=basis,dtype=np.float64,
        check_herm=True,check_symm=False,check_pcon=False)
    expected=float(oracle.eigvalsh()[0])
    request={"task":"quantum_ground_state_"+method,"spin":.5,"supercell_shape":shape,
             "observables":False,"seed":17,"max_memory_mb":4096,**settings}
    start=time.perf_counter()
    result=run_three_dimensional_workflow(spin_bond_model(np.eye(3),[[0,0,0]],bonds),request)
    calc=result.get("calculation",{})
    if "energy" not in calc:
        raise RuntimeError(str(result))
    error=float(calc["energy"]-expected)
    tolerance=1e-8 if method=="dmrg" else 2e-3
    assert -1e-9<error<tolerance,(name,error,result)
    return {"name":name,"request":request,"quspin_ground_energy":expected,
        "variational_energy_error":error,"seconds":time.perf_counter()-start,"result":result}


if __name__=="__main__":
    parser=argparse.ArgumentParser(); parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    cases=[run_case("cubic_2x2x2",[2,2,2],[(a,[1.,1.,1.]) for a in range(3)],"dmrg",
                    dmrg_sweeps=8,dmrg_maxdim=64,dmrg_cutoff=1e-14),
           run_case("easy_axis_ferromagnet_full_space",[4,1,1],[(0,[-.2,-.2,-1.])],"dmrg",
                    dmrg_sweeps=8,dmrg_maxdim=32),
           run_case("netket_full_sum_ferromagnet",[4,1,1],[(0,[-.2,-.2,-1.])],"vmc",
                    vmc_sampler="full_sum",vmc_n_iter=350,vmc_crosscheck=False,
                    vmc_variance_tol=1e-3)]
    report={"host":platform.node(),"python":sys.version,
        "packages":{n:importlib.metadata.version(n) for n in ("numpy","scipy","quspin")},
        "source_sha256":{str(p.relative_to(SCRIPTS)):hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ("common","quantum","three_dimensional","research")
            for p in sorted((SCRIPTS/folder).glob("*")) if p.suffix in {".py",".jl"}},
        "reference":"https://quspin.github.io/QuSpin/","cases":cases}
    args.output.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps([{k:c[k] for k in ("name","quspin_ground_energy","variational_energy_error","seconds")}
                      for c in cases],indent=2))
