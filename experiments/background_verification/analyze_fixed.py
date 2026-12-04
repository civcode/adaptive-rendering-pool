#!/usr/bin/env python3
"""Reproduce 0022 fixed-layout aggregates from local sampler and session.

Usage: analyze_fixed.py HOST_CSV SESSION_DIR OFFSET BASELINE_BINS OUTPUT_DIR
OFFSET aligns ARP seconds to the sampler clock (seconds). The baseline is the
committed 0021 20s CSV. Report compares like-numbered whole post-warm bins;
the caller selects the common pre-tail interval and documents its boundaries.
"""
import csv
import json
import math
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

host, session = map(Path, sys.argv[1:3]); offset = float(sys.argv[3]); baseline = Path(sys.argv[4]); output = Path(sys.argv[5])
output.mkdir(parents=True, exist_ok=True)
subprocess.run([sys.executable, 'experiments/host_telemetry/plot.py', str(host), str(session), str(output), str(offset)], check=True)

def readcsv(path):
    with path.open(newline='') as f: return list(csv.DictReader(f))
def writecsv(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n'); w.writeheader(); w.writerows(rows)
def number(r,k):
    try: return float(r[k])
    except (ValueError,TypeError,KeyError): return None

samples = readcsv(output/'samples-1s.csv'); bins = readcsv(output/'bins-20s.csv')
loop = defaultdict(list)
with (session/'loop-timing.jsonl').open() as f:
    for line in f:
        r = json.loads(line); loop[int(r['second'] + offset)].append(r)
for r in samples:
    records = loop[int(r['second'])]; n = sum(q['iterations'] for q in records)
    r['loop_busy_mean_ms'] = sum(q['busy_mean_ms']*q['iterations'] for q in records)/n if n else ''
    r['loop_busy_max_ms'] = max((q['busy_max_ms'] for q in records), default='')
    r['loop_iterations'] = n if records else ''
writecsv(output/'samples-1s.csv', samples)
for r in bins:
    lo, hi = int(r['start_s']), int(r['end_s'])
    records = [q for t, values in loop.items() if lo <= t < hi for q in values]
    n = sum(q['iterations'] for q in records)
    r['loop_busy_mean_ms'] = round(sum(q['busy_mean_ms']*q['iterations'] for q in records)/n,3) if n else ''
    r['loop_busy_max_ms'] = max((q['busy_max_ms'] for q in records), default='')
    r['loop_iterations_s'] = round(n/(hi-lo),3) if records else ''
writecsv(output/'bins-20s.csv', bins)
old = {int(r['start_s']):r for r in readcsv(baseline)}
comparison = []
for new in bins:
    t = int(new['start_s']); prior = old.get(t)
    if prior is None: continue
    row = {'start_s':t,'end_s':new['end_s']}
    for name,r in [('old',prior),('new',new)]:
        for k in ('fps_total','supervisor_cpu','worker_cpu','supervisor_rss_bytes'):
            row[name+'_'+k] = r[k]
        fps = number(r,'fps_total'); cpu = number(r,'supervisor_cpu')
        row[name+'_cpu_ms_per_frame'] = round(1000*cpu/fps,4) if fps and cpu is not None else ''
    row['old_loop_busy_mean_ms'] = prior.get('loop_busy_mean_ms', '')
    row['new_loop_busy_mean_ms'] = new['loop_busy_mean_ms']
    row['new_loop_busy_max_ms'] = new['loop_busy_max_ms']
    row['new_loop_iterations_s'] = new['loop_iterations_s']
    comparison.append(row)
writecsv(output/'comparison-20s.csv', comparison)
# Omit calibration where near-zero FPS makes
# CPU milliseconds/frame meaningless; retain the tail with its clear drop.
comparison_plot = [r for r in comparison if int(r['start_s']) >= 120]
x = [int(r['start_s'])+10 for r in comparison_plot]
fig, axs = plt.subplots(3,1,figsize=(11,9),sharex=True,constrained_layout=True)
for ax,metric,label in [(axs[0],'fps_total','validated FPS'),(axs[1],'cpu_ms_per_frame','supervisor CPU ms/frame')]:
    for name in ('old','new'):
        ax.plot(x,[number(r,name+'_'+metric) for r in comparison_plot],label='0021' if name=='old' else '0022 F')
    ax.set_ylabel(label); ax.legend(); ax.grid(alpha=.3)
axs[2].plot(x,[number(r,'old_loop_busy_mean_ms') for r in comparison_plot],label='0021')
axs[2].plot(x,[number(r,'new_loop_busy_mean_ms') for r in comparison_plot],label='0022 F')
axs[2].set_ylabel('loop busy mean ms'); axs[2].set_xlabel('seconds from sampler start'); axs[2].legend(); axs[2].grid(alpha=.3)
fig.savefig(output/'comparison.png',dpi=130); plt.close(fig)
