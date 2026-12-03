"""Read-only per-PCI GPU memory snapshot. Not a reservation or render authorization."""
import argparse
import json
import math
import re
import subprocess

from arp.render_scheduler import normalize_bdf


def run(args):
    return subprocess.check_output(args, text=True, timeout=10)


def check(backend,bdf,minimum_mb):
    """Free memory in binary MiB for both vendors; minimum_mb is MiB despite its historical name."""
    if backend not in ('nvidia','amd'): raise ValueError('unknown GPU backend')
    if not re.fullmatch(r'[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.0',bdf or ''): raise ValueError('invalid or unprovable PCI BDF')
    if minimum_mb <= 0: raise ValueError('minimum free memory must be positive')
    if backend=='nvidia':
        rows=[[v.strip() for v in row.split(',')] for row in run(['nvidia-smi','--query-gpu=pci.bus_id,memory.free,memory.total','--format=csv,noheader,nounits']).splitlines()]
        # NVIDIA emits eight domain digits; normalize through integer PCI domain.
        matches=[row for row in rows if normalize_bdf(row[0])==normalize_bdf(bdf)]
        if len(matches)!=1: raise RuntimeError('GPU BDF not found uniquely')
        free,total=map(int,matches[0][1:]); unit='MiB'
    else:
        devices=json.loads(run(['amd-smi','list','--json']))
        found=[x for x in devices if normalize_bdf(x['bdf'])==normalize_bdf(bdf)]
        if len(found)!=1: raise RuntimeError('GPU BDF not found uniquely')
        rows=json.loads(run(['amd-smi','metric','--mem-usage','--json']))['gpu_data']
        matches=[x for x in rows if x['gpu']==found[0]['gpu']]
        if len(matches)!=1: raise RuntimeError('GPU memory not found uniquely')
        m=matches[0]['mem_usage']; free=m['free_vram']['value']; total=m['total_vram']['value']; unit=m['free_vram']['unit']
        if unit != 'MB' or m['total_vram'].get('unit') != 'MB': raise RuntimeError('unrecognized memory data')
        unit = 'MiB'  # amd-smi's 'MB' is bytes // 2**20
    if not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in (free,total)) or not 0 <= free <= total or total <= 0:
        raise RuntimeError('invalid GPU memory data')
    return {'backend':backend,'bdf':bdf,'free':free,'total':total,'unit':unit,'minimum_requested':minimum_mb,'passes':free>=minimum_mb,'warning':'snapshot only; no reservation, workload safety, or approval'}


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--backend',required=True,choices=['nvidia','amd']); p.add_argument('--bdf',required=True); p.add_argument('--min-free',required=True,type=int); args=p.parse_args()
    result=check(args.backend,args.bdf,args.min_free); print(json.dumps(result,indent=2)); raise SystemExit(0 if result['passes'] else 2)
