"""Summarize an already audited N64 result; never runs a solver."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('result', 'audit', 'comparison', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    record = json.loads(args.result.read_text())
    audit = json.loads(args.audit.read_text())
    comparison = json.loads(args.comparison.read_text())
    if audit['inputs']['original']['sha256'] != digest(args.result):
        raise ValueError('the audited original differs from the result')
    matches = [item for item in comparison['comparisons'] if item['sha256'] == digest(args.result)]
    if len(matches) != 1:
        raise ValueError('exactly one matching MPS comparison is required')
    matched = matches[0]
    result = record['result']
    if result['status'] != 'ok' or not audit['convergence_passed'] or not audit['restored_grid_identical']:
        raise ValueError('this completion summary requires converged data and an identical completed restore')
    regions = {}
    for run in result['execution']['runs']:
        for name, value in run['cumulative_seconds'].items():
            regions.setdefault(name, []).append(value)
    regions = {name: math.fsum(values) for name, values in regions.items()}
    total = math.fsum(regions.values())
    grids = []
    for row, check, cross in zip(result['grid'], audit['grid'], matched['grid'], strict=True):
        if row['beta'] != check['beta'] or row['beta'] != cross['beta']:
            raise ValueError('temperature grids differ')
        grids.append({
            'temperature': row['temperature'], 'beta': row['beta'],
            'values_per_site': {**check['values'], 'free_energy_per_site': row['free_energy_per_site']['value']},
            'time_step_differences_per_site': check['time_step_differences'],
            'bond_refinement_differences_per_site': check['bond_refinement_differences'],
            'maximum_relative_discarded_norm': check['maximum_relative_discarded_norm'],
            'maximum_norm_consistency_error': check['maximum_norm_consistency_error'],
            'moment_roundoff_bound_per_site': check['moment_roundoff_bound_per_site'],
            'sse_comparison': cross['quantities'], 'sse_diagnostics_passed': cross['sse_diagnostics_passed'],
            'maximum_bond_dimensions': row['diagnostics']['maximum_bond_dimensions'],
            'state_tensor_bytes': [item['state_tensor_bytes'] for item in row['diagnostics']['tensor_storage']],
        })
    output = {
        'scope': 'Derived report of already audited finite-periodic N64 data. SSE standard errors '
                 'do not bound MPS bias; refinement differences are empirical diagnostics. '
                 'Shared host load and different work exclude controlled speedup claims. '
                 'Stored tensor sizes exclude solver temporaries and process runtime.',
        'summarizer_sha256': digest(Path(__file__)),
        'input_sha256': {name: digest(getattr(args, name)) for name in ('result', 'audit', 'comparison')},
        'status': result['status'], 'parameters': result['parameters'], 'ensemble': result['ensemble'],
        'original_wall_seconds': record['wall_seconds'], 'restored_wall_seconds': audit['restored_wall_seconds'],
        'total_cpu_seconds': record['total_cpu_seconds'],
        'parent_peak_rss_bytes': record['self_peak_rss_bytes_macos'],
        'largest_child_peak_rss_bytes': record['child_peak_rss_bytes_macos'],
        'largest_child_peak_rss_gib': record['child_peak_rss_bytes_macos'] / 1024**3,
        'estimated_workspace_bytes': result['estimated_workspace_bytes'],
        'estimated_workspace_gib': result['estimated_workspace_bytes'] / 1024**3,
        'original_new_steps': audit['original_new_steps'], 'restored_new_steps': audit['restored_new_steps'],
        'restored_steps': audit['restored_steps'], 'restored_grid_identical': audit['restored_grid_identical'],
        'measured_region_seconds': regions, 'measured_region_fractions': {key: value / total for key, value in regions.items()},
        'region_timing_scope': result['execution']['timing_scope'], 'grid': grids,
    }
    with args.output.open('x') as handle:
        handle.write(json.dumps(output, indent=2, allow_nan=False) + '\n')
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    main()
