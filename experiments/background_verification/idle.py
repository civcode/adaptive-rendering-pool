#!/usr/bin/env python3
"""Summarize per-worker render-record gaps between batches in two local runs.
Usage: idle.py BASELINE_SESSION FIXED_SESSION OUTPUT_CSV
Excludes the first batch per worker (serial calibration) and gaps over 10 s;
reports exclusion counts. Gap = first next frame start minus last prior finish.
Record duration has millisecond resolution. No raw records are exported.
"""
import collections
import csv
import json
import statistics
import sys
from pathlib import Path
rows=[]
for label,session in [('0021',Path(sys.argv[1])),('0022-F',Path(sys.argv[2]))]:
    for directory in sorted(session.glob('worker-*')):
        batches=collections.defaultdict(list)
        for path in directory.glob('record-*.json'):
            try:
                r=json.loads(path.read_text()); finished=float(r['finished_monotonic']); duration=float(r['seconds'])
                batches[r['token']].append((finished-duration,finished))
            except (OSError,ValueError,TypeError,KeyError,json.JSONDecodeError): continue
        groups=sorted((min(t[0] for t in items),max(t[1] for t in items),token) for token,items in batches.items())
        gaps=[]; excluded=0
        for i in range(1,len(groups)):
            gap=groups[i][0]-groups[i-1][1]
            if i==1 or gap>10 or gap < -0.01: excluded+=1; continue
            gaps.append(max(0,gap))
        if not groups: continue
        slot=directory.name.split('-slot')[0].removeprefix('worker-')+'-slot'+directory.name.split('-slot')[1].split('-')[0]
        gaps.sort(); p95=gaps[max(0, int(len(gaps)*.95+.999999)-1)] if gaps else None
        rows.append(dict(run=label,slot=slot,batches=len(groups),gaps=len(gaps),excluded=excluded,mean_ms=round(statistics.mean(gaps)*1000,3) if gaps else None,p95_ms=round(p95*1000,3) if gaps else None))
with Path(sys.argv[3]).open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=rows[0].keys(),lineterminator='\n');w.writeheader();w.writerows(rows)
