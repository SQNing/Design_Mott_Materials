"""Solve a supplied finite Hermitian matrix/local-operator thermal problem."""
import argparse
import json
from pathlib import Path
from research.contracts import restore_complex,json_safe
from quantum.thermal_hamiltonian import matrix_hamiltonian,local_hamiltonian
from quantum.thermal_trace import thermal_trace


def run_input(payload):
    payload=restore_complex(payload)
    if not isinstance(payload,dict) or set(payload)-{"hamiltonian","settings","observables"}:
        raise ValueError("input requires only hamiltonian, settings and optional observables")
    settings=payload.get("settings",{})
    source=payload["hamiltonian"]
    if not isinstance(source,dict) or set(source)-{"matrix","terms","local_dimensions","energy_offset"}:
        raise ValueError("unknown Hamiltonian fields; supply matrix or local terms, local_dimensions, energy_offset")
    memory=settings.get("max_memory_mb",512)
    if "matrix" in source and "terms" in source:
        raise ValueError("choose matrix or local terms")
    if "matrix" in source:
        h=matrix_hamiltonian(source["matrix"],local_dimensions=source.get("local_dimensions"),
            energy_offset=source.get("energy_offset",0.),max_memory_mb=memory)
    else:
        if any(not isinstance(t,dict) or set(t)!={"sites","matrix"} for t in source["terms"]):
            raise ValueError("local terms require exactly sites and matrix")
        h=local_hamiltonian(source["local_dimensions"],[(t["sites"],t["matrix"]) for t in source["terms"]],
            energy_offset=source.get("energy_offset",0.),max_memory_mb=memory)
    return thermal_trace(h,settings,observables=payload.get("observables"))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path); parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    try:
        result=run_input(json.loads(args.input.read_text()))
    except (ValueError,TypeError,KeyError,OverflowError) as exc:
        result={"status":"invalid_request","blocker":str(exc)}
    content=json.dumps(json_safe(result),indent=2,allow_nan=False)+"\n"
    if args.output:
        args.output.write_text(content)
    else:
        print(content,end="")
    return 0 if result["status"]=="ok" else 1


if __name__=="__main__":
    raise SystemExit(main())
