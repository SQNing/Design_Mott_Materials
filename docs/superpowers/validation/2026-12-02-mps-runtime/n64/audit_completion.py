"""Audit all three completed N64 refinements and a completed-checkpoint restore.

Reads JSON only; never imports a solver or changes a checkpoint. The physical
convergence criteria come from the predeclared input. A separate 1e-12/site
comparison checks serialization/summary arithmetic, not physical convergence.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=Path, required=True)
    parser.add_argument('--result', type=Path, required=True)
    parser.add_argument('--resumed', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    raw = json.loads(args.rows.read_text())
    runs = {run['run']: run for run in raw['runs']}
    require(len(raw['runs']) == 3 and set(runs) == {1, 2, 3}, 'three refinement runs are required')
    require(all(run['complete'] for run in runs.values()), 'all refinement runs must be complete')
    require(raw['source_validation']['source_identity_verified'] is True, 'checkpoint reader source validation is missing')
    parameters = raw['parameters']
    expected = {'maxdim': 512, 'refined_maxdim': 1024, 'beta_step': .025,
                'cutoff': 1e-12, 'convergence_tolerance': 1e-4,
                'truncation_tolerance': 1e-8, 'betas': [.5, 1.]}
    require(all(parameters[key] == value for key, value in expected.items()), 'predeclared controls differ')
    require(raw['site_count'] == 64, 'this audit requires the N64 benchmark')
    n = raw['site_count']
    for number, chi, factor, steps in ((1, 512, 1, 40), (2, 512, 2, 80), (3, 1024, 2, 80)):
        run = runs[number]
        require((run['maxdim'], run['beta_step_factor'], run['steps_done']) == (chi, factor, steps),
                f'run {number}: completed controls or step count differ')
        require([row['beta'] for row in run['grid']] == parameters['betas'], f'run {number}: temperature grid differs')
        require(all(not row['observables'] for row in run['grid']), 'this thermodynamic audit does not cover extra observables')
    record, restored = (json.loads(path.read_text()) for path in (args.result, args.resumed))
    for item in (record, restored):
        require((item['method'], item['case'], item['site_count'], item['shape'], item['local_dimension'])
                == ('mps', 'spin1', n, [64, 1, 1], 3), 'benchmark model metadata differ')
        require(item['result']['parameters'] == parameters, 'result controls differ from checkpoint input')
        require(item['result']['ensemble'] == 'full_gibbs', 'the benchmark requires the full Gibbs ensemble')
    result = record['result']
    require(result['energy_offset'] == raw['energy_offset'], 'energy offset differs')
    require([row['beta'] for row in result['grid']] == parameters['betas'], 'result temperature grid differs')
    names = ('energy_centered', 'heat_capacity', 'entropy', 'log_partition_function_centered')
    summaries = []
    for index, row in enumerate(result['grid']):
        coarse, fine, bond = (runs[k]['grid'][index] for k in (1, 2, 3))
        time_differences = {key: abs(fine[key] - coarse[key]) / n for key in names}
        bond_differences = {key: abs(bond[key] - fine[key]) / n for key in names}
        maxima = {key: max(run['grid'][index][key] for run in runs.values()) for key in
                  ('maximum_relative_discarded_norm', 'maximum_norm_consistency_error')}
        moment_bound = max(run['grid'][index]['moment_roundoff_bound'] for run in runs.values()) / n
        require(all(math.isfinite(value) for value in [*time_differences.values(), *bond_differences.values(),
                                                     *maxima.values(), moment_bound]), 'nonfinite convergence diagnostic')
        diagnostics = row['diagnostics']
        require(diagnostics['time_step_differences'] == time_differences, 'reported time-step differences disagree with raw rows')
        require(diagnostics['bond_refinement_differences'] == bond_differences, 'reported bond differences disagree with raw rows')
        require(all(diagnostics[key] == value for key, value in maxima.items()), 'reported norm/truncation maximum differs')
        require(diagnostics['moment_roundoff_bound_per_site'] == moment_bound, 'reported roundoff bound differs')
        converged = (max(time_differences.values()) <= parameters['convergence_tolerance']
                     and max(bond_differences.values()) <= parameters['convergence_tolerance']
                     and max(maxima.values()) <= parameters['truncation_tolerance']
                     and moment_bound <= parameters['convergence_tolerance'])
        require(row['converged'] == converged, 'reported row convergence differs from the original criteria')
        expected_values = {'energy_per_site': (bond['energy_centered'] + raw['energy_offset']) / n,
                           'heat_capacity_per_site': bond['heat_capacity'] / n,
                           'entropy_per_site': bond['entropy'] / n,
                           'log_partition_function_per_site': (bond['log_partition_function_centered']
                                                              - row['beta'] * raw['energy_offset']) / n}
        actual_values = {key: row[key]['value'] for key in expected_values if key != 'log_partition_function_per_site'}
        actual_values['log_partition_function_per_site'] = row['log_partition_function']['value'] / n
        summary_differences = {key: abs(actual_values[key] - value) for key, value in expected_values.items()}
        require(all(math.isfinite(value) and value <= 1e-12 for value in summary_differences.values()),
                'per-site summary arithmetic differs from the raw bond-refined row')
        summaries.append({'beta': row['beta'], 'converged': converged, 'time_step_differences': time_differences,
                          'bond_refinement_differences': bond_differences, **maxima,
                          'moment_roundoff_bound_per_site': moment_bound, 'values': expected_values,
                          'summary_arithmetic_differences': summary_differences})
    passed = all(row['converged'] for row in summaries)
    require(result['status'] == ('ok' if passed else 'inconclusive') and result['converged'] == passed
            and result['convergence']['verified'] == passed, 'reported overall status disagrees with the diagnostics')
    require(restored['result']['grid'] == result['grid'], 'completed restore changed the scientific grid')
    require(restored['result']['status'] == result['status'], 'completed restore changed the status')
    require(restored['result']['converged'] == passed and restored['result']['convergence'] == result['convergence'],
            'completed restore changed the convergence metadata')
    require(record['source_hashes_at_start'] == restored['source_hashes_at_start'], 'restore source hashes differ')
    require((result['execution']['new_steps'], result['execution']['resumed_steps']) == (200, 0), 'original execution counts differ')
    require((restored['result']['execution']['new_steps'], restored['result']['execution']['resumed_steps']) == (0, 200),
            'completed restore performed new evolution or omitted restored steps')
    output = {'scope': 'Raw-checkpoint consistency, unchanged convergence criteria and completed-restore audit. '
              'Refinement differences are empirical checks, not rigorous error bounds.',
              'auditor_sha256': digest(Path(__file__)),
              'inputs': {name: {'path': str(path), 'sha256': digest(path)} for name, path in
                         (('rows', args.rows), ('original', args.result), ('resumed', args.resumed))},
              'source_validation': raw['source_validation'], 'parameters': parameters,
              'convergence_passed': passed, 'grid': summaries, 'restored_grid_identical': True,
              'original_new_steps': 200, 'restored_new_steps': 0, 'restored_steps': 200,
              'original_wall_seconds': record['wall_seconds'], 'restored_wall_seconds': restored['wall_seconds']}
    with args.output.open('x') as handle:
        handle.write(json.dumps(output, indent=2, allow_nan=False) + '\n')
    print(json.dumps({'output': str(args.output), 'convergence_passed': passed, 'restored_grid_identical': True}))


if __name__ == '__main__':
    main()
