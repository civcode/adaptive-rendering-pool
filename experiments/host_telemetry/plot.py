#!/usr/bin/env python3
"""Combine local ARP JSONL and host.csv into portable aggregate CSVs and plots.

Usage: plot.py HOST_CSV SESSION_DIR OUTPUT_DIR OFFSET_S
OFFSET_S is the measured ARP telemetry start relative to sampler start.
No raw worker logs or absolute input paths are embedded in outputs.
"""
import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

host, session, output = map(Path, sys.argv[1:4]); offset = float(sys.argv[4])
output.mkdir(parents=True, exist_ok=True)
gpus = ['03','04','07']
def records(path):
    with path.open() as f:
        for line in f:
            try: yield json.loads(line)
            except json.JSONDecodeError: continue

def avg(values):
    return statistics.mean(values) if values else None

def save(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n'); w.writeheader(); w.writerows(rows)

with host.open() as f:
    raw = list(csv.DictReader(f))
hostrows = {}
for row in raw:
    t = round(float(row['elapsed_s']))
    converted = {}
    for key, value in row.items():
        if key in ('disk_device','temp_sensor'): converted[key] = value
        else:
            try: converted[key] = float(value)
            except ValueError: converted[key] = None
    hostrows[t] = converted
# The 0020 run's initial sampler used the wrong /proc RSS field. Replace it
# with the separately sampled RSS; earlier values are unknown, not zero.
rss_file = host.parent / 'rss.csv'
if rss_file.exists():
    with rss_file.open() as f:
        rss = {round(float(r['elapsed_s'])): int(r['rss_bytes']) for r in csv.DictReader(f)}
    for t, row in hostrows.items(): row['supervisor_rss_bytes'] = rss.get(t)
completions = defaultdict(lambda: defaultdict(int))
for item in records(session/'completions.jsonl'):
    t = int(item['seconds'] + offset); gpu = item['bdf'].split(':')[1]
    completions[t][gpu] += 1
power = defaultdict(lambda: defaultdict(list))
for item in records(session/'gpu-samples.jsonl'):
    if item.get('power_w') is not None:
        t = int(item['seconds'] + offset); gpu = item['bdf'].split(':')[1]
        power[t][gpu].append(item['power_w'])
seconds = []
for t in range(max(hostrows)+1):
    if t not in hostrows: continue
    row = hostrows[t].copy(); row['second'] = t
    for gpu in gpus:
        row['fps_'+gpu] = completions[t][gpu]
        row['power_'+gpu+'_w'] = avg(power[t][gpu])
    row['fps_total'] = sum(completions[t].values())
    seconds.append(row)
save(output/'samples-1s.csv', seconds)
exclude = {'elapsed_s','second','disk_device','temp_sensor','file_count','free_bytes'}
keys = [k for k in seconds[0] if k not in exclude]
bins = []
for start in range(0, max(hostrows)+1, 20):
    group = [r for r in seconds if start <= r['second'] < start+20]
    if not group: continue
    row = {'start_s':start,'end_s':min(start+20,max(hostrows)+1),'samples':len(group)}
    for key in keys:
        vals = [r[key] for r in group if isinstance(r.get(key),(int,float)) and math.isfinite(r[key])]
        row[key] = round(avg(vals),3) if vals else None
    counts = [r['file_count'] for r in seconds if r['file_count'] is not None and start <= r['second'] <= start+20]
    row['file_count_start'] = counts[0] if counts else None
    row['file_count_end'] = counts[-1] if counts else None
    row['files_delta'] = counts[-1]-counts[0] if len(counts)>1 else None
    bins.append(row)
save(output/'bins-20s.csv', bins)
fig, axes = plt.subplots(5,1,figsize=(11,13),sharex=True,constrained_layout=True)
x = [r['start_s']+10 for r in bins]
def plot(ax, fields, ylabel):
    for field in fields: ax.plot(x,[r.get(field) for r in bins],label=field)
    ax.set_ylabel(ylabel); ax.grid(alpha=.3); ax.legend(fontsize=8,loc='best',ncol=3)
plot(axes[0],['fps_total','fps_03','fps_04','fps_07'],'frames/s')
plot(axes[1],['supervisor_cpu','busiest_thread_cpu','worker_cpu'],'CPU s/s')
plot(axes[2],['disk_write_mb_s','host_iowait_pct','psi_io_avg10'],'MB/s or %')
plot(axes[3],['dirty_kib','writeback_kib'],'KiB')
plot(axes[4],['power_03_w','power_04_w','power_07_w'],'watts')
axes[-1].set_xlabel('seconds from sampler start'); fig.savefig(output/'overview.png',dpi=130); plt.close(fig)
