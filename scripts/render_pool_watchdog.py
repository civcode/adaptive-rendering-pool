#!/usr/bin/env python3
"""Bounded-deadline watchdog around the render pool (handoff 0008 driver, handoff 0011 cleanup fix).

An optional deadline wrapper for the standalone Adaptive Rendering Pool. It launches only
ARP, samples host CPU, per-process Blender CPU/RSS, whole-GPU busy and vendor
memory from outside the pool, and enforces the batch deadline cooperatively.

Deadline behaviour (handoff 0008):
  * monotonic timer; elapsed >= --stop-at  -> SIGINT the pool supervisor (it stops assigning work and requests
    worker release), earlier than --stop-at when observed throughput says the run cannot finish in time;
  * elapsed >= --stop-at + grace            -> SIGTERM the pool supervisor;
  * never SIGKILL, never signal an unrelated process. A process that will not release is reported as a blocker.

Handoff 0011 ownership rules (report 0008 recorded a watchdog telemetry crash that left its pool child live and
holding the per-user lock):
  * the pool child has exactly one owner: monitor() runs under try/finally, so a telemetry, sampling or
    bookkeeping fault still releases the child cooperatively and closes the log;
  * SIGINT, then SIGTERM after the grace, then a bounded wait, then a recorded blocker. No SIGKILL and no
    force-killing timeout;
  * if the watchdog's own parent disappears (agent shell or terminal gone) the watchdog treats it as a stop
    signal and releases the child instead of being orphaned with it;
  * signals are only ever sent to the child this watchdog started.

    python3 scripts/render_pool_watchdog.py \
        --output-dir out/shared/watchdog-run --frames 1-12,120 --budget 600 --stop-at 500 --stop-grace 60 -- \
        --scene scene.blend

The wrapper's --stop-grace controls signals to its owned supervisor; Blender
worker grace comes independently from ARP's scheduling JSON. An incomplete or
stopped ARP run is not reported as success.
"""
import argparse
import datetime
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AMD_BDFS = ['0000:03:00.0', '0000:07:00.0']
TERM_WAIT_SECONDS = 120.


def utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def read(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return ''


def host_cpu(previous):
    """Busy logical-CPU fraction from /proc/stat deltas."""
    fields = Path('/proc/stat').read_text().splitlines()[0].split()[1:]
    values = [int(v) for v in fields]
    busy = sum(values) - sum(values[3:8]) if len(values) >= 8 else sum(values[:4])
    idle = sum(values[4:8]) if len(values) >= 8 else values[4]
    total = busy + idle
    if not previous:
        return None, (busy, total)
    d_busy, d_total = busy - previous[0], total - previous[1]
    return (100.0 * d_busy / d_total if d_total > 0 else None), (busy, total)


def blender_processes():
    out = []
    for entry in os.listdir('/proc'):
        if not entry.isdigit():
            continue
        try:
            cmdline = Path('/proc', entry, 'cmdline').read_bytes().decode(errors='replace').split('\0')
        except Exception:
            continue
        if not cmdline or 'blender' not in Path(cmdline[0]).name:
            continue
        try:
            status = Path('/proc', entry, 'status').read_text()
            stat = Path('/proc', entry, 'stat').read_text().split()
        except Exception:
            continue
        rss = threads = None
        utime = stime = 0
        for line in status.splitlines():
            if line.startswith('VmRSS:'):
                rss = int(line.split()[1]) / 1024.0
            elif line.startswith('Threads:'):
                threads = int(line.split()[1])
        try:
            utime, stime = int(stat[13]), int(stat[14])
        except (IndexError, ValueError):
            pass
        out.append(dict(pid=int(entry), rss_mib=round(rss, 1) if rss else None, threads=threads,
                        cpu_seconds=round((utime + stime) / os.sysconf('SC_CLK_TCK'), 2),
                        cmdline=' '.join(cmdline[:12])))
    return sorted(out, key=lambda p: p['pid'])


def cpu_mask(pid):
    """Cpus_allowed_list of one of our own processes, for launch-environment diagnostics."""
    try:
        for line in Path('/proc', str(pid), 'status').read_text().splitlines():
            if line.startswith('Cpus_allowed_list:'):
                return line.split(':', 1)[1].strip()
    except OSError:
        pass
    return None


def gpu_state(use_vendor=True):
    busy, memory = {}, {}
    for bdf in AMD_BDFS:
        try:
            busy[bdf] = float(Path('/sys/bus/pci/devices', bdf, 'gpu_busy_percent').read_text())
        except Exception:
            busy[bdf] = None
    if use_vendor:
        text = read(['amd-smi', 'metric', '--mem-usage', '--json'], timeout=30)
        try:
            for gpu in json.loads(text).get('gpu_data', []):
                usage = gpu.get('mem_usage', {}).get('free_vram', {})
                key = str(gpu.get('bdf') or gpu.get('gpu') or 'unknown')
                if usage.get('unit') == 'MB':
                    memory[key] = usage.get('value')
        except Exception:
            pass
        row = read(['nvidia-smi', '--query-gpu=pci.bus_id,utilization.gpu,memory.used,memory.total',
                    '--format=csv,noheader,nounits'], timeout=20).strip()
        if row:
            try:
                bdf, util, used, total = [v.strip() for v in row.split(',')]
                busy.setdefault(bdf.lower(), float(util))
                memory[bdf.lower()] = int(total) - int(used)
            except ValueError:
                pass
    return busy, memory


def release_child(child, grace, note):
    """Cooperative release of the one child this watchdog owns: SIGINT, then SIGTERM, then report.

    Returns the exit code, or None when the child refused to exit within the bounded wait. Never SIGKILL and
    never a force-killing timeout: the bounded wait only decides when the blocker is reported.
    """
    if child.poll() is not None:
        return child.returncode
    for sig, wait in ((signal.SIGINT, grace), (signal.SIGTERM, TERM_WAIT_SECONDS)):
        try:
            child.send_signal(sig)
            note('watchdog sent %s to pool supervisor pid %d' % (sig.name, child.pid))
        except ProcessLookupError:
            return child.poll()
        try:
            return child.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            continue
    return None


def monitor(child, args, out, started, record, write_record, log):
    """Sample the pool run and enforce the deadline. Faults propagate to main()'s release path."""
    previous = None
    last_vendor = 0.0
    vendor_busy = vendor_free = {}
    stage = 0
    stop_reason = None
    samples = []
    my_ppid = os.getppid()

    def forward(sig, frame):
        record['signals'].append(dict(at_utc=utc(), elapsed=round(time.monotonic() - started, 2),
                                      direction='received', signal=sig))
        write_record(phase='forwarding %d to pool supervisor pid %d' % (sig, child.pid))
        try:
            child.send_signal(signal.SIGINT)
        except ProcessLookupError:
            pass

    signal.signal(signal.SIGINT, forward)
    signal.signal(signal.SIGTERM, forward)

    while True:
        elapsed = time.monotonic() - started
        percent, previous = host_cpu(previous)
        fps, remaining = None, 0
        if elapsed - last_vendor >= args.vendor_interval or stage:
            vendor_busy, vendor_free = gpu_state(use_vendor=True)
            last_vendor = elapsed
        procs = blender_processes()
        sample = dict(at_utc=utc(), elapsed=round(elapsed, 2),
                      pool_child_cpus_allowed=cpu_mask(child.pid),
                      blender_cpus_allowed=sorted({cpu_mask(q['pid']) for q in procs}),
                      host_cpu_percent=round(percent, 2) if percent is not None else None,
                      blender_processes=len(procs), blender_rss_mib=round(sum(
                          q['rss_mib'] or 0 for q in procs), 1), blender_cpu_seconds=round(
                          sum(q['cpu_seconds'] for q in procs), 2), blender_threads=sorted(
                          {q['threads'] for q in procs if q['threads']}),
                      amd_gpu_busy_percent=vendor_busy, free_vram=vendor_free, pool_completed=None)
        manifest = out / 'manifest.json'
        if manifest.exists():
            try:
                m = json.loads(manifest.read_text())
                sample['pool_completed'] = len(m.get('frames', []))
                sample['pool_expected'] = m.get('frames_expected')
                sample['pool_complete'] = m.get('complete')
            except Exception:
                pass
        if sample['pool_completed'] and elapsed > 30:
            fps = sample['pool_completed'] / elapsed
            remaining = (sample.get('pool_expected') or 0) - sample['pool_completed']
            sample['projected_fps'] = round(fps, 3)
            sample['projected_remaining_seconds'] = round(remaining / fps, 1)
        samples.append(sample)
        try:
            telemetry_path = out.parent / 'external-telemetry.jsonl'
            telemetry_path.write_text(''.join(json.dumps(s, sort_keys=True) + '\n' for s in samples))
        except (TypeError, OSError) as exc:
            # Telemetry must never orphan the pool child: record the fault and keep the deadline logic alive.
            record['telemetry_error'] = '%s: %s' % (type(exc).__name__, exc)
        record['samples'] = len(samples)

        code = child.poll()
        if code is not None:
            return dict(exit_code=code, stop_reason=stop_reason, stop_stage=stage, leftover=procs)

        if os.getppid() != my_ppid:
            write_record(phase='watchdog parent exited; releasing pool supervisor')
            code = release_child(child, args.stop_grace, lambda line: write_record(last_note=line))
            return dict(exit_code=code, stop_reason='parent exited', stop_stage=stage,
                        leftover=blender_processes(), parent_pid_changed=True)

        predicted_late = (fps and remaining and elapsed + remaining / fps > args.stop_at)
        if stage == 0 and (elapsed >= args.stop_at or predicted_late):
            stop_reason = 'deadline reached' if elapsed >= args.stop_at else 'projected finish beyond deadline'
            record['phases']['cooperative-stop'] = dict(at_utc=utc(), elapsed=round(elapsed, 2),
                                                         reason=stop_reason, signal='SIGINT', pid=child.pid)
            child.send_signal(signal.SIGINT)
            stage = 1
            write_record(phase='cooperative stop requested (%s)' % stop_reason)
        elif stage == 1 and elapsed >= args.stop_at + args.stop_grace:
            record['phases']['sigterm'] = dict(at_utc=utc(), elapsed=round(elapsed, 2), pid=child.pid)
            child.send_signal(signal.SIGTERM)
            stage = 2
            write_record(phase='SIGTERM escalation')
        elif stage == 2 and elapsed >= args.stop_at + args.stop_grace + TERM_WAIT_SECONDS:
            write_record(phase='BLOCKER: pool supervisor did not exit cooperatively', exit_code=None,
                         remaining_processes=blender_processes(), stop_reason=stop_reason,
                         note='no SIGKILL issued; report as cleanup blocker')
            return dict(exit_code=None, stop_reason=stop_reason, stop_stage=stage, leftover=None, blocker=True)

        if stage == 0 and predicted_late:
            record['phases'].setdefault('predicted', dict(at_utc=utc(), elapsed=round(elapsed, 2),
                                                           fps=fps, remaining=remaining))
        time.sleep(args.sample_interval)


def main(argv=None):
    p = argparse.ArgumentParser(description='Optional cooperative deadline wrapper for ARP', allow_abbrev=False)
    p.add_argument('--output-dir', dest='out', required=True, help='fresh ARP output directory')
    p.add_argument('--frames', required=True)
    p.add_argument('--budget', type=float, default=1800., help='total validation wall-clock budget in seconds')
    p.add_argument('--stop-at', type=float, default=1500., help='elapsed second to request cooperative stop')
    p.add_argument('--stop-grace', type=float, default=60., help='seconds between SIGINT and SIGTERM')
    p.add_argument('--sample-interval', type=float, default=2.)
    p.add_argument('--vendor-interval', type=float, default=10.)
    p.add_argument('cmd', nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    if min(args.stop_grace, args.sample_interval, args.vendor_interval) <= 0 or args.stop_at <= 0:
        p.error('watchdog timings must be positive')

    common = args.cmd[1:] if args.cmd[:1] == ['--'] else args.cmd
    if any(v.split('=', 1)[0] in {'--output-dir', '--out', '--frames', '--stop-grace', '--dry-run', '-h', '--help'} for v in common):
        p.error('do not override watchdog-owned options or request a dry run through this wrapper')
    out = Path(args.out)
    log_path = out.parent / 'supervisor-stdout.txt'
    record_path = out.parent / 'supervisor-record.json'
    if log_path.exists() or record_path.exists() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        p.error('use a fresh watchdog archive')
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    start_utc = utc()
    deadline_utc = (datetime.datetime.now(datetime.timezone.utc) +
                    datetime.timedelta(seconds=args.budget)).strftime('%Y-%m-%dT%H:%M:%SZ')
    cmd = [sys.executable, str(ROOT/'scripts/adaptive-rendering-pool.py'), '--output-dir', str(out),
           '--frames', args.frames, *common]

    record = dict(start_utc=start_utc, deadline_utc=deadline_utc, budget_seconds=args.budget,
                  stop_at_seconds=args.stop_at, stop_grace_seconds=args.stop_grace, command=cmd,
                  allowed_cpus=sorted(os.sched_getaffinity(0)), signals=[], phases={}, samples=0,
                  telemetry_error=None)

    def write_record(**extra):
        record.update(elapsed_seconds=round(time.monotonic() - started, 2), **extra)
        record_path.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')

    write_record(phase='launching')

    log = log_path.open('w')
    child = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=str(ROOT))
    record['child_pid'] = child.pid
    try:
        result = monitor(child, args, out, started, record, write_record, log)
    except BaseException as exc:
        # Any sampling, telemetry or bookkeeping fault still releases the owned child.
        record['error'] = '%s: %s' % (type(exc).__name__, exc)
        write_record(phase='watchdog fault; releasing pool supervisor cooperatively')
        code = release_child(child, args.stop_grace,
                             lambda line: write_record(last_note=line))
        write_record(phase='watchdog fault handled', exit_code=code,
                     remaining_blender_processes=blender_processes(),
                     cleanup='released' if code is not None else 'BLOCKER: child did not exit')
        raise
    finally:
        log.close()

    if result.get('blocker'):
        return 3
    leftover = result['leftover'] if result['leftover'] is not None else blender_processes()
    write_record(phase='pool supervisor exited', exit_code=result['exit_code'],
                 stop_reason=result['stop_reason'], remaining_blender_processes=leftover,
                 stop_stage=result['stop_stage'], telemetry_records=record['samples'],
                 parent_pid_changed=result.get('parent_pid_changed', False))
    print('supervisor: exit=%s elapsed=%.1f s leftover_blender=%d' % (
        result['exit_code'], time.monotonic() - started, len(leftover)), file=sys.stderr)
    return 0 if result['exit_code'] == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
