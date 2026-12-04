#!/usr/bin/env python3
"""Run an ARP command with read-only 1 Hz /proc telemetry and cooperative guards.

Usage: sample.py OUTPUT_DIR -- COMMAND [ARG...]. OUTPUT_DIR must exist. The
sampler writes host.csv and run.log there; SIGINT is forwarded to the job.
Counters are deltas per monotonic second, CPU in core-seconds/second. Worker
CPU is the sum of live Blender descendants (short-lived exits may be missed).
"""
import csv
import glob
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HZ = os.sysconf('SC_CLK_TCK')
ROOT = Path(sys.argv[1]).resolve()
assert sys.argv[2] == '--'
CMD = sys.argv[3:]
assert CMD and ROOT.is_dir()
stop = False

def request_stop(*_):
    global stop
    stop = True

signal.signal(signal.SIGINT, request_stop)
signal.signal(signal.SIGTERM, request_stop)

def read(path):
    try:
        return Path(path).read_text()
    except (OSError, ValueError):
        return ''

def procstat(pid):
    s = read(f'/proc/{pid}/stat')
    if not s:
        return None
    a = s[s.rfind(')') + 2:].split()
    try:
        return int(a[1]), (int(a[11]) + int(a[12])) / HZ, int(a[21]) * os.sysconf('SC_PAGE_SIZE')
    except (ValueError, IndexError):
        return None

def status(pid):
    return {x.split(':', 1)[0]: x.split(':', 1)[1].strip() for x in read(f'/proc/{pid}/status').splitlines() if ':' in x}

def tree(root):
    procs = {}
    for p in glob.glob('/proc/[0-9]*/stat'):
        pid = int(p.split('/')[2]); v = procstat(pid)
        if v:
            procs[pid] = v
    children = {root}; old = set()
    while children != old:
        old = children.copy()
        children.update(pid for pid, v in procs.items() if v[0] in old)
    return children, procs

def threads(pid):
    values = {}
    for p in glob.glob(f'/proc/{pid}/task/[0-9]*/stat'):
        s = read(p)
        try:
            a = s[s.rfind(')') + 2:].split(); values[p.split('/')[-2]] = (int(a[11]) + int(a[12])) / HZ
        except (ValueError, IndexError):
            pass
    return values

def cpu():
    a = read('/proc/stat').splitlines()[0].split()[1:]
    return list(map(int, a[:8]))

def memory():
    return {k: int(v.split()[0]) for line in read('/proc/meminfo').splitlines() if ':' in line for k, v in [line.split(':', 1)] if k in ('Dirty', 'Writeback', 'MemAvailable', 'Cached')}

def psi(kind):
    line = read('/proc/pressure/' + kind).splitlines()
    return next((float(x.split('=')[1]) for x in line[0].split() if x.startswith('avg10=')), None) if line else None

def temperature():
    for label in glob.glob('/sys/class/hwmon/hwmon*/temp*_label'):
        name = read(label).strip()
        if name in ('Tctl', 'Tdie', 'Package id 0'):
            value = read(label.replace('_label', '_input')).strip()
            if value:
                return name, int(value) / 1000
    return '', None

def disk():
    dev = os.stat(ROOT).st_dev; major, minor = os.major(dev), os.minor(dev)
    for line in read('/proc/diskstats').splitlines():
        a = line.split()
        if len(a) >= 14 and (int(a[0]), int(a[1])) == (major, minor):
            return a[2], int(a[9]), int(a[10]), int(a[11])
    return '', None, None, None

def count_files():
    render = ROOT / 'render'
    return sum(len(files) for _, _, files in os.walk(render)) if render.exists() else 0

fields = ['elapsed_s','supervisor_cpu','busiest_thread_cpu','supervisor_rss_bytes','voluntary_cs_s','involuntary_cs_s','worker_cpu','host_user_pct','host_system_pct','host_iowait_pct','host_irq_pct','host_softirq_pct','psi_cpu_avg10','psi_io_avg10','clock_mean_mhz','clock_min_mhz','temp_sensor','temp_c','dirty_kib','writeback_kib','memavailable_kib','cached_kib','disk_device','disk_write_mb_s','disk_write_ms_s','disk_inflight','file_count','free_bytes','workers']
start = time.monotonic(); previous = None; sent = None
with (ROOT / 'host.csv').open('w', newline='') as f, (ROOT / 'run.log').open('w') as log:
    writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader(); f.flush()
    p = subprocess.Popen(CMD, stdout=log, stderr=subprocess.STDOUT)
    while p.poll() is None:
        now = time.monotonic(); elapsed = now - start
        members, procs = tree(p.pid); sup = procs.get(p.pid); th = threads(p.pid); st = status(p.pid)
        worker = {pid: procs[pid][1] for pid in members if pid in procs and read(f'/proc/{pid}/comm').strip().lower().startswith('blender')}
        host = cpu(); d = disk(); mem = memory(); sensor, temp = temperature()
        clocks = [int(x) / 1000 for path in glob.glob('/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq') if (x := read(path).strip()).isdigit()]
        free = shutil.disk_usage(ROOT).free
        row = dict(elapsed_s=round(elapsed,3), supervisor_rss_bytes=sup[2] if sup else None, psi_cpu_avg10=psi('cpu'), psi_io_avg10=psi('io'), clock_mean_mhz=round(sum(clocks)/len(clocks),1) if clocks else None, clock_min_mhz=min(clocks) if clocks else None, temp_sensor=sensor, temp_c=temp, dirty_kib=mem.get('Dirty'), writeback_kib=mem.get('Writeback'), memavailable_kib=mem.get('MemAvailable'), cached_kib=mem.get('Cached'), disk_device=d[0], disk_inflight=d[3], file_count=count_files() if int(elapsed) // 10 != (int(previous['elapsed']) // 10 if previous else -1) else None, free_bytes=free, workers=len(worker))
        if previous:
            dt = now - previous['t']; delta = [a-b for a,b in zip(host,previous['host'])]; total = sum(delta)
            if sup and previous['sup'] is not None: row['supervisor_cpu'] = (sup[1]-previous['sup'])/dt
            row['busiest_thread_cpu'] = max(((v-previous['th'][k])/dt for k,v in th.items() if k in previous['th']), default=0)
            row['worker_cpu'] = sum(max(0,v-previous['worker'].get(k,v)) for k,v in worker.items())/dt
            for key, index in [('user',0),('system',2),('iowait',4),('irq',5),('softirq',6)]: row['host_'+key+'_pct'] = 100*delta[index]/total if total else None
            for field, key in [('voluntary_ctxt_switches','voluntary_cs_s'),('nonvoluntary_ctxt_switches','involuntary_cs_s')]:
                if field in st and field in previous['st']: row[key] = (int(st[field])-int(previous['st'][field]))/dt
            if d[1] is not None and previous['disk'][1] is not None:
                row['disk_write_mb_s'] = (d[1]-previous['disk'][1])*512/1e6/dt
                row['disk_write_ms_s'] = (d[2]-previous['disk'][2])/dt
        writer.writerow(row); f.flush()
        previous = dict(t=now, elapsed=elapsed, sup=sup[1] if sup else None, th=th, st=st, worker=worker, host=host, disk=d)
        if sent is None and (stop or free < 50_000_000_000 or elapsed >= float(os.environ.get('ARP_BUDGET_SECONDS', '600'))):
            sent = 'signal' if stop else ('disk floor' if free < 50_000_000_000 else 'hardware budget')
            p.send_signal(signal.SIGINT)
            print('Cooperative stop:', sent, flush=True)
        time.sleep(max(0, start + int(elapsed) + 1 - time.monotonic()))
    print('exit', p.returncode, 'elapsed', round(time.monotonic()-start,2), 'stop', sent, flush=True)
