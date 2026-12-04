#!/usr/bin/env python3
"""Make per-GPU 20 s comparison from two local sessions.
Usage: gpu_compare.py OLD_SESSION NEW_SESSION OUTPUT_CSV
ARP sample/completion clocks are aligned to sampler time by 0.508 s.
"""
import collections
import csv
import json
import statistics
import sys
from pathlib import Path
allrows={}; ends=[]
for label,session in [('0021',Path(sys.argv[1])),('0022-F',Path(sys.argv[2]))]:
    groups=collections.defaultdict(lambda: {'fps':0,'util':[],'power':[]}); last_completion=0
    for kind in ('completions','gpu-samples'):
        with (session/(kind+'.jsonl')).open() as f:
            for line in f:
                x=json.loads(line); b=int((x['seconds']+.508)//20)*20; gpu=x['bdf']; g=groups[b,gpu]
                if kind=='completions':
                    g['fps']+=1; last_completion=max(last_completion,x['seconds']+.508)
                else:
                    if x.get('percent') is not None:g['util'].append(x['percent'])
                    if x.get('power_w') is not None:g['power'].append(x['power_w'])
    ends.append(last_completion)
    for (b,gpu),g in groups.items():
        allrows.setdefault((b,gpu),{})[label]=g
rows=[]
for (b,gpu),pair in sorted(allrows.items()):
    if b+20>min(ends) or not all(k in pair for k in ('0021','0022-F')):continue
    r={'start_s':b,'gpu':gpu}
    for name in ('0021','0022-F'):
        x=pair[name]; r[name+'_frames']=x['fps'];r[name+'_fps']=x['fps']/20
        for k in ('util','power'):r[name+'_'+k]=round(statistics.mean(x[k]),3) if x[k] else ''
    rows.append(r)
with Path(sys.argv[3]).open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=rows[0],lineterminator='\n');w.writeheader();w.writerows(rows)
