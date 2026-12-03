"""Launch-local OpenMP bootstrap for both the console script and source entry."""
import os
import sys
from pathlib import Path


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    binding_vars = ('OMP_PLACES', 'GOMP_CPU_AFFINITY', 'KMP_AFFINITY', 'KMP_HW_SUBSET')
    if os.environ.get('OMP_PROC_BIND') != 'false' or any(k in os.environ for k in binding_vars):
        env = dict(os.environ, OMP_PROC_BIND='false')
        for key in binding_vars:
            env.pop(key, None)
        os.execve(sys.executable, [sys.executable, str(Path(__file__).resolve()), *args], env)
    from arp.render_pool_host import main as run
    return run(args)


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(main())
