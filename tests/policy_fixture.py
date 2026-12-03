"""A deterministic synthetic policy, independent of actual workstation settings."""
from pathlib import Path
from arp.arp_cli import arguments as parse

POLICY_PATH = Path(__file__).resolve().parent/'fixtures/render_policy.json'


def arguments(argv):
    args = list(argv)
    if not any(arg == '--config' or arg.startswith('--config=') for arg in args):
        args = ['--config', str(POLICY_PATH), *args]
    return parse(args)
