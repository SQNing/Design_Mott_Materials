"""Report two completed time-step refinements without claiming bond convergence."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rows', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    record = json.loads(args.rows.read_text())
    runs = {run['run']: run for run in record['runs']}
    if len(runs) != len(record['runs']) or set(runs) != {1, 2}:
        raise ValueError('expected exactly the coarse and fine time-step runs')
    parameters = record['parameters']
    for number, factor in ((1, 1), (2, 2)):
        run = runs[number]
        if (not run['complete'] or run['maxdim'] != parameters['maxdim']
                or run['beta_step_factor'] != factor
                or [row['beta'] for row in run['grid']] != parameters['betas']):
            raise ValueError('time refinement controls or completed temperature grid differ')
    n = record['site_count']
    if not isinstance(n, int) or n <= 0:
        raise ValueError('positive site count required')
    offset = record['energy_offset']
    rows = []
    names = {'energy_per_site': 'energy_centered', 'heat_capacity_per_site': 'heat_capacity',
             'entropy_per_site': 'entropy', 'log_partition_function_per_site': 'log_partition_function_centered'}
    for coarse, fine in zip(runs[1]['grid'], runs[2]['grid']):
        beta = coarse['beta']
        quantities = {}
        for public, raw in names.items():
            shift = offset if raw == 'energy_centered' else -beta * offset if raw == 'log_partition_function_centered' else 0.
            values = [(run[raw] + shift) / n for run in (coarse, fine)]
            if not all(math.isfinite(x) for x in values):
                raise ValueError('nonfinite thermodynamic value')
            difference = abs(fine[raw] - coarse[raw]) / n
            quantities[public] = {'coarse': values[0], 'fine': values[1], 'absolute_difference': difference}
        rows.append({'beta': beta, 'temperature': 1 / beta, 'quantities': quantities,
                     'time_refinement_within_threshold': all(q['absolute_difference'] <= parameters['convergence_tolerance'] for q in quantities.values())})
    output = {'status': 'partial', 'scope': 'Two completed time-step runs only. '
              'The independent bond/cutoff refinement is still required; no final convergence status follows.',
              'rows_path': str(args.rows), 'rows_sha256': hashlib.sha256(args.rows.read_bytes()).hexdigest(),
              'source_validation': record['source_validation'], 'site_count': n, 'parameters': parameters,
              'maximum_relative_discarded_norm': {str(k): v['maximum_relative_discarded_norm'] for k, v in runs.items()},
              'grid': rows}
    args.output.write_text(json.dumps(output, indent=2, allow_nan=False) + '\n')
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    main()
