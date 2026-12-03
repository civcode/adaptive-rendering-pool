"""Pure helpers for the batch experiment; no runtime instrumentation."""
import ast
from collections import Counter
from copy import deepcopy
import re
import statistics

ORDER = 'ABBAAB'


def frames(workload):
    if workload == 'W1':
        return list(range(1, 241))
    if workload == 'W2':
        return [1 + 239*i//159 for i in range(160)]
    raise ValueError(workload)


def policies(source):
    a = deepcopy(source)
    b = deepcopy(source)
    assert (a['scheduling']['max_frames_per_batch'], a['scheduling']['target_batch_seconds']) == (4, 2)
    b['scheduling']['max_frames_per_batch'] = 16
    b['scheduling']['target_batch_seconds'] = 8
    check = deepcopy(b)
    check['scheduling']['max_frames_per_batch'] = 4
    check['scheduling']['target_batch_seconds'] = 2
    assert a == check
    return a, b


def assignments(text):
    batches = []
    for line in text.splitlines():
        match = re.fullmatch(r'(?:\[\s*[0-9.]+\] )?ASSIGN (\S+) frames (\[[0-9, ]+\]) threads (\d+)', line)
        if match:
            ids = ast.literal_eval(match.group(2))
            if not isinstance(ids, list) or not ids or any(type(x) is not int for x in ids):
                raise ValueError('invalid assignment')
            batches.append((match.group(1), ids))
    return batches


def batch_stats(batches, validated):
    sizes = [len(ids) for _, ids in batches]
    if not sizes:
        raise ValueError('no assignments')
    # First assignment on each worker is calibration; remaining work can include tail.
    seen = set()
    initial = []
    later = []
    for worker, ids in batches:
        (later if worker in seen else initial).append(len(ids))
        seen.add(worker)
    return dict(count=len(sizes), histogram=dict(sorted(Counter(sizes).items())),
                mean=statistics.mean(sizes), median=statistics.median(sizes), max=max(sizes),
                per_100=100*len(sizes)/validated, initial=initial, later_histogram=dict(sorted(Counter(later).items())))


def can_start(remaining, estimate, reserve=90):
    return remaining >= estimate + reserve


def summarize(records):
    out = {}
    for workload in ('W1', 'W2'):
        variants = {}
        for variant in 'AB':
            values = [r['fps'] for r in records if r['workload'] == workload and r['variant'] == variant and r['valid']]
            if values:
                variants[variant] = {'n': len(values), 'median': statistics.median(values), 'min': min(values), 'max': max(values)}
        if set(variants) == {'A', 'B'}:
            variants['change_percent'] = 100*(variants['B']['median']/variants['A']['median']-1)
        out[workload] = variants
    return out
