#!/usr/bin/env python3
"""Dedicated GPU-only Adaptive Rendering Pool entry point."""
import os
import sys

# Keep this bootstrap ahead of repository/native imports. libgomp reads binding
# settings at initialization, not at each subsequent render. A fresh interpreter
# also avoids relying on the import order of optional native dependencies.
if __name__ == '__main__':
    binding_vars = ('OMP_PLACES', 'GOMP_CPU_AFFINITY', 'KMP_AFFINITY', 'KMP_HW_SUBSET')
    if os.environ.get('OMP_PROC_BIND') != 'false' or any(k in os.environ for k in binding_vars):
        env = dict(os.environ, OMP_PROC_BIND='false')
        for key in binding_vars:
            env.pop(key, None)
        os.execve(sys.executable, [sys.executable, os.path.abspath(__file__), *sys.argv[1:]], env)

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from showcase.render_observation import detect
    from showcase.render_pool_host import main as run
    return run(detect=detect)


if __name__ == "__main__":
    raise SystemExit(main())
