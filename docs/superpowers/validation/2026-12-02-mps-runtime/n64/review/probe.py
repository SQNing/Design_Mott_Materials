"""Schema-only audit probes; cloned third rows are artificial, not N64 results."""
import copy,hashlib,json,pathlib,subprocess,sys
folder=pathlib.Path(__file__).resolve().parent
root=pathlib.Path('/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs')
source=root/'candidate-mps-r1/translation-invariant-spin-model-simplifier'
sys.path.insert(0,str(source/'scripts'))
from quantum.thermal_mps import _summary
rows=json.loads((root/'mps64-progress-audit-two-runs/rows.json').read_text())
spec=json.loads((root/'mps64-progress-audit-two-runs/input.json').read_text())
third=copy.deepcopy(rows['runs'][1])
third.update(run=3,maxdim=1024,beta_step_factor=2,steps_done=80,complete=True)
rows['runs'].append(third)
sources={p.relative_to(source/'scripts').as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
 for name in ('common','quantum') for pattern in ('*.py','*.jl') for p in (source/'scripts'/name).glob(pattern)}
sources['benchmark']=hashlib.sha256((source/'scripts/quantum/benchmarks/multilevel_sse_scaling.py').read_bytes()).hexdigest()
def write(name,value):
 p=folder/name;p.write_text(json.dumps(value,allow_nan=False));return p
def records(raw):
 runs=[{'grid':x['grid'],'parameters':{'beta_step_factor':x['beta_step_factor'],'maxdim':x['maxdim'],
  'cutoff':spec['parameters']['cutoff']/(10 if x['run']==3 else 1),'steps':x['steps_done']}} for x in raw['runs']]
 result=_summary(spec,{'runs':runs,'versions':raw['versions'],'execution':{'new_steps':200,'resumed_steps':0}})
 r={'method':'mps','case':'spin1','site_count':64,'shape':[64,1,1],'local_dimension':3,
  'result':result,'source_hashes_at_start':sources,'wall_seconds':0.0}
 restored=copy.deepcopy(r);restored['result']['execution']={'new_steps':0,'resumed_steps':200}
 return r,restored
checks=[]
def audit(name,raw,change=None,expected_rc=0,expected_convergence=None):
 a,b=records(raw)
 if change:change(a,b)
 args=[sys.executable,str(folder/'audit_completion.py'),'--rows',str(write(name+'-rows.json',raw)),
  '--result',str(write(name+'-original.json',a)),'--resumed',str(write(name+'-resumed.json',b)),
  '--output',str(folder/(name+'-audit.json'))]
 p=subprocess.run(args,text=True,capture_output=True)
 value=json.loads((folder/(name+'-audit.json')).read_text()) if p.returncode==0 else None
 ok=(p.returncode==expected_rc if expected_rc==0 else p.returncode!=0)
 if expected_convergence is not None:ok &= value is not None and value['convergence_passed']==expected_convergence
 checks.append({'name':name,'passed':bool(ok),'returncode':p.returncode,
  'convergence_passed':None if value is None else value['convergence_passed'],
  'error':p.stderr.splitlines()[-1:]})
audit('product-schema-pass-fixture',rows,expected_convergence=True)
failed=copy.deepcopy(rows);failed['runs'][2]['grid'][1]['heat_capacity']+=.02
audit('product-schema-inconclusive-fixture',failed,expected_convergence=False)
audit('wrong-overall-status',failed,change=lambda a,b:a['result'].update(status='ok'),expected_rc=1)
incomplete=copy.deepcopy(rows);incomplete['runs'][2]['complete']=False
audit('incomplete-third-fixture',incomplete,expected_rc=1)
audit('new-restore-step',rows,change=lambda a,b:b['result']['execution'].update(new_steps=1),expected_rc=1)
audit('changed-restored-grid',rows,change=lambda a,b:b['result']['grid'][0]['energy_per_site'].update(value=99.),expected_rc=1)
trunc=copy.deepcopy(rows);trunc['runs'][2]['grid'][1]['maximum_relative_discarded_norm']=2e-8
audit('truncation-failure-fixture',trunc,expected_convergence=False)
record=write('source-only-fixture.json',{'source_hashes_at_start':sources})
cmd=[sys.executable,str(folder/'audit_sources.py'),'--current-manifest',str(folder/'completion-source-manifest.json'),
 '--integration-audit',str(folder/'source-audit.json'),'--record-snapshot',str(record),str(source/'scripts'),
 '--output',str(folder/'source-schema-audit.json')]
p=subprocess.run(cmd,text=True,capture_output=True)
checks.append({'name':'source-map-current-frozen','passed':p.returncode==0,'returncode':p.returncode,'error':p.stderr.splitlines()[-1:]})
bad=json.loads((folder/'completion-source-manifest.json').read_text())
bad['source_hashes']['quantum/thermal_mps.py']='0'*64
cmd[cmd.index('--current-manifest')+1]=str(write('unreviewed-source-fixture.json',bad))
cmd[-1]=str(folder/'unreviewed-source-audit.json')
p=subprocess.run(cmd,text=True,capture_output=True)
checks.append({'name':'unreviewed-thermal-source-refused','passed':p.returncode!=0 and not (folder/'unreviewed-source-audit.json').exists(),'returncode':p.returncode,'error':p.stderr.splitlines()[-1:]})
out={'scope':'JSON schema and arithmetic fixtures only. Third-run rows are cloned/artificial. No new tensors or actual N64 convergence evidence.',
 'source':str(source),'checks':checks,'all_passed':all(x['passed'] for x in checks)}
write('probe-results.json',out)
print(json.dumps(out,indent=2))

