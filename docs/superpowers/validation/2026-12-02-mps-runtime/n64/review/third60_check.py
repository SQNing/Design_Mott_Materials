"""Independent arithmetic/hash check of immutable third-60 evidence; no tensors."""
import hashlib,json,math,pathlib,stat
root=pathlib.Path('/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs')
copy=root/'mps64-progress-third-60'
raw=json.loads((copy/'rows.json').read_text())
summary=json.loads((copy/'temperature2-summary.json').read_text())
manifest=json.loads((copy/'copy-manifest.json').read_text())
checks=[]
for f in manifest['files']:
 p=pathlib.Path(f['copy']); st=p.lstat(); h=hashlib.file_digest(p.open('rb'),'sha256').hexdigest()
 checks.append({'file':p.name,'regular':stat.S_ISREG(st.st_mode),'nlink':st.st_nlink,
 'different_from_recorded_source_inode':st.st_ino!=f['source_inode'],'hash_matches':h==f['sha256'],'size_matches':st.st_size==f['bytes'],'sha256':h})
source=pathlib.Path(raw['source_root'])/'scripts'
spec=json.loads((copy/'input.json').read_text())
sources={p.relative_to(source).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
 for folder in ('quantum','common') for pattern in ('*.py','*.jl') for p in (source/folder).glob(pattern)}
mh=hashlib.sha256(pathlib.Path('/Users/zhanghuanli/.julia-env-dmrg/Manifest.toml').read_bytes()).hexdigest()
identity={'schema':'spinforge-purification-restart/v1','physics':{k:v for k,v in spec.items() if k not in ('runtime','estimated_workspace_bytes')},'sources':sources,'environment_manifest_sha256':mh}
ih=hashlib.sha256(json.dumps(identity,sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()
assert ih==raw['source_validation']['identity']==spec['runtime']['identity']
assert mh==raw['versions']['manifest_sha256']==raw['source_validation']['manifest_sha256']
runs={r['run']:r for r in raw['runs']}
selected=[]
for i in (1,2,3):
 selected.append(next(r for r in runs[i]['grid'] if r['beta']==.5))
n=raw['site_count']; names=('energy_centered','heat_capacity','entropy','log_partition_function_centered')
time={k:abs(selected[1][k]-selected[0][k])/n for k in names}
bond={k:abs(selected[2][k]-selected[1][k])/n for k in names}
trunc=max(r['maximum_relative_discarded_norm'] for r in selected)
norm=max(r['maximum_norm_consistency_error'] for r in selected)
roundoff=max(r['moment_roundoff_bound'] for r in selected)/n
values={'energy_per_site':math.fsum((selected[2]['energy_centered'],raw['energy_offset']))/n,
 'heat_capacity_per_site':selected[2]['heat_capacity']/n,'entropy_per_site':selected[2]['entropy']/n}
passed=max(time.values())<=raw['parameters']['convergence_tolerance'] and max(bond.values())<=raw['parameters']['convergence_tolerance'] and max(trunc,norm)<=raw['parameters']['truncation_tolerance'] and roundoff<=raw['parameters']['convergence_tolerance']
assert summary['status']=='partial' and runs[3]['complete'] is False
assert len(runs[3]['grid'])==1 and runs[3]['steps_done']==60 and runs[3]['next_beta_index']==2 and runs[3]['interval_steps_done']==20
assert summary['time_step_differences_per_site']==time and summary['bond_refinement_differences_per_site']==bond
assert summary['maximum_relative_discarded_norm']==trunc and summary['maximum_norm_consistency_error']==norm
assert summary['moment_roundoff_bound_per_site']==roundoff and summary['bond_refined_values']==values
assert summary['this_temperature_passes_unchanged_criteria']==passed
assert all(x['regular'] and x['different_from_recorded_source_inode'] and x['hash_matches'] and x['size_matches'] for x in checks)
for r in raw['runs']:
 assert r['checkpoint_sha256']==next(c['sha256'] for c in checks if c['file']=='run-'+str(r['run'])+'.jls')
out={'scope':'T/J=2 partial evidence only; no tensor evolution or active checkpoint reads',
 'files':checks,'source_identity':ih,'source_count':len(sources),'source_identity_verified_independently':True,
 'time_differences':time,'bond_differences':bond,'maximum_relative_discarded_norm':trunc,'maximum_norm_consistency_error':norm,
 'moment_roundoff_bound_per_site':roundoff,'values':values,'high_temperature_passed':passed,
 'run3_complete':runs[3]['complete'],'run3_steps':runs[3]['steps_done'],
 'archive_hashes':{p:hashlib.sha256((copy/p).read_bytes()).hexdigest() for p in ('rows.json','read.log','copy-manifest.json','temperature2-summary.json','incomplete-guard.json')}}
pathlib.Path(__file__).with_name('third60-independent.json').write_text(json.dumps(out,indent=2))
print(json.dumps(out,indent=2))

