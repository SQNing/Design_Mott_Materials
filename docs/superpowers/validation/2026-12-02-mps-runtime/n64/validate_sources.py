"""Independently reproduce the restart identity before loading audit code/state."""
import argparse
import hashlib
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_root', type=Path)
    parser.add_argument('input_path', type=Path)
    parser.add_argument('--manifest', type=Path, required=True)
    args = parser.parse_args()
    spec = json.loads(args.input_path.read_text())
    scripts = args.source_root / 'scripts'
    sources = {path.relative_to(scripts).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for folder in ('quantum', 'common') for pattern in ('*.py', '*.jl')
        for path in (scripts / folder).glob(pattern)}
    if not sources or not (scripts / 'quantum' / 'run_thermal_mps.jl').is_file():
        raise SystemExit('missing numerical source snapshot')
    manifest_sha = hashlib.sha256(args.manifest.read_bytes()).hexdigest()
    identity = {'schema': 'spinforge-purification-restart/v1',
        'physics': {k: v for k, v in spec.items() if k not in ('runtime', 'estimated_workspace_bytes')},
        'sources': sources, 'environment_manifest_sha256': manifest_sha}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, allow_nan=False,
        separators=(',', ':')).encode()).hexdigest()
    if digest != spec['runtime']['identity']:
        raise SystemExit('audit source/physics/manifest identity mismatch')
    print(json.dumps({'source_identity_verified': True, 'identity': digest,
        'source_file_count': len(sources), 'manifest_sha256': manifest_sha}))


if __name__ == '__main__':
    main()
