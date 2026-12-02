"""Deterministic process execution and atomic, non-pickle SSE checkpoints."""
from contextlib import contextmanager
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import multiprocessing
import math
import os
from pathlib import Path
import sys
import tempfile
import zipfile

import numpy as np
from quantum.retained_operators import integer
from research.contracts import json_safe

RUNTIME_SETTINGS={'workers','checkpoint_dir','resume','checkpoint_interval'}


def validate_chain_state(state,plan,burn_in,sweeps,interval,columns):
    """Verify resumed state even when the chain has already completed."""
    n=plan['site_count'];capacity=plan['string_length'];d=plan.get('local_dimension',2)
    kernels=plan['kernels']
    next_sweep=integer(state.get('next_sweep'),'checkpoint next_sweep',0)
    if next_sweep>burn_in+sweeps:raise ValueError('checkpoint exceeds requested sweep count')
    count=math.ceil(max(0,next_sweep-burn_in)/interval)
    for key,shape in [('spins',(n,)),('string',(capacity,)),('outputs',(capacity,)),('samples',(count,columns))]:
        value=state.get(key)
        if not isinstance(value,np.ndarray) or value.shape!=shape or not np.all(np.isfinite(value)):
            raise ValueError('invalid checkpoint array: '+key)
        if key!='samples' and value.dtype!=np.dtype('int64'):raise ValueError('invalid checkpoint integer array: '+key)
    if np.any(state['spins']<0) or np.any(state['spins']>=d):raise ValueError('invalid checkpoint local digit')
    if np.any(state['string'] < -1) or np.any(state['string']>=len(kernels)):
        raise ValueError('checkpoint contains an invalid kernel index')
    if np.any(state['outputs']<0) or np.any(state['outputs']>=d*d):
        raise ValueError('checkpoint contains an invalid vertex output')
    if state.get('expansion_order')!=np.count_nonzero(state['string']>=0):
        raise ValueError('checkpoint expansion order disagrees with string')
    for key in ('expansion_order','max_order','visits','bounces','offdiagonal'):
        integer(state.get(key),'checkpoint '+key,0)
    if not state['expansion_order']<=state['max_order']<=capacity or state['bounces']>state['visits']:
        raise ValueError('checkpoint contains inconsistent loop counts')
    if state['offdiagonal']>next_sweep*capacity:raise ValueError('checkpoint offdiagonal count exceeds sweeps')
    if count:
        order=state['samples'][:,0]
        if (np.any(order<0) or np.any(order>state['max_order']) or np.any(order!=np.floor(order))
                or not np.array_equal(state['samples'][:,1],order*order)):
            raise ValueError('checkpoint contains inconsistent expansion-order samples')
    # Reconstruct the entire periodic trace from stored operators, rather than
    # trusting a saved trace_verified flag or the fact that no sweeps remain.
    propagated=state['spins'].copy()
    for position in np.flatnonzero(state['string']>=0):
        kernel=kernels[int(state['string'][position])];sites=kernel['sites']
        initial=0
        for site in sites:initial=d*initial+int(propagated[site])
        output=int(state['outputs'][position])
        if output>=d**len(sites) or kernel['matrix'][output,initial]<=0:
            raise ValueError('checkpoint contains a forbidden vertex')
        for site in reversed(sites):propagated[site]=output%d;output//=d
    if not np.array_equal(propagated,state['spins']):raise ValueError('checkpoint has an open periodic trace')
    try:
        generator=np.random.PCG64();generator.state=state['rng']
    except (TypeError,ValueError,KeyError) as exc:raise ValueError('invalid checkpoint RNG state') from exc
    if plan['algorithm']=='multilevel_directed_loop':
        digits=state.get('digit_visits')
        if (not isinstance(digits,np.ndarray) or digits.shape!=(d,) or digits.dtype!=np.dtype('int64')
                or np.any(digits<0) or sum(map(int,digits))!=count*n):
            raise ValueError('checkpoint contains inconsistent digit visit counts')
        signatures={};representatives=[]
        for kernel in kernels:
            key=(tuple(kernel['dimensions']),tuple(tuple(row) for row in kernel['charges']),np.asarray(kernel['matrix']).tobytes())
            if key not in signatures:signatures[key]=len(signatures);representatives.append(kernel)
        keys=state.get('cache_keys')
        if not isinstance(keys,list) or len(keys)>int(plan.get('scattering_cache_budget_bytes',0))//4096:
            raise ValueError('invalid checkpoint scattering cache size')
        seen=set()
        for item in keys:
            if not isinstance(item,list) or len(item)!=2:raise ValueError('invalid checkpoint cache key')
            kind,intermediate=item
            if (isinstance(kind,bool) or not isinstance(kind,int) or not 0<=kind<len(representatives)
                    or not isinstance(intermediate,list) or len(intermediate)!=4
                    or any(isinstance(x,bool) or not isinstance(x,int) or not 0<=x<d for x in intermediate)):
                raise ValueError('invalid checkpoint cache vertex')
            key=(kind,tuple(intermediate))
            if key in seen:raise ValueError('duplicate checkpoint cache key')
            seen.add(key)
    else:
        clusters=integer(state.get('clusters'),'checkpoint clusters',0)
        if clusters>4*capacity*next_sweep:raise ValueError('invalid checkpoint cluster count')


def _content_digest(metadata,arrays):
    digest=hashlib.sha256(json.dumps(metadata,sort_keys=True,allow_nan=False).encode())
    for key,value in sorted(arrays.items()):
        digest.update(json.dumps([key,value.dtype.str,list(value.shape)]).encode())
        digest.update(np.ascontiguousarray(value).tobytes())
    return digest.hexdigest()


def runtime_options(request,chains):
    workers=integer(request.get('workers',1),'workers',1)
    interval=integer(request.get('checkpoint_interval',100),'checkpoint_interval',1)
    resume=request.get('resume',False)
    if not isinstance(resume,bool):raise ValueError('resume must be boolean')
    directory=request.get('checkpoint_dir')
    if directory is not None and (not isinstance(directory,str) or not directory.strip()):
        raise ValueError('checkpoint_dir must be a nonempty path string')
    if directory is None and (resume or 'checkpoint_interval' in request):
        raise ValueError('resume and checkpoint_interval require checkpoint_dir')
    return {'workers':min(workers,chains),'requested_workers':workers,
            'checkpoint_dir':str(Path(directory).expanduser().resolve()) if directory else None,
            'resume':resume,'checkpoint_interval':interval}


def _identity(plan):
    source=Path(__file__).parent
    files=['sse_runtime.py','sse_driver.py','sse_qmc.py','sse_multilevel.py',
           '../common/mc_statistics.py','../common/accurate_sums.py']
    value={'schema':'sse-checkpoint/v1','python':list(sys.version_info[:3]),'numpy':np.__version__,
           'source':{p:hashlib.sha256((source/p).read_bytes()).hexdigest() for p in files},
           'plan':{k:v for k,v in plan.items() if k not in {'runtime','estimated_workspace_bytes'}}}
    return hashlib.sha256(json.dumps(json_safe(value),sort_keys=True,allow_nan=False).encode()).hexdigest()


class ChainCheckpoint:
    def __init__(self,path,identity,interval,resume,max_bytes):
        self.path=Path(path);self.identity=identity;self.interval=interval
        self.resume=resume;self.max_bytes=max_bytes

    def load(self):
        if not self.path.exists():return None
        if not self.resume:raise ValueError('checkpoint exists; request resume explicitly')
        try:
            with zipfile.ZipFile(self.path) as archive:
                if sum(f.file_size for f in archive.infolist())>self.max_bytes:
                    raise ValueError('checkpoint exceeds memory budget')
                # ZIP sizes alone do not bound NumPy's allocation: a damaged
                # NPY header can claim an enormous shape in a tiny member.
                for member in archive.infolist():
                    if not member.filename.endswith('.npy'):raise ValueError('unexpected checkpoint member')
                    with archive.open(member) as handle:
                        version=np.lib.format.read_magic(handle)
                        if version==(1,0):shape,_,dtype=np.lib.format.read_array_header_1_0(handle)
                        elif version==(2,0):shape,_,dtype=np.lib.format.read_array_header_2_0(handle)
                        else:raise ValueError('unsupported checkpoint array header')
                        size=math.prod(shape)*dtype.itemsize
                        if dtype.hasobject or size>self.max_bytes or size!=member.file_size-handle.tell():
                            raise ValueError('checkpoint array header exceeds its stored data or budget')
            with np.load(self.path,allow_pickle=False) as archive:
                metadata=json.loads(str(archive['metadata'].item()))
                if metadata['identity']!=self.identity:raise ValueError('incompatible checkpoint identity')
                checksum=metadata.pop('content_sha256')
                arrays={key:archive[key] for key in archive.files if key!='metadata'}
                if checksum!=_content_digest(metadata,arrays):raise ValueError('checkpoint content checksum mismatch')
                metadata.pop('identity');metadata.update(arrays)
                return metadata
        except (OSError,ValueError,KeyError,zipfile.BadZipFile,EOFError) as exc:
            raise ValueError(f'invalid SSE checkpoint {self.path}: {exc}') from exc

    def save(self,state):
        arrays={k:v for k,v in state.items() if isinstance(v,np.ndarray)}
        metadata={k:v for k,v in state.items() if k not in arrays}
        metadata['identity']=self.identity
        metadata['content_sha256']=_content_digest(metadata,arrays)
        encoded=json.dumps(metadata,sort_keys=True,allow_nan=False)
        if sum(v.nbytes for v in arrays.values())+4*len(encoded)+4096>self.max_bytes:
            raise ValueError('SSE checkpoint exceeds memory budget')
        with tempfile.NamedTemporaryFile(dir=self.path.parent,prefix=self.path.name+'.',suffix='.tmp',delete=False) as handle:
            np.savez(handle,metadata=np.array(encoded),**arrays)
            handle.flush();os.fsync(handle.fileno());temporary=handle.name
        os.replace(temporary,self.path)


@contextmanager
def _directory_lock(directory,identity,resume):
    if directory is None:
        yield
        return
    import fcntl
    root=Path(directory)
    if resume and not root.is_dir():raise ValueError('resume checkpoint_dir does not exist')
    root.mkdir(parents=True,exist_ok=True)
    with (root/'.lock').open('a') as lock:
        try:fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc:raise ValueError('checkpoint directory has an active writer') from exc
        try:
            manifest=root/'manifest.json'
            if resume:
                try:
                    if manifest.stat().st_size>4096:raise ValueError('oversized checkpoint manifest')
                    stored=json.loads(manifest.read_text())
                except (OSError,ValueError) as exc:raise ValueError('missing or corrupt checkpoint manifest') from exc
                if stored.get('identity')!=identity:raise ValueError('incompatible checkpoint identity: model, sampling, source or environment changed')
            else:
                if any(p.name!='.lock' for p in root.iterdir()):
                    raise ValueError('checkpoint directory already contains files; use a new directory or resume')
                with manifest.open('x') as handle:
                    json.dump({'schema':'sse-checkpoint/v1','identity':identity},handle)
                    handle.flush();os.fsync(handle.fileno())
            yield
        finally:fcntl.flock(lock.fileno(),fcntl.LOCK_UN)


def _run_chain(job):
    plan,ti,ci,identity=job;sampling=plan['sampling'];runtime=plan['runtime']
    if plan['algorithm']=='multilevel_directed_loop':
        from quantum.sse_multilevel import sample_multilevel_chain as sampler
    else:
        from quantum.sse_qmc import sample_sse_chain as sampler
    seed=int(np.random.SeedSequence([sampling['seed'],ti,ci]).generate_state(1)[0])
    checkpoint=None
    if runtime['checkpoint_dir']:
        checkpoint=ChainCheckpoint(Path(runtime['checkpoint_dir'])/f'temperature-{ti}-chain-{ci}.npz',
            identity+f':{ti}:{ci}',runtime['checkpoint_interval'],runtime['resume'],plan['estimated_workspace_bytes'])
    with _chain_lock(checkpoint.path if checkpoint else None):
        return sampler(plan,1/plan['temperatures'][ti],burn_in=sampling['burn_in'],sweeps=sampling['sweeps'],
            interval=sampling['measurement_interval'],seed=seed,checkpoint=checkpoint)


@contextmanager
def _chain_lock(path):
    # A surviving spawn worker still owns this lock if its parent is killed.
    # A resumed coordinator must not overwrite that worker's checkpoint.
    if path is None:
        yield
        return
    import fcntl
    with Path(str(path)+'.lock').open('a') as lock:
        try:fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc:raise ValueError('checkpoint chain has an active writer') from exc
        try:yield
        finally:fcntl.flock(lock.fileno(),fcntl.LOCK_UN)


@contextmanager
def finite_size_checkpoints(plans,directory,resume):
    """Bind the complete size list before initializing or resuming its jobs."""
    if directory is None:
        yield False
        return
    jobs=[(plan['runtime']['checkpoint_dir'],_identity(plan)) for plan in plans]
    identities=[identity for _,identity in jobs]
    identity=hashlib.sha256(json.dumps({'kind':'finite-size','jobs':identities}).encode()).hexdigest()
    with _directory_lock(directory,identity,resume):
        # A parent manifest proves these previously unstarted subdirectories
        # belong to this exact job, even after interruption during initialization.
        for path,child_identity in jobs:
            child=Path(path)
            with _directory_lock(child,child_identity,(child/'manifest.json').exists()):pass
        yield True


class SSERuntime:
    def __init__(self,plan):
        self.plan=plan;self.options=plan['runtime'];self.pool=None
        self.identity=_identity(plan) if self.options['checkpoint_dir'] else ''

    def __enter__(self):
        self.lock=_directory_lock(self.options['checkpoint_dir'],self.identity,self.options['resume'])
        self.lock.__enter__()
        try:
            if self.options['workers']>1:
                self.pool=ProcessPoolExecutor(max_workers=self.options['workers'],
                    mp_context=multiprocessing.get_context('spawn'))
        except BaseException:
            self.lock.__exit__(*sys.exc_info());raise
        return self

    def chains(self,temperature_index):
        jobs=[(self.plan,temperature_index,ci,self.identity) for ci in range(self.plan['sampling']['chains'])]
        return self.pool.map(_run_chain,jobs) if self.pool else map(_run_chain,jobs)

    def __exit__(self,*error):
        try:
            if self.pool:self.pool.shutdown(wait=True,cancel_futures=True)
        finally:self.lock.__exit__(*error)

    def report(self):
        return {**self.options,'start_method':'spawn' if self.pool else 'serial',
            'checkpoint_identity':self.identity if self.options['checkpoint_dir'] else None,
            'checkpoint_scope':'closed sweep, RNG, samples and accumulated diagnostics'}
