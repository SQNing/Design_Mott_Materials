"""Postprocess audit files only; references never enter production solvers."""
import argparse
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('directory',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();records={}
    names=['final-spin1-chain6','spin1-chain6-independent','spin1-quspin6',
           'final-spin3half-chain4','spin3half-quspin4','final-spin1-chain64',
           'final-spin1-square256','stable-spin1-square256','final-su3-chain256',
           'spin1-mps64','spin1-mps64-refined']
    for name in names:
        path=args.directory/(name+'.json')
        if path.exists():records[name]=json.loads(path.read_text())
    summaries={}
    for name,record in records.items():
        result=record['result'];rows=[]
        for row in result['grid']:
            fields={k:row[k] for k in ['beta','temperature','converged','energy_per_site','heat_capacity_per_site',
                    'uniform_susceptibility_per_site','energy','heat_capacity','log_partition_function'] if k in row}
            diagnostic=row.get('diagnostics',{})
            if 'estimators' in diagnostic:
                estimators=diagnostic['estimators']
                fields['diagnostics']={'passed':diagnostic['passed'],'failures':diagnostic['failures'],
                    'max_split_rhat':max(e['split_rhat'] for e in estimators if e['split_rhat'] is not None),
                    'min_effective_samples_per_chain':min(min(e['effective_samples']) for e in estimators if e['effective_samples']),
                    'block_size_samples':diagnostic['block_size_samples']}
                fields['trace_verified']=all(c['trace_verified'] for c in row['chains'])
                fields['max_expansion_order']=max(c['maximum_expansion_order'] for c in row['chains'])
                fields['max_cache_entries']=max(c['scattering_cache_entries'] for c in row['chains'])
            elif diagnostic:
                fields['diagnostics']={k:diagnostic[k] for k in ['time_step_differences',
                    'bond_refinement_differences','maximum_relative_discarded_norm','maximum_bond_dimensions']}
            rows.append(fields)
        summaries[name]={'status':result['status'],'site_count':record['site_count'],
            'wall_seconds':record['wall_seconds'],'self_peak_rss_bytes_macos':record['self_peak_rss_bytes_macos'],
            'child_peak_rss_bytes_macos':record['child_peak_rss_bytes_macos'],'grid':rows}
    comparisons=[]
    for source,reference in [('final-spin1-chain6','spin1-quspin6'),
            ('spin1-chain6-independent','spin1-quspin6'),('final-spin3half-chain4','spin3half-quspin4'),
            ('final-spin1-chain64','spin1-mps64'),('final-spin1-chain64','spin1-mps64-refined')]:
        if source not in records or reference not in records:continue
        a,b=records[source],records[reference]
        for actual,expected in zip(a['result']['grid'],b['result']['grid']):
            beta=expected['beta']
            if abs(1/actual['temperature']-beta)>1e-12:raise ValueError('temperature mismatch')
            fields={}
            for key,extensive in [('energy_per_site','energy'),('heat_capacity_per_site','heat_capacity')]:
                value=expected[key] if key in expected else expected[extensive]['value']/b['site_count']
                if isinstance(value,dict):value=value['value']
                measured=actual[key]
                fields[key]={'sse_value':measured['value'],'sse_stderr':measured['stderr'],
                    'reference_value':value,'difference':measured['value']-value,
                    'difference_over_sse_stderr':(measured['value']-value)/measured['stderr']}
            comparisons.append({'source':source,'reference':reference,'beta':beta,
                'reference_status':b['result']['status'],
                'reference_row_converged':expected.get('converged'),'quantities':fields})
    result={'cases':summaries,'comparisons':comparisons,'missing_cases':sorted(set(names)-set(records)),
            'scope':'finite systems; SSE statistical errors exclude MPS step/bond bias and finite-size effects; retain all initial and refined attempts'}
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__=='__main__':main()
