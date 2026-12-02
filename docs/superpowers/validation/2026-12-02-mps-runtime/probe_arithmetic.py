"""Audit-only isolate arithmetic dtype from the optimized gate update."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys
import time

parser=argparse.ArgumentParser()
parser.add_argument('--source-root',type=Path,required=True)
parser.add_argument('--records',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
sys.path.insert(0,str(args.source_root/'scripts'))
from quantum.thermal_mps import run_purification
candidate=json.loads((args.records/'candidate.json').read_text())
original=json.loads(Path(candidate['result']['input_payload_path']).read_text())
spec=copy.deepcopy(original)
assert spec['runtime']['checkpoint_dir'] is None
assert spec['arithmetic']=='real'
spec['arithmetic']='complex'
# Conservative diagnostic allowance for double-sized complex tensors. No
# Hamiltonian, order, temperature, truncation or refinement control is changed.
spec['estimated_workspace_bytes']*=2
assert spec['estimated_workspace_bytes']<spec['runtime']['max_checkpoint_bytes']
start=time.perf_counter();result=run_purification(spec)
record={'purpose':__doc__,'changes':['arithmetic=complex','double conservative workspace estimate'],
    'input':spec,'result':result,'wall_seconds':time.perf_counter()-start,
    'source_sha256':{str(p.relative_to(args.source_root)):hashlib.sha256(p.read_bytes()).hexdigest()
        for folder in ('quantum','common') for p in (args.source_root/'scripts'/folder).iterdir() if p.suffix in ('.py','.jl')}}
args.output.write_text(json.dumps(record,indent=2,allow_nan=False)+'\n')
assert result['status'] in ('ok','inconclusive'),result
record['differences']={}
for name in ('baseline','candidate'):
    other=json.loads((args.records/(name+'.json')).read_text())['result']
    record['differences'][name]=[{key:abs(row[key]['value']-reference[key]['value'])
        for key in ('energy_per_site','heat_capacity_per_site','entropy_per_site','log_partition_function')}
        for row,reference in zip(result['grid'],other['grid'])]
args.output.write_text(json.dumps(record,indent=2,allow_nan=False)+'\n')
print(json.dumps({'status':result['status'],'differences':record['differences']}),flush=True)
