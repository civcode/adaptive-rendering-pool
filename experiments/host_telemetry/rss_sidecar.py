#!/usr/bin/env python3
"""Read supervisor RSS for an already-running sampler (recovery of RSS field)."""
import csv
import os
import sys
import time
from pathlib import Path
root = Path(sys.argv[1])
sampler = int((root / 'sampler.pid').read_text())
children = Path(f'/proc/{sampler}/task/{sampler}/children').read_text().split()
pid = int(children[0])
with (root/'host.csv').open() as f:
    rows = list(csv.DictReader(f))
elapsed = float(rows[-1]['elapsed_s'])
origin = time.monotonic() - elapsed
with (root/'rss.csv').open('w', newline='') as f:
    writer = csv.writer(f); writer.writerow(['elapsed_s','rss_bytes'])
    while True:
        try:
            stat = Path(f'/proc/{pid}/stat').read_text()
            rss = int(stat[stat.rfind(')')+2:].split()[21]) * os.sysconf('SC_PAGE_SIZE')
        except (OSError, IndexError, ValueError): break
        writer.writerow([round(time.monotonic()-origin,3),rss]); f.flush()
        time.sleep(1)
