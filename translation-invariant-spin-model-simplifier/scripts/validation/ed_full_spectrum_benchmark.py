#!/usr/bin/env python3
"""Audit only: generic ED versus independently assembled QuSpin Hamiltonians.

Run on the designated compute host with QuSpin installed. --large also runs
the N=24, Sz=0, k=0 chain, retaining numerical evidence for a million-state
particle sector without changing the product model/solver selection.
"""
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

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
sys.path.insert(0,str(SCRIPTS/"quantum"/"tests"))
from helpers import chain_model
from three_dimensional.workflow import run_three_dimensional_workflow


def compare(n,sector=False):
    options = dict(Nup=n//2,kblock=0) if sector else {}
    basis = spin_basis_1d(n,pauli=0,**options)
    edges = [[1.,i,(i+1)%n] for i in range(n)]
    ladder = [[.5,i,(i+1)%n] for i in range(n)]
    reference = hamiltonian([["zz",edges],["+-",ladder],["-+",ladder]],[],
                             basis=basis,dtype=np.float64)
    start = time.perf_counter()
    expected = (np.sort(reference.eigsh(k=2,which="SA",return_eigenvectors=False,tol=1e-12))
                if sector else reference.eigvalsh())
    oracle_seconds = time.perf_counter()-start
    settings = dict(task="quantum_low_energy",spin=.5,supercell_shape=[n,1,1],
                    eigenvalues=2 if sector else "all",max_memory_mb=8192,
                    eigenvalues_only=not sector,seed=7,tolerance=1e-12)
    if sector:
        settings.update(sz_total=0,momentum=[0,0,0])
    start = time.perf_counter()
    result = run_three_dimensional_workflow(chain_model(),settings)
    elapsed = time.perf_counter()-start
    if result["status"] != "ok":
        raise RuntimeError(str(result))
    calc = result["calculation"]
    error = float(np.max(abs(np.asarray(calc["eigenvalues"])-expected)))
    if error > 1e-9 or calc["sector"]["sector_dimension"] != basis.Ns:
        raise AssertionError((n,error,calc["sector"],basis.Ns))
    return dict(N=n,request=settings,calculation=calc,quspin_eigenvalues=expected.tolist(),
                quspin_dimension=int(basis.Ns),max_energy_error=error,
                spinforge_seconds=elapsed,quspin_diagonalization_seconds=oracle_seconds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--large",action="store_true")
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    records = [compare(n) for n in (4,6)]
    if args.large:
        records.append(compare(24,True))
    result = dict(host=platform.node(),python=sys.version,
        packages={name:importlib.metadata.version(name) for name in ("numpy","scipy","quspin","spglib")},
        source_sha256={str(p.relative_to(SCRIPTS)):hashlib.sha256(p.read_bytes()).hexdigest()
                       for folder in ("common","quantum","three_dimensional")
                       for p in sorted((SCRIPTS/folder).glob("*.py"))},
        reference="https://quspin.github.io/QuSpin/generated/quspin.basis.spin_basis_1d.html",
        results=records)
    args.output.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps([{k:r[k] for k in ("N","quspin_dimension","max_energy_error","spinforge_seconds")} for r in records],indent=2))
