#!/usr/bin/env python3
"""Plot an ARP power-admission session and export sanitized GPU samples.

Example: python plot.py --session out/handoff-0018/run-L/render/session-... --case L
Requires matplotlib. The CSV contains no scene or private paths.
"""
import argparse
import csv
import json
from pathlib import Path
import re

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--session', required=True)
    p.add_argument('--case', choices=('L', 'S'), required=True)
    p.add_argument('--output-dir', default='experiments/power_admission_0018')
    args = p.parse_args()
    session = Path(args.session)
    manifest = json.loads((session.parent / 'manifest.json').read_text())
    events = manifest['worker_admission']['events']
    samples = [json.loads(line) for line in (session / 'gpu-samples.jsonl').read_text().splitlines()]
    lines = (session / 'supervisor.log').read_text().splitlines()
    stamp = lambda line: float(re.match(r'\[\s*([\d.]+)\]', line).group(1))
    first = next(e for e in events if e['action'] == 'spawn')
    log_first = next(stamp(line) for line in lines if 'WORKER_ADMISSION' in line and "'action': 'spawn'" in line)
    tail = stamp([line for line in lines if ' ASSIGN ' in line][-1]) - log_first + first['seconds']
    output = Path(args.output_dir)
    (output / 'data').mkdir(parents=True, exist_ok=True)
    with (output / 'data' / f'run-{args.case}.csv').open('w', newline='') as f:
        fields = ['seconds', 'bdf', 'power_w', 'percent', 'workers', 'warm_workers']
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore', lineterminator='\n')
        writer.writeheader()
        writer.writerows(samples)
    devices = sorted({s['bdf'] for s in samples})
    colors = dict(zip(devices, ['#2878b5', '#d46b20', '#33965d']))
    fig, axes = plt.subplots(2, 1, figsize=(15, 8), sharex=True, constrained_layout=True)
    for bdf in devices:
        rows = [s for s in samples if s['bdf'] == bdf]
        for ax, field in zip(axes, ('power_w', 'percent')):
            ax.plot([s['seconds'] for s in rows], [s.get(field) for s in rows],
                    label=bdf, color=colors[bdf], lw=.9, alpha=.8)
        verdicts = [e for e in events if e.get('gpu') == bdf and e['action'] == 'power-step']
        for e in verdicts:
            t = e['seconds']
            value = e.get('after_w')
            if value is None:
                value = min((s for s in rows if s.get('power_w') is not None),
                            key=lambda s: abs(s['seconds'] - t))['power_w']
            ax = axes[0]
            ax.scatter([t], [value], color=colors[bdf], marker='v' if e['verdict'] == 'retire' else 'o',
                       s=32, edgecolors='black', linewidths=.4, zorder=5)
            ax.annotate(f"{e['slot'].rsplit('#', 1)[-1]}:{e['verdict'][0].upper()}/{e.get('basis', '?')[0].upper()}",
                        (t, value), xytext=(3, 5), textcoords='offset points', color=colors[bdf], fontsize=7)
    for ax in axes:
        ax.axvline(tail, ls=':', color='#555', label='Job tail')
        ax.grid(alpha=.22)
        ax.legend(loc='upper right', ncol=4, fontsize=8)
    axes[0].set_ylabel('Power (W)')
    axes[1].set_ylabel('GPU utilization (%)')
    axes[1].set_ylim(-3, 103)
    axes[1].set_xlabel('Seconds since pool start')
    fig.suptitle(f"Run {args.case}: admission verdicts (slot: K/R/I = keep/retire/inconclusive; U/P = utilization/power basis)")
    fig.savefig(output / f'run-{args.case}.png', dpi=160)
    plt.close(fig)
    print(f'case {args.case}: {len(samples)} samples, job tail {tail:.3f}s')


if __name__ == '__main__':
    main()
