"""Run handoff 0011's ordered cases; stop cooperatively on safety or disk limits."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

from arp.render_pool_host import SafetyWatch
from arp.render_scheduler import Device

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'out/handoff-0011'
FIXED6 = sys.argv[1:] == ['--fixed6']
CEILING6 = FIXED6 or sys.argv[1:] == ['--ceiling6']
if sys.argv[1:] and not CEILING6:
    raise SystemExit('usage: run_0011.py [--ceiling6|--fixed6]')
OUT = BASE / ('fixed-6' if FIXED6 else 'ceiling-6') if CEILING6 else BASE
ARP = BASE / ('venv-fixed/bin/arp' if FIXED6 else 'venv/bin/arp')
REFERENCE = ROOT.parent / 'visual-odometry-showcase/out/handoff-0008/science-park-1-exterior-animated.blend'
SYNTHETIC = BASE / 'scene/generic.blend'
# Fixed confirmation shares the second campaign's 20-minute authorization.
BUDGET = 1200.0 - 666.04 if FIXED6 else 1200.0
DISK_FLOOR = 50_000_000_000
# Conservative reference estimate: 240-frame output was 377,341,674 bytes.
REF_ESTIMATE = int(377_341_674 * 15 * 1.25)
SYNTH_ESTIMATE = 2_000_000_000
BDFS = ('0000:03:00.0', '0000:04:00.0', '0000:07:00.0')
DEVICES = [Device.from_config(dict(name=b, bdf=b, enabled=True,
           vendor='nvidia' if b == BDFS[1] else 'amd', backend='OPTIX' if b == BDFS[1] else 'HIP',
           min_free_mib=512)) for b in BDFS]
CASES = [('A', REFERENCE, 1280, 720, 16, True), ('B', SYNTHETIC, 640, 360, 8, True),
         ('C', SYNTHETIC, 640, 360, 8, False), ('D', REFERENCE, 1280, 720, 16, False)]


def disk_free():
    s = os.statvfs(OUT)
    return s.f_bavail * s.f_frsize


def resource_snapshot():
    free = {}
    for b in (BDFS[0], BDFS[2]):
        root = Path('/sys/bus/pci/devices') / b
        free[b] = int((root/'mem_info_vram_total').read_text()) - int((root/'mem_info_vram_used').read_text())
    r = subprocess.run(['nvidia-smi', '--query-gpu=pci.bus_id,memory.free', '--format=csv,noheader,nounits'],
                       capture_output=True, text=True, timeout=5, check=True)
    matches = [s.split(',') for s in r.stdout.splitlines() if s.strip().lower().startswith('00000000:04:00.0')]
    if len(matches) != 1:
        raise RuntimeError('NVIDIA memory telemetry unavailable')
    free[BDFS[1]] = int(matches[0][1].strip()) * 1048576
    ram = next(int(s.split()[1]) * 1024 for s in Path('/proc/meminfo').read_text().splitlines()
               if s.startswith('MemAvailable:'))
    return dict(free_vram_bytes=free, host_available_bytes=ram, disk_free_bytes=disk_free())


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / 'cases.json').exists() or (OUT / 'kernel-watch.log').exists():
        raise RuntimeError('refusing existing campaign records')
    requested, fault, records = [], [], []
    def on_signal(sig, _frame):
        requested.append(sig)
    signal.signal(signal.SIGINT, on_signal); signal.signal(signal.SIGTERM, on_signal)
    child = None
    stop = None
    active = 0.0
    watch = SafetyWatch(lambda *a: print(*a, flush=True))
    with (OUT/'kernel-watch.log').open('w') as journal_log, (OUT/'kernel-watch-error.log').open('w') as err:
        journal = subprocess.Popen(['journalctl', '-k', '-f', '--since', 'now', '--no-pager', '-o', 'short-iso'],
                                   stdout=subprocess.PIPE, stderr=err, text=True, bufsize=1)
        def follow():
            for line in journal.stdout:
                journal_log.write(line); journal_log.flush()
                if SafetyWatch.fault.search(line):
                    fault.append(line.strip())
        thread = threading.Thread(target=follow, daemon=True); thread.start()
        try:
            for name, scene, width, height, samples, enabled in CASES:
                hazard = watch.check(DEVICES)
                if hazard or fault or requested:
                    stop = 'safety: '+str(hazard or fault[0]) if (hazard or fault) else 'signal'; break
                if active >= BUDGET:
                    stop = 'hardware budget'; break
                if name == 'D' and records and BUDGET-active < 1.1*records[0]['wall_seconds']:
                    stop = 'insufficient remaining budget for D'; break
                need = REF_ESTIMATE if name in ('A','D') else SYNTH_ESTIMATE
                if disk_free() - need < DISK_FLOOR:
                    stop = 'projected disk floor before '+name; break
                out = OUT / ('run-'+name)
                if out.exists():
                    raise RuntimeError('fresh output required: '+name)
                command = [str(ARP), '--config', str(BASE/'policy.json'), '--scene', str(scene),
                           '--output-dir', str(out), '--frames', '1-3600', '--width', str(width),
                           '--height', str(height), '--samples', str(samples), '--denoise', 'on',
                           '--denoise-device', 'gpu', '--output-fps', '30']
                if not enabled:
                    command += ['--worker-marginal-gain-percent', '0']
                if CEILING6:
                    command += ['--max-workers-per-gpu', '6']
                env = {k:v for k,v in os.environ.items() if k not in ('HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES',
                       'LD_LIBRARY_PATH', 'PYTHONPATH', 'OMP_PLACES', 'GOMP_CPU_AFFINITY', 'KMP_AFFINITY', 'KMP_HW_SUBSET')}
                env.update(OMP_PROC_BIND='false', OPENBLAS_NUM_THREADS='1')
                rec = dict(case=name, disk_before=disk_free(), active_before=active)
                print('START', name, 'active', round(active,2), 'disk', rec['disk_before'], flush=True)
                with (OUT/('run-'+name+'.log')).open('w') as log, (OUT/('run-'+name+'-resources.jsonl')).open('w') as resource_log:
                    t0 = time.monotonic()
                    next_resource = 0.0
                    child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env)
                    signalled = False
                    while child.poll() is None:
                        hazard = watch.check(DEVICES)
                        if time.monotonic() >= next_resource:
                            try:
                                resource_log.write(json.dumps(dict(seconds=time.monotonic()-t0, **resource_snapshot()))+'\n')
                            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, StopIteration) as exc:
                                resource_log.write(json.dumps(dict(seconds=time.monotonic()-t0, error=str(exc)))+'\n')
                            resource_log.flush()
                            next_resource = time.monotonic() + 2.0
                        if (hazard or fault or requested or disk_free() < DISK_FLOOR) and not signalled:
                            stop = ('safety: '+str(hazard or fault[0]) if (hazard or fault) else
                                    'signal' if requested else 'disk floor')
                            child.send_signal(signal.SIGINT); signalled = True
                        time.sleep(.5)
                    rec.update(wall_seconds=time.monotonic()-t0, exit_code=child.wait(), disk_after=disk_free())
                    child = None
                active += rec['wall_seconds']; records.append(rec)
                (OUT/'cases.json').write_text(json.dumps(records,indent=2)+'\n')
                print('EXIT', name, rec['exit_code'], round(rec['wall_seconds'],2), flush=True)
                manifest = out/'manifest.json'
                if rec['exit_code'] or not manifest.is_file() or not json.loads(manifest.read_text()).get('complete'):
                    stop = stop or 'nonzero or incomplete '+name; break
                if stop: break
                time.sleep(1)
            if stop is None: stop = 'all cases complete'
        finally:
            if child is not None and child.poll() is None:
                child.send_signal(signal.SIGINT); child.wait()
            try:
                watch.close()
            finally:
                if watch.found or fault: stop = 'safety: '+str(watch.found or fault[0])
                journal.terminate(); journal.wait(timeout=10); thread.join(timeout=10)
                (OUT/'campaign-result.json').write_text(json.dumps(dict(stop=stop, active_seconds=active,
                    cases=len(records), disk_free=disk_free()),indent=2)+'\n')
                print('STOP', stop, 'active', round(active,2), flush=True)


if __name__ == '__main__':
    main()
