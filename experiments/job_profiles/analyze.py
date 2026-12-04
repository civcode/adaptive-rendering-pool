#!/usr/bin/env python3
"""Export sanitized compact handoff-0024 measurements from the local archive.
Usage: analyze.py ARCHIVE OUTPUT_DIR
Only aggregate profile records, spawn times, preflight checks and round margins
are exported; absolute paths and raw logs are never copied.
"""
import csv,json,sys
from pathlib import Path
root=Path(sys.argv[1]);out=Path(sys.argv[2]);out.mkdir(parents=True,exist_ok=True)
def write(name,rows,fields):
    with (out/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore',lineterminator='\n');w.writeheader();w.writerows(rows)
def clean(value):
    if isinstance(value,dict):
        return {k:clean(v) for k,v in value.items() if not (isinstance(v,str) and (v.startswith('/') or v.startswith('path:/')))}
    if isinstance(value,list):return [clean(v) for v in value if not (isinstance(v,str) and (v.startswith('/') or v.startswith('path:/')))]
    return value
records=out/'records';records.mkdir(exist_ok=True)
index=[]
for p in sorted((root/'profiles').rglob('*.json')):
    record=json.loads(p.read_text());(records/p.name).write_text(json.dumps(clean(record),indent=2,sort_keys=True)+'\n')
    index.append(dict(filename=p.name,identity_prefix=record.get('identity_id','')[:12],profile_identity_prefix=record.get('profile_identity_id','')[:12],samples=record['match_key']['glob']['samples'],layout=' / '.join(str(record['layout'].get(b,'')) for b in sorted(record['layout'])),states=' / '.join(record['converged'].get(b,'') for b in sorted(record['layout']))))
write('records.csv',index,['filename','identity_prefix','profile_identity_prefix','samples','layout','states'])
launches=[]; checks=[]; bases=[]; runs=[]
for label,folder in [('P1','run-P1-retry'),('P2','run-P2'),('P3','run-P3'),('P4','run-P4'),('P3-exact','run-P3-exact')]:
    rr=root/folder;m=json.loads((rr/'render/manifest.json').read_text());a=m['worker_admission'];p=m['job_profile']; events=a['events']; warm={e['worker']:e['seconds'] for e in events if e['action']=='warm'}
    for e in events:
        if e['action']=='spawn':launches.append(dict(run=label,slot=e['slot'],bdf=e['bdf'],spawn_s=e['seconds'],warm_s=warm.get(e['worker'])))
    pre=p.get('preflight') or {};base=pre.get('base') or {}
    if base:bases.append(dict(base,run=label,free_vram_bytes=json.dumps(base.get('free_vram_bytes',{}),sort_keys=True)))
    for check in pre.get('checks',[]):checks.append(dict(run=label,**check))
    tail=a.get('profile_tail') or {};res=json.loads((rr/'result.json').read_text())
    runs.append(dict(run=label,lookup=p.get('lookup'),seed=json.dumps(p.get('seed'),sort_keys=True),ceiling=json.dumps(p.get('ceiling'),sort_keys=True),layout=json.dumps(tail.get('layout'),sort_keys=True),states=json.dumps(p.get('written_states'),sort_keys=True),frames=m['completed'],render_fps=m['throughput']['fps_render_phase'],wall_s=res['seconds'],startup_s=m['throughput']['startup_seconds'],steady_fps=json.dumps(tail.get('fps'),sort_keys=True),steady_window=json.dumps(tail.get('window')),drift=json.dumps(p.get('drift'),sort_keys=True)))
write('runs.csv',runs,['run','lookup','seed','ceiling','layout','states','frames','render_fps','wall_s','startup_s','steady_fps','steady_window','drift'])
write('launches.csv',launches,['run','slot','bdf','spawn_s','warm_s'])
write('preflight-base.csv',bases,['run','cpu_percent','cpu_mean_percent','cpu_latest_percent','capacity','ram_available_mib','disk_free_bytes','free_vram_bytes','seconds','samples'])
write('preflight-checks.csv',checks,['run','resource','gpu','ok','workers','free_bytes','required_bytes','available_mib','required_mib','base_percent','projected_percent','threshold_percent'])
rows=[]
with (out/'P1-rounds.csv').open() as f:
    for r in csv.DictReader(f):
        for sig,threshold in [('fps',.04),('power',.04),('utilization',2.)]:
            try:r[sig+'_threshold_margin_sigma']=(float(r[sig+'_rise'])-threshold)/float(r[sig+'_sigma'])
            except (ValueError,TypeError,ZeroDivisionError):r[sig+'_threshold_margin_sigma']=''
        rows.append(r)
write('P1-round-margins.csv',rows,list(rows[0]))
