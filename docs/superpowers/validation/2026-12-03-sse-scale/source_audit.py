"""Verify completed benchmark records against frozen sources and the merge candidate."""
import argparse
import hashlib
import json
from pathlib import Path


# These are the independently reviewed r1/r2 CLI versions, not a general
# exemption for unreviewed benchmark changes that could alter the model.
REVIEWED_CLI_PAIR = frozenset({
    '70ac1d46a38f8239c666f026a2511bcb6fb94d521ee188906e0ad8fd65d131ef',
    'd613359c14a109068616ae67679e6a03db3d555f7a5f3913a6c0c87febd97cb1',
})


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--current-manifest', type=Path, required=True)
    parser.add_argument('--record-snapshot', type=Path, nargs=2, action='append', required=True,
                        metavar=('RECORD', 'SCRIPTS_ROOT'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    current = json.loads(args.current_manifest.read_text())
    records = []
    for path, scripts in args.record_snapshot:
        record = json.loads(path.read_text())
        recorded = record['source_hashes_at_start']
        if recorded.keys() != current['source_hashes'].keys():
            raise ValueError(f'{path}: source inventory differs from the merge candidate')
        snapshot_mismatches = []
        candidate_differences = []
        for key, expected in recorded.items():
            source = scripts / ('quantum/benchmarks/multilevel_sse_scaling.py' if key == 'benchmark' else key)
            if not source.is_file() or digest(source) != expected:
                snapshot_mismatches.append(key)
            actual = current['source_hashes'][key]
            if actual != expected:
                candidate_differences.append({'path': key, 'recorded': expected, 'candidate': actual})
        if snapshot_mismatches:
            raise ValueError(f'{path}: frozen sources differ: {snapshot_mismatches}')
        numerical_changes = [x for x in candidate_differences if x['path'] != 'benchmark']
        if numerical_changes:
            raise ValueError(f'{path}: numerical sources differ from candidate: {numerical_changes}')
        for difference in candidate_differences:
            if frozenset((difference['recorded'], difference['candidate'])) != REVIEWED_CLI_PAIR:
                raise ValueError(f'{path}: benchmark source difference requires independent review')
        records.append({'path': str(path), 'sha256': digest(path), 'scripts_root': str(scripts),
                        'source_count': len(recorded), 'all_frozen_sources_match': True,
                        'numerical_sources_match_candidate': True,
                        'candidate_differences': candidate_differences})
    output = {'auditor_sha256': digest(Path(__file__)),
              'current_manifest': current, 'current_manifest_sha256': digest(args.current_manifest),
              'records': records,
              'reviewed_cli_pair': sorted(REVIEWED_CLI_PAIR),
              'scope': 'Hash identity of the numerical Python/Julia sources recorded by the benchmark, '
              'plus its CLI. Only the explicitly identified r1/r2 CLI difference is accepted as reviewed; '
              'this does not claim identity of unrecorded dependencies or a new numerical execution.'}
    args.output.write_text(json.dumps(output, indent=2, allow_nan=False) + '\n')
    print(json.dumps({'output': str(args.output), 'records_verified': len(records)}))


if __name__ == '__main__':
    main()
