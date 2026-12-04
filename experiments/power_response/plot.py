#!/usr/bin/env python3
"""Summarize and plot an ARP session without copying private paths or raw logs.

Example: python plot.py --session out/handoff-0016/run-L/render/session-... \
    --case L --output-dir experiments/power_response
Requires matplotlib. The CSV contains only sampled numeric data and device BDFs.
"""
import argparse
import csv
import json
from pathlib import Path
import re
import statistics

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def median(values):
    return statistics.median(values) if values else None


def summarize(session, case, output):
    session = Path(session)
    manifest = json.loads((session.parent / 'manifest.json').read_text())
    events = manifest['worker_admission']['events']
    lines = (session / 'supervisor.log').read_text().splitlines()
    stamp = lambda line: float(re.match(r'\[\s*([\d.]+)\]', line).group(1))
    first = next(e for e in events if e['action'] == 'spawn')
    log_first = next(stamp(line) for line in lines if 'WORKER_ADMISSION' in line and "'action': 'spawn'" in line)
    tail = stamp([line for line in lines if ' ASSIGN ' in line][-1]) - log_first + first['seconds']
    samples = [json.loads(line) for line in (session / 'gpu-samples.jsonl').read_text().splitlines()]
    completions = [json.loads(line) for line in (session / 'completions.jsonl').read_text().splitlines()]
    output = Path(output)
    (output / 'data').mkdir(parents=True, exist_ok=True)
    with (output / 'data' / f'run-{case}.csv').open('w', newline='') as f:
        fields = ['seconds', 'bdf', 'power_w', 'percent', 'workers', 'warm_workers']
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore', lineterminator='\n')
        writer.writeheader()
        writer.writerows(samples)
    devices = sorted({s['bdf'] for s in samples})
    fig, axes = plt.subplots(2, 1, figsize=(14, 8), sharex=True, constrained_layout=True)
    colors = dict(zip(devices, ['#2878b5', '#d46b20', '#33965d']))
    for bdf in devices:
        rows = [s for s in samples if s['bdf'] == bdf]
        for ax, field in zip(axes, ('power_w', 'percent')):
            ax.plot([s['seconds'] for s in rows], [s.get(field) for s in rows],
                    label=bdf, color=colors[bdf], lw=.9, alpha=.8)
        warms = [e for e in events if e.get('bdf') == bdf and e['action'] == 'warm']
        for e in warms:
            nearby = min((s for s in rows if s.get('power_w') is not None),
                         key=lambda s: abs(s['seconds'] - e['seconds']))
            axes[0].scatter([e['seconds']], [nearby['power_w']], color=colors[bdf], marker='v', s=32, zorder=5)
            axes[0].annotate(e['slot'].rsplit('#', 1)[-1], (e['seconds'], nearby['power_w']),
                             xytext=(3, 5), textcoords='offset points', color=colors[bdf], fontsize=7)
    for ax in axes:
        ax.axvline(tail, ls=':', color='#555', label='Job tail')
        ax.grid(alpha=.22)
        ax.legend(loc='upper right', ncol=4, fontsize=8)
    axes[0].set_ylabel('Power (W)')
    axes[1].set_ylabel('GPU utilization (%)')
    axes[1].set_ylim(-3, 103)
    axes[1].set_xlabel('Seconds since pool start')
    fig.suptitle(f'Run {case}: per-GPU power and utilization (triangles: worker warm; number: slot)')
    fig.savefig(output / f'run-{case}.png', dpi=160)
    plt.close(fig)

    result = []
    for bdf in devices:
        relevant = [e for e in events if e.get('bdf') == bdf and e['action'] in ('spawn', 'warm', 'drain', 'interrupt', 'exit')]
        for e in (e for e in relevant if e['action'] == 'warm'):
            start = e['seconds']
            end = min([tail] + [n['seconds'] for n in relevant if n['seconds'] > start])
            if end <= start:
                continue
            count = int(e['slot'].rsplit('#', 1)[-1])
            rows = [s for s in samples if s['bdf'] == bdf and start <= s['seconds'] < end
                    and s.get('power_w') is not None and s.get('percent') is not None]
            powers = [s['power_w'] for s in rows]
            last30 = [s['power_w'] for s in rows if s['seconds'] >= end - 30]
            # A full 30-second reference is needed; do not imply a short tail is a plateau.
            reference = median(last30) if end - start >= 30 else None
            rolling = []
            for i, sample in enumerate(rows):
                t = sample['seconds']
                window = [s for s in rows[:i + 1] if t - 10 <= s['seconds'] <= t]
                if window and window[-1]['seconds'] - window[0]['seconds'] >= 9.5:
                    rolling.append((t, median([s['power_w'] for s in window])))
            settling = None
            if reference is not None and rolling:
                last_bad = max((i for i, (_, value) in enumerate(rolling)
                                if abs(value-reference) > .02*reference), default=-1)
                if last_bad + 1 < len(rolling):
                    settling = rolling[last_bad + 1][0] - start
            completed = sum(1 for c in completions if c['bdf'] == bdf and start <= c['seconds'] < end)
            med = median(powers)
            result.append(dict(bdf=bdf, workers=count, start=start, end=end, duration=end-start,
                frames=completed, fps=completed/(end-start), samples=len(rows),
                power_mean=statistics.mean(powers) if powers else None, power_median=med,
                power_mad=median([abs(x-med) for x in powers]) if powers else None,
                power_last30=reference, util_mean=statistics.mean([s['percent'] for s in rows]) if rows else None,
                util_median=median([s['percent'] for s in rows]), settling_seconds=settling))
    return {'case': case, 'tail_seconds': tail, 'stretches': result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', required=True)
    parser.add_argument('--case', choices=('L', 'S'), required=True)
    parser.add_argument('--output-dir', default='experiments/power_response')
    args = parser.parse_args()
    print(json.dumps(summarize(args.session, args.case, args.output_dir), indent=2))


if __name__ == '__main__':
    main()
