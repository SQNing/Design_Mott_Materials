"""Ownership and identity for trusted, local Julia purification checkpoints."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile
from quantum.retained_operators import integer

MPS_RUNTIME_SETTINGS={'mps_checkpoint_dir','mps_resume','mps_checkpoint_interval'}


def runtime_options(request):
    resume=request.get('mps_resume',False)
    if not isinstance(resume,bool):raise ValueError('mps_resume must be boolean')
    interval=integer(request.get('mps_checkpoint_interval',10),'mps_checkpoint_interval',1)
    directory=request.get('mps_checkpoint_dir')
    if directory is not None and (not isinstance(directory,str) or not directory.strip()):
        raise ValueError('mps_checkpoint_dir must be a nonempty path string')
    if directory is None and (resume or 'mps_checkpoint_interval' in request):
        raise ValueError('MPS resume/checkpoint interval requires mps_checkpoint_dir')
    return {'checkpoint_dir':None if directory is None else str(Path(directory).expanduser().resolve()),
            'resume':resume,'checkpoint_interval':interval}


def source_identity(spec,manifest):
    root=Path(__file__).parent
    files=[p for folder in (root,root.parent/'common') for pattern in ('*.py','*.jl') for p in folder.glob(pattern)]
    sources={str(p.relative_to(root.parent)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    physics={k:v for k,v in spec.items() if k not in {'runtime','estimated_workspace_bytes'}}
    identity={'schema':'spinforge-purification-restart/v1','physics':physics,'sources':sources,
              'environment_manifest_sha256':hashlib.sha256(Path(manifest).read_bytes()).hexdigest()}
    return hashlib.sha256(json.dumps(identity,sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()


@contextmanager
def checkpoint_job(spec,manifest):
    options=spec['runtime'];directory=options['checkpoint_dir']
    if directory is None:
        yield spec
        return
    path=Path(directory);path.mkdir(parents=True,exist_ok=True)
    with (path/'.owner.lock').open('a+b') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('MPS checkpoint directory is already in use') from None
        try:
            identity=source_identity(spec,manifest);record={'schema':'spinforge-purification-job/v1','identity':identity}
            target=path/'manifest.json'
            if options['resume']:
                if not target.is_file() or target.stat().st_size>4096:
                    raise ValueError('MPS checkpoint manifest missing or invalid')
                try:previous=json.loads(target.read_text())
                except (ValueError,OSError):raise ValueError('invalid MPS checkpoint manifest') from None
                if previous!=record:raise ValueError('incompatible MPS checkpoint identity')
            else:
                if any(p.name!='.owner.lock' for p in path.iterdir()):
                    raise ValueError('MPS checkpoint directory is not empty; resume the existing job or choose a new directory')
                with tempfile.NamedTemporaryFile('w',dir=path,prefix='manifest-',delete=False) as handle:
                    json.dump(record,handle);handle.flush();os.fsync(handle.fileno());temporary=handle.name
                os.replace(temporary,target)
            yield {**spec,'runtime':{**options,'identity':identity}}
        finally:fcntl.flock(lock,fcntl.LOCK_UN)
