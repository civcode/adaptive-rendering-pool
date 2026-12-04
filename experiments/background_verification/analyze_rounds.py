#!/usr/bin/env python3
"""Summarize one local round-admission manifest and telemetry, no raw logs copied.
Usage: analyze_rounds.py RUN_DIR LABEL OUTPUT_DIR
"""
import collections
import csv
import json
import math
import sys
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
root=Path(sys.argv[1]); label=sys.argv[2]; out=Path(sys.argv[3]);out.mkdir(parents=True,exist_ok=True)
m=json.loads((root/'render/manifest.json').read_text()); a=m['worker_admission']; ev=a['events']; session=next((root/'render').glob('session-*'))
def records(name):
    with (session/name).open() as f:
        return [json.loads(l) for l in f]
samples=records('gpu-samples.jsonl'); comps=records('completions.jsonl')
opens=[e for e in ev if e['action']=='round-open']; verdict=[e for e in ev if e['action']=='round-verdict']
rows=[]
for i,o in enumerate(opens):
    end=opens[i+1]['seconds'] if i+1<len(opens) else float('inf')
    for e in verdict:
        if not o['seconds']<=e['seconds']<end: continue
        r=dict(round=i+1,open_s=round(o['seconds'],3),verdict_s=round(e['seconds'],3),duration_s=round(e['seconds']-o['seconds'],3),gpu=e['gpu'],slot=e['slot'],verdict=e['verdict'],signal=e['signal'],deciding_rise=e.get('rise'),reason=e.get('reason',''))
        for name in ('fps','power','utilization'):
            x=e.get('signals',{}).get(name) or {}
            for k in ('before','after','rise','sigma'):r[name+'_'+k]=x.get(k)
        for k in ('before_fps','after_fps','kept_gain_fps','outcome'):r['total_'+k]=e.get('total',{}).get(k)
        rows.append(r)
with (out/f'{label}-rounds.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=rows[0].keys(),lineterminator='\n');w.writeheader();w.writerows(rows)
with (out/f'{label}-gpu-samples.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=['seconds','bdf','power_w','percent','workers','warm_workers'],extrasaction='ignore',lineterminator='\n');w.writeheader();w.writerows(samples)
bins=collections.Counter((math.floor(c['seconds']),c['bdf']) for c in comps); devices=sorted(a['peak_workers'])
with (out/f'{label}-fps.csv').open('w',newline='') as f:
    w=csv.writer(f,lineterminator='\n');w.writerow(['second','bdf','completions']);w.writerows((s,d,bins[s,d]) for s in range(math.ceil(m['throughput']['render_phase_seconds'])+1) for d in devices)
fig,axs=plt.subplots(3,1,figsize=(13,9),sharex=True,constrained_layout=True)
for d in devices:
    points=[p for p in samples if p['bdf']==d]; colorlabel=d.split(':')[1];
    axs[0].plot([p['seconds'] for p in points],[p.get('power_w') for p in points],lw=.7,label=colorlabel)
    axs[1].plot([p['seconds'] for p in points],[p.get('percent') for p in points],lw=.7,label=colorlabel)
    axs[2].plot(range(math.ceil(m['throughput']['render_phase_seconds'])),[bins[s,d] for s in range(math.ceil(m['throughput']['render_phase_seconds']))],lw=.7,label=colorlabel)
offset=opens[0]['before_window'][1]-opens[0]['seconds'] if opens else 0
for i,o in enumerate(opens):
    end=opens[i+1]['seconds'] if i+1<len(opens) else float('inf')
    decisions=[v for v in verdict if o['seconds']<=v['seconds']<end]
    for ax in axs:
        ax.axvline(o['seconds'],color='gray',alpha=.4,ls=':')
        if decisions:
            for key,color in [('before_window','#8fb8ee'),('after_window','#a9d8a4')]:
                lo,hi=decisions[0][key]; ax.axvspan(lo-offset,hi-offset,color=color,alpha=.16)
    for v in decisions:
        points=[p for p in samples if p['bdf']==v['gpu'] and p.get('power_w') is not None]
        if points:
            p=min(points,key=lambda x:abs(x['seconds']-v['seconds']))
            marker='v' if v['verdict']=='retire' else 'o'; x=v['seconds']; y=p['power_w']
            axs[0].scatter([x],[y],s=22,marker=marker,color='black',zorder=4)
            axs[0].annotate(v['gpu'].split(':')[1]+':'+v['verdict'][0].upper()+'/'+v['signal'][0].upper(),(x,y),xytext=(2,4),textcoords='offset points',fontsize=6)
for ax,lab in zip(axs,['power W','utilization %','frames/s']):ax.set_ylabel(lab);ax.legend(ncol=3);ax.grid(alpha=.2)
axs[-1].set_xlabel('seconds from ARP start');fig.suptitle(label+' — before blue, after green; K/R and signal F/P/U');fig.savefig(out/f'{label}-rounds.png',dpi=130);plt.close(fig)
