"""Read-only independent audit of actual completed N64 JSON/copies; no evolution."""
import hashlib,json,math,pathlib,stat
folder=pathlib.Path(__file__).resolve().parent
root=pathlib.Path('/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs')
snap=root/'mps64-final-checkpoint-audit'
def load(p):return json.loads(pathlib.Path(p).read_text())
def digest(p):
 with pathlib.Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
record=load(root/'mps64-runtime.json');restore=load(root/'mps64-resumed.json')
raw=load(snap/'rows.json');spec=load(snap/'input.json');copies=load(snap/'copy-manifest.json')
audit=load(root/'mps64-completion-audit.json');source_audit=load(root/'mps64-completion-source-audit.json')
metrics=load(root/'mps64-completion-metrics.json');comparison=load(root/'mps64-final-comparison.json')
sse=load(root/'sse64-reference-r1.json')
r=record['result'];rr=restore['result'];n=64
params={'betas':[.5,1.],'beta_step':.025,'maxdim':512,'refined_maxdim':1024,'cutoff':1e-12,
 'convergence_tolerance':1e-4,'truncation_tolerance':1e-8,'basis_samples':0,'seed':41031}
assert raw['parameters']==r['parameters']==rr['parameters']==spec['parameters']==params
assert r['ensemble']==rr['ensemble']==spec['charge_symmetry']['ensemble']=='full_gibbs'
assert r['local_dimensions']==rr['local_dimensions']==[3]*n
assert r['mps_order']==rr['mps_order']==[v for i in range(32) for v in [i,63-i]]
runs={x['run']:x for x in raw['runs']}
assert len(raw['runs'])==3 and set(runs)=={1,2,3} and all(x['complete'] is True for x in runs.values())
for i,chi,factor,steps in [(1,512,1,40),(2,512,2,80),(3,1024,2,80)]:
 run=runs[i]
 assert (run['maxdim'],run['beta_step_factor'],run['steps_done'],run['next_beta_index'],run['interval_steps_done'])==(chi,factor,steps,3,0)
 assert [x['beta'] for x in run['grid']]==[.5,1.]
 expected={'beta_step_factor':factor,'maxdim':chi,'cutoff':1e-12/(10 if i==3 else 1),'steps':steps}
 assert r['convergence']['runs'][i-1]==expected
assert r['grid']==rr['grid'] and r['convergence']==rr['convergence']
assert (r['execution']['new_steps'],r['execution']['resumed_steps'])==(200,0)
assert (rr['execution']['new_steps'],rr['execution']['resumed_steps'])==(0,200)
assert r['status']==rr['status']=='ok' and r['converged'] is True and r['convergence']['verified'] is True
source=pathlib.Path(raw['source_root'])/'scripts'
sources={p.relative_to(source).as_posix():digest(p)
 for name in ('common','quantum') for pattern in ('*.py','*.jl') for p in (source/name).glob(pattern)}
mh=digest('/Users/zhanghuanli/.julia-env-dmrg/Manifest.toml')
identity={'schema':'spinforge-purification-restart/v1','physics':{k:v for k,v in spec.items() if k not in ('runtime','estimated_workspace_bytes')},
 'sources':sources,'environment_manifest_sha256':mh}
ih=hashlib.sha256(json.dumps(identity,sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()
assert ih==raw['source_validation']['identity']==spec['runtime']['identity']
assert mh==raw['versions']['manifest_sha256']==raw['source_validation']['manifest_sha256']
sources['benchmark']=digest(source/'quantum/benchmarks/multilevel_sse_scaling.py')
assert sources==record['source_hashes_at_start']==restore['source_hashes_at_start']
current=load(folder/'completion-source-manifest.json')
prior=load(folder/'source-audit.json')
allowed={k:(v['frozen'],v['integrated']) for k,v in prior['combined_source_changes'].items()}
allowed['benchmark']=('69e71b47ccf1c4dbaeda5ebcfb52e08495adb6468e4b678d2b77c16cac4c6179','d613359c14a109068616ae67679e6a03db3d555f7a5f3913a6c0c87febd97cb1')
differences={k:(v,current['source_hashes'][k]) for k,v in sources.items() if v!=current['source_hashes'][k]}
assert differences==allowed and len(sources)==88
assert source_audit['current_manifest']==current
copy_checks=[]
for f in copies['files']:
 p=pathlib.Path(f['copy']);sourcefile=pathlib.Path(f['source']); st=p.lstat()
 h=digest(p)
 assert stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_ino!=sourcefile.stat().st_ino
 assert h==f['sha256']==digest(sourcefile) and st.st_size==f['bytes']
 if p.name.startswith('run-'):assert runs[int(p.stem[4:])]['checkpoint_sha256']==h
 copy_checks.append({'file':p.name,'sha256':h,'independent_copy_and_source_match':True})
assert copies['original_result_sha256']==digest(root/'mps64-runtime.json')
matching=[x for x in comparison['comparisons'] if x['sha256']==digest(root/'mps64-runtime.json')]
assert len(matching)==1 and matching[0]['status']=='ok'
assert len(comparison['comparisons'])==2 and any(x['status']=='inconclusive' for x in comparison['comparisons'])
assert comparison['reference']['sha256']==digest(root/'sse64-reference-r1.json')
names=('energy_centered','heat_capacity','entropy','log_partition_function_centered')
results=[]
for j,beta in enumerate([.5,1.]):
 rows=[runs[i]['grid'][j] for i in (1,2,3)]
 coarse,fine,bond=rows; row=r['grid'][j]; diag=row['diagnostics']
 dt={k:abs(fine[k]-coarse[k])/n for k in names}
 db={k:abs(bond[k]-fine[k])/n for k in names}
 trunc=max(x['maximum_relative_discarded_norm'] for x in rows)
 norm=max(x['maximum_norm_consistency_error'] for x in rows)
 bound=max(x['moment_roundoff_bound'] for x in rows)/n
 assert dt==diag['time_step_differences'] and db==diag['bond_refinement_differences']
 assert trunc==diag['maximum_relative_discarded_norm'] and norm==diag['maximum_norm_consistency_error'] and bound==diag['moment_roundoff_bound_per_site']
 passed=max(dt.values())<=1e-4 and max(db.values())<=1e-4 and max(trunc,norm)<=1e-8 and bound<=1e-4
 assert passed and row['converged'] is True
 assert all(x['state_element_types']==['Float64'] and x['hamiltonian_element_types']==['Float64'] and x['tensor_storage']['has_qns'] for x in rows)
 assert diag['tensor_storage']==[x['tensor_storage'] for x in rows]
 assert diag['cumulative_relative_discarded_norm']==[x['cumulative_relative_discarded_norm'] for x in rows]
 vals={'energy_per_site':math.fsum((bond['energy_centered'],raw['energy_offset']))/n,
  'heat_capacity_per_site':bond['heat_capacity']/n,'entropy_per_site':bond['entropy']/n,
  'free_energy_per_site':math.fsum((raw['energy_offset'],-bond['log_partition_function_centered']/beta))/n,
  'log_partition_function_per_site':(bond['log_partition_function_centered']-beta*raw['energy_offset'])/n}
 errors={}
 for k,v in vals.items():
  actual=row[k]['value'] if k!='log_partition_function_per_site' else row['log_partition_function']['value']/n
  errors[k]=abs(actual-v);assert errors[k]<=1e-12
 assert vals==metrics['grid'][j]['values_per_site']
 assert metrics['grid'][j]['time_step_differences_per_site']==dt and metrics['grid'][j]['bond_refinement_differences_per_site']==db
 cross=matching[0]['grid'][j]; sg=next(x for x in sse['result']['grid'] if x['temperature']==1/beta)
 assert sg['diagnostics']['passed'] and cross['sse_diagnostics_passed']
 ratios={}
 for k,rawname in [('energy_per_site','energy_centered'),('heat_capacity_per_site','heat_capacity')]:
  diff=vals[k]-sg[k]['value'];ratio=diff/sg[k]['stderr'];q=cross['quantities'][k]
  assert q['mps_value']==vals[k] and q['sse_value']==sg[k]['value'] and q['sse_stderr']==sg[k]['stderr']
  assert q['mps_minus_sse']==diff and q['difference_over_sse_stderr']==ratio
  assert row[k]['refinement_difference']==max(dt[rawname],db[rawname])
  ratios[k]=ratio
 results.append({'temperature':1/beta,'values_per_site':vals,'time_differences':dt,'bond_differences':db,
  'max_discard':trunc,'max_norm_error':norm,'moment_roundoff_per_site':bound,'passed':passed,
  'summary_errors':errors,'mps_minus_sse_over_sse_stderr':ratios})
regions={k:math.fsum(run['cumulative_seconds'][k] for run in r['execution']['runs']) for k in r['execution']['runs'][0]['cumulative_seconds']}
assert all(math.isfinite(v) and v>=0 for v in regions.values())
fractions={k:v/math.fsum(regions.values()) for k,v in regions.items()}
assert regions==metrics['measured_region_seconds'] and fractions==metrics['measured_region_fractions']
assert metrics['largest_child_peak_rss_gib']==record['child_peak_rss_bytes_macos']/1024**3
assert metrics['estimated_workspace_gib']==r['estimated_workspace_bytes']/1024**3
assert metrics['original_wall_seconds']==record['wall_seconds']==audit['original_wall_seconds']
assert metrics['restored_wall_seconds']==restore['wall_seconds']==audit['restored_wall_seconds']
for name,filename in [('result','mps64-runtime.json'),('audit','mps64-completion-audit.json'),('comparison','mps64-final-comparison.json')]:
 assert metrics['input_sha256'][name]==digest(root/filename)
assert metrics['summarizer_sha256']==digest(root/'mps64-final-audit-tools/summarize_completion.py')
out={'scope':'Actual final N64 arithmetic, hashes, completed restore and summary audit; no tensor evolution.',
 'all_passed':True,'source_identity':ih,'recorded_source_count':len(sources),
 'reviewed_frozen_vs_current_differences':sorted(differences),'copy_checks':copy_checks,
 'grid_identical_after_restore':True,'original_steps':[200,0],'restore_steps':[0,200],
 'grid':results,'original_wall_seconds':record['wall_seconds'],'restore_wall_seconds':restore['wall_seconds'],
 'measured_region_fractions':fractions,'measured_region_seconds':regions,
 'process_peak_child_gib':record['child_peak_rss_bytes_macos']/1024**3,
 'workspace_estimate_gib':r['estimated_workspace_bytes']/1024**3,
 'archive_hashes':{p:digest(root/p) for p in ['mps64-runtime.json','mps64-runtime.log','mps64-resumed.json','mps64-resumed.log',
  'mps64-completion-audit.json','mps64-completion-source-audit.json','mps64-final-comparison.json','mps64-completion-metrics.json','mps64-completed-checkpoints.json']},
 'checkpoint_archive_hashes':{p:digest(snap/p) for p in ['rows.json','read.log','copy-manifest.json']}}
(folder/'final-independent.json').write_text(json.dumps(out,indent=2,allow_nan=False))
print(json.dumps(out,indent=2,allow_nan=False))

