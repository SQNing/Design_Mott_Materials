"""Bind N64 result records to their frozen sources and reviewed integration.

This is audit infrastructure, not a solver. The original job predates F5 and
the SSE CLI additions; only the exact previously reviewed hash pairs qualify.
"""
import argparse
import hashlib
import json
from pathlib import Path


CLI_PAIR = (
    '69e71b47ccf1c4dbaeda5ebcfb52e08495adb6468e4b678d2b77c16cac4c6179',
    'd613359c14a109068616ae67679e6a03db3d555f7a5f3913a6c0c87febd97cb1',
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--current-manifest', type=Path, required=True)
    parser.add_argument('--integration-audit', type=Path, required=True)
    parser.add_argument('--record-snapshot', type=Path, nargs=2, action='append', required=True,
                        metavar=('RECORD', 'SCRIPTS_ROOT'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    current = json.loads(args.current_manifest.read_text())
    prior = json.loads(args.integration_audit.read_text())
    reviewed = {key: (value['frozen'], value['integrated'])
                for key, value in prior['combined_source_changes'].items()}
    reviewed['benchmark'] = CLI_PAIR
    records = []
    for path, scripts in args.record_snapshot:
        record = json.loads(path.read_text())
        recorded = record['source_hashes_at_start']
        if len(recorded) != 88 or recorded.keys() != current['source_hashes'].keys():
            raise ValueError(f'{path}: source inventory differs')
        differences = {}
        for key, expected in recorded.items():
            source = scripts / ('quantum/benchmarks/multilevel_sse_scaling.py' if key == 'benchmark' else key)
            if not source.is_file() or digest(source) != expected:
                raise ValueError(f'{path}: frozen source differs: {key}')
            integrated = current['source_hashes'][key]
            if integrated != expected:
                if reviewed.get(key) != (expected, integrated):
                    raise ValueError(f'{path}: source difference lacks an exact reviewed pair: {key}')
                differences[key] = {'frozen': expected, 'integrated': integrated}
        if set(differences) != set(reviewed):
            raise ValueError(f'{path}: expected F5 and benchmark differences are missing')
        records.append({'path': str(path), 'sha256': digest(path), 'scripts_root': str(scripts),
                        'source_count': len(recorded), 'all_frozen_sources_match': True,
                        'reviewed_integration_differences': differences})
    output = {
        'scope': 'The long run and completed restore use the original frozen snapshot. '
                 'Four exact F5 source changes and one SSE-only benchmark CLI change separate '
                 'it from the integrated source manifest. Thermal MPS files are identical. '
                 'This is provenance verification, not a new execution of integrated main.',
        'auditor_sha256': digest(Path(__file__)), 'current_manifest': current,
        'current_manifest_sha256': digest(args.current_manifest),
        'previous_integration_audit_sha256': digest(args.integration_audit),
        'previous_integration_evidence': prior['combined_validation'], 'records': records,
    }
    with args.output.open('x') as handle:
        handle.write(json.dumps(output, indent=2, allow_nan=False) + '\n')
    print(json.dumps({'output': str(args.output), 'records_verified': len(records)}))


if __name__ == '__main__':
    main()
