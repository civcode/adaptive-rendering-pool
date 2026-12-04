#!/usr/bin/env python3
"""Launch one ARP run with read-only 1 Hz disk monitoring and SIGINT guards.

Usage: guarded_run.py OUTPUT_DIR SECONDS -- COMMAND ...
Budget is the remainder of the shared active-hardware allowance. No kill/timeout.
"""
import json
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
root = Path(sys.argv[1]); budget = float(sys.argv[2]); assert sys.argv[3] == '--'
stop = False

def request_stop(*_):
    global stop
    stop = True
signal.signal(signal.SIGINT, request_stop)
signal.signal(signal.SIGTERM, request_stop)
start = time.monotonic(); reason = None
with (root/'run.log').open('w') as log, (root/'resources.jsonl').open('w') as data:
    p = subprocess.Popen(sys.argv[4:], stdout=log, stderr=subprocess.STDOUT)
    while p.poll() is None:
        elapsed = time.monotonic() - start
        free = shutil.disk_usage(root).free
        data.write(json.dumps({'seconds':elapsed,'disk_free':free})+'\n'); data.flush()
        if reason is None and (stop or free < 50_000_000_000 or elapsed >= budget):
            reason = 'signal' if stop else ('disk floor' if free < 50_000_000_000 else 'hardware budget')
            p.send_signal(signal.SIGINT)
        time.sleep(1)
    result = {'seconds':time.monotonic()-start,'exit':p.returncode,'stop':reason,'min_free_note':'see resources.jsonl'}
    (root/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(result,flush=True)
