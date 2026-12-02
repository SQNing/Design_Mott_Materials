"""Audit JSON output from the periodic Heisenberg benchmark, never solver input."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def load(path, method):
    record = json.loads(path.read_text())
    if record['method'] != method or record['result']['status'] not in ('ok', 'inconclusive'):
        raise ValueError(f'{path}: not a completed {method} result')
    rows = {}
    for row in record['result']['grid']:
        beta = row['beta'] if method == 'mps' else 1 / row['temperature']
        if not math.isfinite(beta) or beta <= 0 or beta in rows:
            raise ValueError(f'{path}: invalid or duplicate inverse temperature')
        rows[beta] = row
    if not rows:
        raise ValueError(f'{path}: empty temperature grid')
    return record, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sse', type=Path, required=True)
    parser.add_argument('--mps', type=Path, nargs='+', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    reference, reference_rows = load(args.sse, 'sse')
    comparisons = []
    for path in args.mps:
        record, rows = load(path, 'mps')
        for key in ('case', 'site_count', 'shape', 'local_dimension'):
            if record[key] != reference[key]:
                raise ValueError(f'{path}: incompatible {key}')
        if rows.keys() != reference_rows.keys():
            raise ValueError(f'{path}: temperature grids differ')
        compared = []
        for beta, row in rows.items():
            sse = reference_rows[beta]
            quantities = {}
            for key in ('energy_per_site', 'heat_capacity_per_site'):
                actual = row[key]['value']
                expected, stderr = sse[key]['value'], sse[key]['stderr']
                if not all(math.isfinite(x) for x in (actual, expected, stderr)) or stderr < 0:
                    raise ValueError(f'{path}: invalid thermodynamic data')
                quantities[key] = {'mps_value': actual, 'sse_value': expected,
                    'sse_stderr': stderr, 'mps_minus_sse': actual - expected,
                    'difference_over_sse_stderr': (actual - expected) / stderr if stderr else None,
                    'mps_refinement_difference': row[key]['refinement_difference']}
            compared.append({'beta': beta, 'temperature': 1 / beta,
                'mps_row_converged': row['converged'],
                'sse_diagnostics_passed': sse['diagnostics']['passed'],
                'mps_diagnostics': row['diagnostics'], 'quantities': quantities})
        comparisons.append({'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'status': record['result']['status'], 'request': record['request'],
            'convergence': record['result']['convergence'],
            'backend': record['result']['backend'],
            'execution': record['result'].get('execution'),
            'wall_seconds': record['wall_seconds'],
            'child_peak_rss_bytes_macos': record['child_peak_rss_bytes_macos'],
            'grid': compared})
    result = {'scope': 'Finite periodic benchmark, matching case/shape/local dimension/site count. '
        'Model equivalence also relies on the separately retained source audit. '
        'SSE standard errors exclude MPS step/bond bias and finite-size effects. '
        'Cross-method agreement does not override a failed MPS refinement check. '
        'Concurrent host load and different controls prevent a controlled speedup claim.',
        'reference': {'path': str(args.sse), 'sha256': hashlib.sha256(args.sse.read_bytes()).hexdigest(),
            'status': reference['result']['status'], 'request': reference['request']},
        'comparisons': comparisons}
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')
    print(json.dumps({'output': str(args.output), 'mps_statuses': [x['status'] for x in comparisons]}))


if __name__ == '__main__':
    main()
