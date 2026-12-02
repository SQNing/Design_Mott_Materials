"""Audit-only sequential before/after timing with unchanged physical controls."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--baseline-root',type=Path,required=True,help='frozen skill root before runtime changes')
    parser.add_argument('--candidate-root',type=Path,default=Path(__file__).resolve().parents[3])
    parser.add_argument('--directory',type=Path,required=True)
    parser.add_argument('--sites',type=int,default=4,help='default allows the full Schmidt rank; larger values audit scaling separately')
    parser.add_argument('--maxdim',type=int,default=81)
    parser.add_argument('--beta-step',type=float,default=.0125)
    args=parser.parse_args();args.directory.mkdir(parents=True,exist_ok=True)
    shared=['spin1','--method','mps','--shape',str(args.sites),'1','1','--betas','.5','1',
            '--maxdim',str(args.maxdim),'--beta-step',str(args.beta_step),'--tolerance','1e-4','--folded-order']
    results={};sources={}
    for name,root,extra in [('baseline',args.baseline_root,[]),('candidate',args.candidate_root,[]),
        ('checkpoint',args.candidate_root,['--mps-checkpoint-dir',str(args.directory/'checkpoints'),'--mps-checkpoint-interval','5']),
        ('resumed',args.candidate_root,['--mps-checkpoint-dir',str(args.directory/'checkpoints'),'--mps-resume'])]:
        output=args.directory/(name+'.json');log=args.directory/(name+'.log')
        command=[sys.executable,str(root/'scripts/quantum/benchmarks/multilevel_sse_scaling.py'),*shared,*extra,'--output',str(output)]
        sources[name]={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for pattern in ('*.py','*.jl') for p in (root/'scripts/quantum').glob(pattern)}
        print('START',name,flush=True)
        with log.open('w') as handle:
            completed=subprocess.run(command,cwd=root,stdout=handle,stderr=subprocess.STDOUT)
        if completed.returncode not in (0,2) or not output.exists():raise RuntimeError(f'{name} failed; see {log}')
        record=json.loads(output.read_text());results[name]=record
        if record['result']['status'] not in {'ok','inconclusive'}:raise RuntimeError(f'{name}: {record["result"]}')
        print('DONE',name,record['result']['status'],record['wall_seconds'],flush=True)
    differences={}
    for name in ('candidate','checkpoint','resumed'):
        differences[name]={key:max(abs(a[key]['value']-b[key]['value']) for a,b in
            zip(results['baseline']['result']['grid'],results[name]['result']['grid']))
            for key in ('energy_per_site','heat_capacity_per_site','entropy_per_site','log_partition_function')}
    checks={'roundoff_agreement':all(error<=1e-8 for d in differences.values() for error in d.values()),
        'checkpoint_grid_exact':results['checkpoint']['result']['grid']==results['resumed']['result']['grid'],
        'resume_new_steps_zero':results['resumed']['result']['execution']['new_steps']==0}
    summary={'physical_differences_vs_baseline':differences,'checks':checks,
        'scientific_status':{name:r['result']['status'] for name,r in results.items()},
        'baseline_over_candidate_wall_time':results['baseline']['wall_seconds']/results['candidate']['wall_seconds'],
        'source_hashes':sources,
        'cases':{name:{key:r.get(key) for key in ('wall_seconds','self_peak_rss_bytes_macos','child_peak_rss_bytes_macos','total_cpu_seconds')}
                 for name,r in results.items()},
        'scope':'sequential runs on one host, same model and refinement settings; empirical timing, not a universal speed claim'}
    (args.directory/'comparison.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps({key:value for key,value in summary.items() if key!='source_hashes'}),flush=True)
    # Always preserve failed comparisons. At truncated degenerate Schmidt
    # boundaries, real and complex paths need not choose identical subspaces;
    # that does not waive this strict control or certify a scaling run's physics.
    assert all(checks.values()),checks


if __name__=='__main__':main()
