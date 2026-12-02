"""Compare completed generic SSE output to one explicitly identified paper row."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result', type=Path)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    record = json.loads(args.result.read_text())
    reference = json.loads(args.reference.read_text())
    n = reference['site_count']
    side = reference['linear_size']
    if record['method'] != 'sse' or record['case'] != 'spin1' or record['local_dimension'] != 3:
        raise ValueError('this paper row requires the spin-one SSE benchmark')
    if record['shape'] != [side, side, 1] or record['site_count'] != n:
        raise ValueError('finite geometry does not match the selected paper row')
    result = record['result']
    if result['site_count'] != n or result['supercell_shape'] != [side, side, 1] or result['local_dimension'] != 3:
        raise ValueError('solver result geometry disagrees with the benchmark metadata')
    q = reference['comparison_convention']['order_momentum_reciprocal_lattice_units']
    if record['request'].get('order_momentum') != q or result['order_momentum'] != q:
        raise ValueError('the measured Fourier momentum does not match the paper row')
    if result['physical_definition']['component'] != 'z':
        raise ValueError('comparison requires the supplied Sz component')
    if len(result['grid']) != 1 or result['grid'][0]['temperature'] != reference['temperature_over_J']:
        raise ValueError('temperature grid does not match the selected paper row')
    row = result['grid'][0]
    measured = {'uniform_susceptibility_per_site': row['uniform_susceptibility_per_site'],
        'staggered_structure_factor': {k: n * row['order_parameter_squared'][k] for k in ('value', 'stderr')}}
    comparisons = {}
    for name, actual in measured.items():
        target = reference['references'][name]
        if not all(math.isfinite(x) for x in (actual['value'], actual['stderr'], target['value'], target['stderr'])):
            raise ValueError('nonfinite comparison value')
        if actual['stderr'] < 0 or target['stderr'] < 0:
            raise ValueError('negative standard error')
        combined = math.hypot(actual['stderr'], target['stderr'])
        difference = actual['value'] - target['value']
        comparisons[name] = {'actual': actual, 'paper': target, 'difference': difference,
            'combined_stderr': combined, 'difference_over_combined_stderr': difference / combined if combined else None}
    output = {'reference': reference, 'result_path': str(args.result),
        'result_sha256': hashlib.sha256(args.result.read_bytes()).hexdigest(),
        'reference_sha256': hashlib.sha256(args.reference.read_bytes()).hexdigest(),
        'sampler_status': result['status'], 'diagnostics': row['diagnostics'],
        'request': record['request'], 'comparisons': comparisons,
        'scope': 'Postprocessing only. Literature and spinforge statistical errors are combined in quadrature; '
        'this does not bound finite-size or unstated-boundary differences, prove equilibration, '
        'or choose an acceptance status/seed by agreement.'}
    args.output.write_text(json.dumps(output, indent=2, allow_nan=False) + '\n')
    print(json.dumps({'sampler_status': result['status'], 'comparisons': comparisons}, indent=2))


if __name__ == '__main__':
    main()
