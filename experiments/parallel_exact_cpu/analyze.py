#!/usr/bin/env python3
"""Summarize local 0023 ARP and host telemetry. Usage: analyze.py RUN_DIR LABEL OUT_DIR.
Round-open projection is a proxy reconstructed from the first associated spawn:
its recorded projection plus one recorded worker estimate for each additional
round candidate. Missing/late spawns are explicitly blank; see report caveats.
"""
import ast,csv,json,re,statistics,sys
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
root=Path(sys.argv[1]); label=sys.argv[2]; out=Path(sys.argv[3]);out.mkdir(parents=True,exist_ok=True)
m=json.loads((root/'render/manifest.json').read_text()); events=m['worker_admission']['events']; session=next((root/'render').glob('session-*'))
with (session/'cpu-samples.jsonl').open() as f: samples=[json.loads(line) for line in f]
def write(name,rows,fields):
    with (out/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore',lineterminator='\n');w.writeheader();w.writerows(rows)
write(label+'-cpu.csv',samples,['seconds','valid','host_percent','host_busy_cores','interval_seconds','capacity'])
spawn=[e for e in events if e['action']=='spawn'];warm={e['worker']:e['seconds'] for e in events if e['action']=='warm'}
launch=[]
for e in spawn:
    gate=e.get('cpu_gate') or {}
    launch.append(dict(seconds=e['seconds'],slot=e['slot'],bdf=e['bdf'],warm_seconds=warm.get(e['worker']),cpu_average=gate.get('average_percent'),cpu_projected_percent=e.get('cpu_projected_percent'),worker_cpu_cores=e.get('worker_cpu_cores'),starting_workers=e.get('starting_workers'),fresh=gate.get('fresh'),blocked=gate.get('blocked')))
write(label+'-launches.csv',launch,['seconds','slot','bdf','warm_seconds','cpu_average','cpu_projected_percent','worker_cpu_cores','starting_workers','fresh','blocked'])
notes=[]
for line in (session/'supervisor.log').read_text().splitlines():
    if 'CPU_ROUND_DEFERRED ' in line:
        t=re.match(r'\[\s*([\d.]+)\]',line); x=ast.literal_eval(line.split('CPU_ROUND_DEFERRED ',1)[1]); gate=x['cpu_gate']
        notes.append(dict(seconds=float(t.group(1)) if t else None,candidates=';'.join(x['candidates']),average_percent=gate['average_percent'],sample_age_seconds=gate['sample_age_seconds'],projected_percent=x['projected_percent'],worker_cpu_cores=x['worker_cpu_cores']))
write(label+'-deferrals.csv',notes,['seconds','candidates','average_percent','sample_age_seconds','projected_percent','worker_cpu_cores'])
opens=[e for e in events if e['action']=='round-open']; verdict=[e for e in events if e['action']=='round-verdict']; rows=[]
for i,o in enumerate(opens):
    end=opens[i+1]['seconds'] if i+1<len(opens) else float('inf')
    candidates=o['candidates']; matching=[e for e in spawn if o['seconds']<=e['seconds']<end and e['bdf'] in candidates]
    first=min(matching,key=lambda e:e['seconds']) if matching else None
    # The proxy assumes no readings/start-state changes between open and spawn;
    # derive from the first spawn's reported one-worker projection, not a claim
    # that the exact round-open projection was logged.
    project=first.get('cpu_projected_percent') if first else None; per=first.get('worker_cpu_cores') if first else None
    proxy=project+100*per*(len(candidates)-1)/m['cpu_capacity'] if project is not None and per is not None else None
    prior=[s for s in samples if s.get('valid') and s.get('host_percent') is not None and s['seconds']<=o['seconds']]
    latest=prior[-1] if prior else {}; gate=first.get('cpu_gate',{}) if first else {}
    for e in verdict:
        if not o['seconds']<=e['seconds']<end:continue
        r=dict(round=i+1,open_s=o['seconds'],verdict_s=e['seconds'],duration_s=e['seconds']-o['seconds'],gpu=e['gpu'],slot=e['slot'],verdict=e['verdict'],signal=e['signal'],deciding_rise=e.get('rise'),host_latest_pct=latest.get('host_percent'),host_sample_age_s=o['seconds']-latest['seconds'] if latest else None,gate_average_pct=gate.get('average_percent'),worker_cpu_cores=per,open_projection_proxy_pct=proxy)
        for name in ('fps','power','utilization'):
            x=e.get('signals',{}).get(name) or {}
            for k in ('before','after','rise','sigma'):r[name+'_'+k]=x.get(k)
        for k in ('before_fps','after_fps','kept_gain_fps','outcome'):r['total_'+k]=e.get('total',{}).get(k)
        rows.append(r)
fields=['round','open_s','verdict_s','duration_s','gpu','slot','verdict','signal','deciding_rise','host_latest_pct','host_sample_age_s','gate_average_pct','worker_cpu_cores','open_projection_proxy_pct']+[name+'_'+k for name in ('fps','power','utilization') for k in ('before','after','rise','sigma')]+['total_before_fps','total_after_fps','total_kept_gain_fps','total_outcome']
write(label+'-rounds-cpu.csv',rows,fields)
fig,ax=plt.subplots(figsize=(11,4),constrained_layout=True)
valid=[s for s in samples if s.get('host_percent') is not None]
ax.plot([s['seconds'] for s in valid],[s['host_percent'] for s in valid],label='ARP host CPU sample',lw=.8)
for e in spawn:
    if e.get('cpu_projected_percent') is not None: ax.scatter(e['seconds'],e['cpu_projected_percent'],s=16,color='tab:orange')
for n in notes:
    if n['projected_percent'] is not None: ax.scatter(n['seconds'],n['projected_percent'],marker='x',color='red',s=30)
ax.scatter([],[],color='tab:orange',label='spawn projection');ax.scatter([],[],marker='x',color='red',label='deferred projection');ax.axhline(80,color='red',ls='--',label='80% gate');ax.set(xlabel='seconds from ARP start',ylabel='host CPU %',title=label);ax.grid(alpha=.3);ax.legend();fig.savefig(out/(label+'-cpu.png'),dpi=130);plt.close(fig)
