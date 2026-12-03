"""Sequential, budgeted throughput comparison of installed ARP variants (e.g. main vs a fix branch).

Each variant is an installed `arp` executable (one virtual environment per variant).
Every run uses the same job JSON and policy, a fresh output directory, and is timed
from immediately before process creation to process exit. No subprocess is ever
force-killed: Ctrl-C forwards one SIGINT to the owned supervisor and waits for it.

    python3 experiments/throughput/compare.py run --archive out/handoff-0004/throughput \
        --variant main=/path/venv-main/bin/arp --variant branch=/path/venv-branch/bin/arp \
        --policy policy.json --job job.json --order main,branch,branch,main,main,branch --budget 480

    python3 experiments/throughput/compare.py analyze --archive out/handoff-0004/throughput

Metrics come from the run's own manifest and completions.jsonl through
`arp.render_pool_host.throughput_summary`, so a variant whose manifest has no
`throughput` section (main before this branch) is measured the same way.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arp.render_pool_host import throughput_summary  # noqa: E402

BINDING = ('OMP_PLACES', 'GOMP_CPU_AFFINITY', 'KMP_AFFINITY', 'KMP_HW_SUBSET')


def child_env():
    env = {k: v for k, v in os.environ.items() if k not in BINDING}
    env.update(OMP_PROC_BIND='false', OPENBLAS_NUM_THREADS='1')
    return env


def can_start(elapsed, budget, durations):
    """Start another run only if the slowest run so far (x1.25) still fits the budget."""
    estimate = 1.25 * max(durations) if durations else 0.
    return elapsed + estimate <= budget


def run(args):
    archive = Path(args.archive)
    archive.mkdir(parents=True, exist_ok=False)
    variants = dict(v.split('=', 1) for v in args.variant)
    order = args.order.split(',')
    if set(order) - variants.keys():
        raise SystemExit('order names an unknown variant')
    started, durations, records = time.monotonic(), [], []
    for index, name in enumerate(order, 1):
        if not can_start(time.monotonic() - started, args.budget, durations):
            records.append(dict(index=index, variant=name, skipped='budget'))
            break
        out = archive / ('%02d-%s' % (index, name))
        cmd = [variants[name], '--config', args.policy, '--job-config', args.job, '--output-dir', str(out)]
        with (archive / ('%02d-%s.log' % (index, name))).open('w') as log:
            t0 = time.monotonic()
            child = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=child_env())
            try:
                code = child.wait()
            except KeyboardInterrupt:
                child.send_signal(signal.SIGINT)
                code = child.wait()
                records.append(dict(index=index, variant=name, wall_seconds=time.monotonic() - t0,
                                    exit_code=code, interrupted=True))
                break
            wall = time.monotonic() - t0
        durations.append(wall)
        records.append(dict(index=index, variant=name, wall_seconds=wall, exit_code=code, output=out.name))
        (archive / 'runs.json').write_text(json.dumps(records, indent=1))
        # Never launch another hardware run after an abnormal or safety stop.
        if code != 0:
            break
    (archive / 'runs.json').write_text(json.dumps(records, indent=1))
    print(json.dumps(analyze_archive(archive), indent=1))


def measure(out, wall_seconds):
    """Throughput of one run directory, independent of the ARP version that wrote it."""
    manifest = json.loads((Path(out) / 'manifest.json').read_text())
    completions = []
    for path in Path(out).glob('session-*/completions.jsonl'):
        for line in path.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                completions.append((row['seconds'], row['bdf'], row['backend']))
    events = (manifest.get('worker_admission') or {}).get('events', [])
    t = throughput_summary(completions, events, manifest['elapsed_seconds'])
    peak = (manifest.get('worker_admission') or {}).get('peak_workers', {})
    reserve = manifest.get('worker_admission', {})
    return dict(complete=manifest.get('complete') is True, frames=len(manifest.get('frames', [])),
                frames_expected=manifest.get('frames_expected'),
                fps_external_wall=round(len(manifest['frames']) / wall_seconds, 4) if wall_seconds else None,
                fps_render_phase=t['fps_render_phase'], fps_after_first_frame=t['fps_after_first_frame'],
                launch_to_first_frame_seconds=t['launch_to_first_frame_seconds'],
                render_phase_seconds=t['render_phase_seconds'], peak_workers=peak,
                reserve_bytes=reserve.get('reserve_bytes'),
                frames_by_gpu={b: d['frames'] for b, d in t['devices'].items()},
                manifest_throughput=manifest.get('throughput'))


def spread(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return dict(n=len(values), median=round(statistics.median(values), 4),
                min=round(min(values), 4), max=round(max(values), 4))


def analyze_archive(archive):
    archive = Path(archive)
    records = json.loads((archive / 'runs.json').read_text())
    runs = []
    for r in records:
        if r.get('skipped') or r.get('interrupted'):
            runs.append(dict(r, valid=False))
            continue
        try:
            m = measure(archive / r['output'], r['wall_seconds'])
        except (OSError, ValueError, KeyError) as exc:
            runs.append(dict(r, valid=False, analysis_error=type(exc).__name__))
            continue
        runs.append(dict(r, **m, valid=r['exit_code'] == 0 and m['complete']))
    summary = {}
    for name in sorted({r['variant'] for r in runs}):
        valid = [r for r in runs if r['variant'] == name and r['valid']]
        summary[name] = {k: spread([r[k] for r in valid]) for k in
                         ('fps_external_wall', 'fps_render_phase', 'fps_after_first_frame',
                          'launch_to_first_frame_seconds', 'wall_seconds')}
    result = dict(runs=runs, summary=summary)
    (archive / 'analysis.json').write_text(json.dumps(result, indent=1, sort_keys=True))
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest='command', required=True)
    r = sub.add_parser('run')
    r.add_argument('--archive', required=True)
    r.add_argument('--variant', action='append', required=True, help='name=/path/to/arp')
    r.add_argument('--policy', required=True)
    r.add_argument('--job', required=True)
    r.add_argument('--order', required=True, help='comma-separated variant names, alternating')
    r.add_argument('--budget', type=float, required=True, help='seconds of hardware time for all runs')
    a = sub.add_parser('analyze')
    a.add_argument('--archive', required=True)
    args = p.parse_args(argv)
    if args.command == 'run':
        run(args)
    else:
        print(json.dumps(analyze_archive(args.archive), indent=1, sort_keys=True))


if __name__ == '__main__':
    main()
