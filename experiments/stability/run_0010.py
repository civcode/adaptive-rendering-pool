"""Sequential, cooperative continuation of handoff 0010; local artifacts stay in its archive."""
from concurrent.futures import CancelledError
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

from arp.render_pool_host import SafetyWatch, host_free_mib
from arp.render_scheduler import Device

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'out/handoff-0010'
SCENE = ROOT.parent / 'visual-odometry-showcase/out/handoff-0008/science-park-1-exterior-animated.blend'
ARP = ROOT / 'out/handoff-0009/venv/bin/arp'
BDES = ('0000:03:00.0', '0000:04:00.0', '0000:07:00.0')
DEVICES = [Device.from_config(dict(name=b, bdf=b, enabled=True,
           vendor='nvidia' if b == BDES[1] else 'amd', backend='OPTIX' if b == BDES[1] else 'HIP',
           min_free_mib=512)) for b in BDES]
TARGET = 1500.0  # fresh continuous campaign; earlier job was separated by a pause
BUDGET = 1800.0 - 41.54  # include the first job against handoff budget
MIN_DISK_BYTES = 5 * 1024**3  # emergency stop; user's 20% threshold override is explicit


def gpu_snapshot():
    gpus = {}
    for b in (BDES[0], BDES[2]):
        root = Path('/sys/bus/pci/devices') / b
        total = int((root / 'mem_info_vram_total').read_text())
        used = int((root / 'mem_info_vram_used').read_text())
        temperatures = {}
        for f in root.glob('hwmon/hwmon*/temp*_input'):
            try:
                temperatures[f.name] = int(f.read_text()) / 1000
            except (OSError, ValueError):
                pass
        gpus[b] = dict(free_bytes=total-used, temperatures_c=temperatures)
    q = subprocess.run(['nvidia-smi', '--query-gpu=pci.bus_id,memory.free,temperature.gpu',
                        '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=10, check=True)
    lines = q.stdout.splitlines()
    matches = [line.split(',') for line in lines if line.strip().lower().startswith('00000000:04:00.0')]
    if len(matches) != 1:
        raise RuntimeError('NVIDIA identity or telemetry unavailable')
    gpus[BDES[1]] = dict(free_bytes=int(matches[0][1].strip()) * 1048576,
                         temperatures_c={'gpu': float(matches[0][2].strip())})
    st = os.statvfs(OUT)
    return dict(gpus=gpus, host_available_mib=host_free_mib(), disk_available_bytes=st.f_bavail*st.f_frsize)


def main():
    journal_path = OUT / 'continuation-kernel.log'
    if journal_path.exists():
        raise RuntimeError('continuation archive already exists')
    signal_requested = []
    def request(sig, _frame):
        signal_requested.append(sig)
    signal.signal(signal.SIGINT, request)
    signal.signal(signal.SIGTERM, request)
    fault = []
    stop_reader = threading.Event()
    with journal_path.open('w') as journal_file, (OUT / 'continuation-journal-error.log').open('w') as jerr:
        journal = subprocess.Popen(['journalctl', '-k', '-f', '--since', 'now', '--no-pager', '-o', 'short-iso'],
                                   stdout=subprocess.PIPE, stderr=jerr, text=True, bufsize=1)
        def read_journal():
            for line in journal.stdout:
                journal_file.write(line); journal_file.flush()
                if SafetyWatch.fault.search(line):
                    fault.append(line.strip())
            stop_reader.set()
        thread = threading.Thread(target=read_journal, daemon=True); thread.start()
        watch = SafetyWatch(lambda *a: print(*a, flush=True))
        records = []
        started = time.monotonic()
        child = None
        stop_reason = None
        try:
            for index in range(2, 1000):
                elapsed = time.monotonic()-started
                hazard = watch.check(DEVICES)
                if fault or hazard or signal_requested:
                    stop_reason = 'safety: '+str(fault[0] if fault else hazard) if (fault or hazard) else 'signal'
                    break
                if elapsed >= TARGET or elapsed >= BUDGET:
                    stop_reason = 'target reached' if elapsed >= TARGET else 'hardware budget'
                    break
                snapshot = gpu_snapshot()
                if snapshot['disk_available_bytes'] < MIN_DISK_BYTES:
                    stop_reason = 'emergency disk floor'; break
                out = OUT / ('job-%03d' % index)
                if out.exists():
                    raise RuntimeError('refusing existing output ' + str(out))
                cmd = [str(ARP), '--config', str(OUT/'policy.json'), '--scene', str(SCENE),
                       '--output-dir', str(out), '--frames', '1-240', '--width', '1280', '--height', '720',
                       '--samples', '16', '--denoise', 'on', '--denoise-device', 'gpu', '--output-fps', '30']
                env = {k:v for k,v in os.environ.items() if k not in ('HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES',
                       'LD_LIBRARY_PATH', 'PYTHONPATH', 'OMP_PLACES', 'GOMP_CPU_AFFINITY', 'KMP_AFFINITY', 'KMP_HW_SUBSET')}
                env.update(OMP_PROC_BIND='false', OPENBLAS_NUM_THREADS='1')
                rec = dict(index=index, start=snapshot, start_elapsed=elapsed)
                print('START', index, 'elapsed', round(elapsed, 2), flush=True)
                with (OUT / ('job-%03d.log' % index)).open('w') as log, (OUT / ('job-%03d-temperature.jsonl' % index)).open('w') as temp:
                    t0 = time.monotonic()
                    child = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
                    next_temp = 0.0
                    requested_stop = False
                    while child.poll() is None:
                        elapsed_job = time.monotonic()-t0
                        hazard = watch.check(DEVICES)
                        if (fault or hazard or signal_requested) and not requested_stop:
                            stop_reason = 'safety: '+str(fault[0] if fault else hazard) if (fault or hazard) else 'signal'
                            child.send_signal(signal.SIGINT); requested_stop = True
                        if elapsed_job >= next_temp:
                            try:
                                temp.write(json.dumps(dict(seconds=elapsed_job, **gpu_snapshot()))+'\n'); temp.flush()
                            except (OSError, ValueError, subprocess.SubprocessError, RuntimeError) as exc:
                                temp.write(json.dumps(dict(seconds=elapsed_job, error=str(exc)))+'\n'); temp.flush()
                            next_temp = elapsed_job+2
                        time.sleep(.2)
                    rec.update(wall_seconds=time.monotonic()-t0, exit_code=child.wait())
                    child = None
                records.append(rec)
                (OUT/'continuation-records.json').write_text(json.dumps(records,indent=2)+'\n')
                print('EXIT', index, 'code', rec['exit_code'], 'seconds', round(rec['wall_seconds'],2), flush=True)
                manifest = out/'manifest.json'
                if rec['exit_code'] or not manifest.is_file() or not json.loads(manifest.read_text()).get('complete'):
                    stop_reason = stop_reason or 'job incomplete or nonzero exit'; break
                if stop_reason:
                    break
                # Allow the journal tail and the async safety checker to settle before the next launch.
                time.sleep(1)
            if stop_reason is None:
                stop_reason = 'job count limit'
        finally:
            if child is not None and child.poll() is None:
                child.send_signal(signal.SIGINT)
                child.wait()
            try:
                watch.close()
            except CancelledError:
                # SafetyWatch may cancel an as-yet-unstarted journal future on shutdown.
                print('SAFETY_MONITOR_CLOSE: pending journal read cancelled', flush=True)
            finally:
                if watch.found:
                    stop_reason = 'safety: '+watch.found
                if fault:
                    stop_reason = 'safety: '+fault[0]
                journal.terminate()  # journalctl is our read-only observer, not a device owner
                journal.wait(timeout=10)
                thread.join(timeout=10)
                print('STOP', stop_reason, 'elapsed', round(time.monotonic()-started, 2), flush=True)
                (OUT/'continuation-result.json').write_text(json.dumps(dict(stop_reason=stop_reason,
                    elapsed_seconds=time.monotonic()-started, jobs=len(records), journal_exited=stop_reader.is_set()),indent=2)+'\n')


if __name__ == '__main__':
    main()
