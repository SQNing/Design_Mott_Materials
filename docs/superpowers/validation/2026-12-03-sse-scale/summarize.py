"""Summarize completed SSE audit records; never feeds values into a solver."""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path


def summarize(path):
    record = json.loads(path.read_text())
    if record['method'] != 'sse':
        raise ValueError('expected an SSE benchmark record')
    result = record['result']
    rows = []
    for row in result['grid']:
        diagnostic = row['diagnostics']
        estimators = diagnostic['estimators']
        rhats = [e['split_rhat'] for e in estimators if e['split_rhat'] is not None]
        effective = [v for e in estimators for v in e['effective_samples']]
        rows.append({'temperature': row['temperature'],
            'energy_per_site': row['energy_per_site'], 'heat_capacity_per_site': row['heat_capacity_per_site'],
            'diagnostics_passed': diagnostic['passed'], 'diagnostic_failures': diagnostic['failures'],
            'max_split_rhat': max(rhats, default=None),
            'min_effective_samples_per_chain': min(effective, default=None),
            'block_size_samples': diagnostic['block_size_samples'],
            'blocks_per_chain': diagnostic['blocks_per_chain'],
            'trace_verified': all(c['trace_verified'] for c in row['chains']),
            'maximum_expansion_order': max(c['maximum_expansion_order'] for c in row['chains']),
            'maximum_cache_entries': max(c['scattering_cache_entries'] for c in row['chains'])})
    return {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'case': record['case'], 'shape': record['shape'], 'site_count': record['site_count'],
        'local_dimension': record['local_dimension'], 'model_hash': result['model_hash'],
        'status': result['status'], 'request': record['request'],
        'wall_seconds': record['wall_seconds'], 'self_peak_rss_bytes_macos': record['self_peak_rss_bytes_macos'],
        'child_peak_rss_bytes_macos': record['child_peak_rss_bytes_macos'],
        'total_cpu_seconds': record.get('total_cpu_seconds'),
        'resource_scope': record['resource_scope'],
        'compilation': {k: result['compilation'][k] for k in
            ('algorithm', 'estimated_workspace_bytes', 'string_length', 'expansion_tail_bound')},
        'grid': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('records', type=Path, nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    records = [summarize(p) for p in args.records]
    comparisons = []
    for old, new in itertools.combinations(records, 2):
        if any(old[k] != new[k] for k in ('model_hash', 'shape', 'local_dimension', 'site_count')):
            continue
        if old['request']['seed'] == new['request']['seed']:
            continue
        a = {row['temperature']: row for row in old['grid']}
        b = {row['temperature']: row for row in new['grid']}
        if len(a) != len(old['grid']) or len(b) != len(new['grid']) or a.keys() != b.keys():
            raise ValueError('matching models have incompatible temperature grids')
        for temperature in a:
            quantities = {}
            for key in ('energy_per_site', 'heat_capacity_per_site'):
                prior, refined = a[temperature][key], b[temperature][key]
                combined = math.hypot(prior['stderr'], refined['stderr'])
                difference = refined['value'] - prior['value']
                quantities[key] = {'new_minus_old': difference, 'combined_stderr': combined,
                    'difference_over_combined_stderr': difference / combined if combined else None,
                    'old_stderr_over_new': prior['stderr'] / refined['stderr'] if refined['stderr'] else None}
            comparisons.append({'old': old['path'], 'new': new['path'], 'temperature': temperature,
                'quantities': quantities})
    result = {'records': records, 'independent_seed_comparisons': comparisons,
        'scope': 'Finite-system SSE diagnostics and block-jackknife errors. Comparisons require the same '
        'finite model and different seeds; quadrature assumes independent statistical errors. '
        'Diagnostics are empirical checks, not an equilibration proof or a thermodynamic-limit error bound. '
        'No acceptance decision or solver parameter is selected by agreement with these comparisons.'}
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')
    print(json.dumps({'output': str(args.output), 'statuses': [r['status'] for r in records]}))


if __name__ == '__main__':
    main()
