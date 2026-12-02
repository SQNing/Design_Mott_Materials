"""Audit-only sequential timing of identical serial/parallel SSE requests."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--directory',type=Path,required=True)
    args=parser.parse_args();root=args.directory.resolve();root.mkdir(parents=True,exist_ok=True)
    script=Path(__file__).with_name('multilevel_sse_scaling.py')
    cases=[('square256-serial',16,1,'serial',False),
           ('square256-parallel',16,4,'parallel',False),
           ('square256-resumed',16,2,'parallel',True),
           ('square1024-parallel',32,4,'large',False)]
    records={};environment=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',PYTHONDONTWRITEBYTECODE='1')
    for name,length,workers,checkpoint,resume in cases:
        command=[sys.executable,str(script),'spin1','--shape',str(length),str(length),'1',
            '--betas','.5','--workers',str(workers),'--checkpoint-dir',str(root/('checkpoints-'+checkpoint)),
            '--checkpoint-interval','100','--output',str(root/(name+'.json'))]
        if resume:command.append('--resume')
        print('START',name,flush=True)
        with (root/(name+'.log')).open('w') as log:
            completed=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,env=environment)
        if completed.returncode not in (0,2) or not (root/(name+'.json')).exists():
            raise RuntimeError(f'{name} failed with code {completed.returncode}; inspect its log')
        record=json.loads((root/(name+'.json')).read_text());records[name]=record
        print('DONE',name,record['result']['status'],record['wall_seconds'],flush=True)
    serial=records['square256-serial'];parallel=records['square256-parallel'];resumed=records['square256-resumed']
    equal=serial['result']['grid']==parallel['result']['grid']==resumed['result']['grid']
    if not equal:raise AssertionError('serial, parallel and resumed scientific records differ')
    comparison={'scientific_records_identical':equal,
        'serial_over_parallel_wall_time':serial['wall_seconds']/parallel['wall_seconds'],
        'cases':{name:{k:record[k] for k in ('site_count','wall_seconds','self_peak_rss_bytes_macos',
            'child_peak_rss_bytes_macos','total_cpu_seconds')}|{'status':record['result']['status']}
            for name,record in records.items()},
        'scope':'sequential cases on one host, identical sampling controls; child RSS is not aggregate; N1024 is a scale/statistical check, not an exact-spectrum comparison'}
    (root/'runtime-comparison.json').write_text(json.dumps(comparison,indent=2)+'\n')
    print(json.dumps(comparison),flush=True)


if __name__=='__main__':main()
