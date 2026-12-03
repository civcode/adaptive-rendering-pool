#!/usr/bin/env python3
"""Compatibility entry point for the optional ARP watchdog."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arp.render_pool_watchdog import main

if __name__ == '__main__':
    raise SystemExit(main())
