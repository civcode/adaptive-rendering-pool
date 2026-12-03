"""Read-only native dependency preflight and immutable render input inventory."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import signal
import subprocess
import time

from showcase.render_pool import fingerprint

ROOT = Path(__file__).resolve().parents[1]
SCANNER = ROOT/'scripts/scan_arp_dependencies.py'
BLENDER_READ_ONLY = ('--background', '--factory-startup', '--disable-autoexec')
PREFIX = 'ARP_DEPENDENCIES_V1 '


def scanner_output(text, scene):
    messages = [row[len(PREFIX):] for row in text.splitlines() if row.startswith(PREFIX)]
    try:
        data, = map(json.loads, messages)
        if set(data) != {'scene', 'paths', 'libraries', 'blender', 'build_hash'}:
            raise ValueError('invalid fields')
        if not isinstance(data['scene'], str) or Path(data['scene']).resolve(strict=True) != scene:
            raise ValueError('scanner inspected a different scene')
        for field in ('paths', 'libraries'):
            entries = data[field]
            if (not isinstance(entries, list) or
                    any(not isinstance(p, str) or '\x00' in p or not Path(p).is_absolute() for p in entries) or
                    entries != sorted(set(entries))):
                raise ValueError('invalid path list')
        if not set(data['libraries']) <= set(data['paths']):
            raise ValueError('unaccounted linked library')
        if not all(isinstance(data[k], str) and data[k] for k in ('blender', 'build_hash')):
            raise ValueError('missing Blender build identity')
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValueError(f'malformed Blender dependency inventory: {exc}') from exc
    return data


def inspect_scene(blender, scene):
    """No render or vendor probes. Interrupt then terminate only our own child."""
    command = [blender, *BLENDER_READ_ONLY, str(scene), '--python-exit-code', '1', '--python', str(SCANNER)]
    interrupted = None
    parent = os.getppid()

    def stop(sig, _):
        nonlocal interrupted
        interrupted = sig

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    child = None
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, errors='replace', start_new_session=True)
        deadline = time.monotonic() + 180
        while True:
            if interrupted is not None or os.getppid() != parent:
                raise ValueError('Blender dependency inspection interrupted or supervisor parent exited')
            if time.monotonic() >= deadline:
                raise ValueError('Blender dependency inspection exceeded 180 seconds (no render started)')
            try:
                output, _ = child.communicate(timeout=1)
                break
            except subprocess.TimeoutExpired:
                pass
        if interrupted is not None or os.getppid() != parent:
            raise ValueError('Blender dependency inspection interrupted or supervisor parent exited')
        if child.returncode:
            raise ValueError(f'Blender dependency inspection failed (exit {child.returncode}):\n' + '\n'.join(output.splitlines()[-16:]))
        return scanner_output(output, scene)
    finally:
        try:
            if child is not None and child.poll() is None:
                for sig in (signal.SIGINT, signal.SIGTERM):
                    if child.poll() is not None:
                        break
                    try:
                        child.send_signal(sig)
                        child.communicate(timeout=15)
                    except ProcessLookupError:
                        break
                    except subprocess.TimeoutExpired:
                        continue
                if child.poll() is None:
                    raise RuntimeError(f'cooperative dependency-inspector exit incomplete (PID {child.pid})')
        finally:
            if child is not None:
                child.stdout.close()
            for sig, old in previous.items():
                signal.signal(sig, old)


def supplemental_paths(roots, out):
    files = []
    for root in roots:
        require_input(root, out, directory_allowed=True)
        if root.is_file():
            files.append(root)
            continue
        if out.is_relative_to(root.resolve()) or out.is_relative_to(root.absolute()):
            raise ValueError('output must not be inside an asset directory: ' + str(root))
        folders = [root]
        while folders:
            folder = folders.pop()
            for path in folder.iterdir():
                require_input(path, out, directory_allowed=True)
                if path.is_file():
                    files.append(path)
                elif path.is_symlink():
                    raise ValueError(f'supplemental directory symlink needs a separate --asset: {path}')
                else:
                    folders.append(path)
    return files


def require_input(path, out, directory_allowed=False):
    if path.absolute().is_relative_to(out) or path.resolve().is_relative_to(out):
        raise ValueError('output must not contain source inputs: ' + str(path))
    if not (path.is_file() or (directory_allowed and path.is_dir())):
        raise ValueError('missing or invalid input: ' + str(path))


@dataclass(frozen=True)
class Inputs:
    scene: Path
    out: Path
    fixed: tuple
    supplements: tuple
    inventory: dict
    timeline: Path

    def fixed_paths(self):
        return (*self.fixed, *((self.timeline,) if os.path.lexists(self.timeline) else ()))

    def controls(self):
        return (self.scene, *self.fixed_paths(), *supplemental_paths(self.supplements, self.out))

    def snapshot(self, settings):
        paths = (*self.controls(), *map(Path, self.inventory['paths']))
        for path in paths:
            require_input(path, self.out)
        return fingerprint(self.scene, settings, paths)

    def discovery(self):
        canonical = lambda paths: sorted({str(Path(p).resolve(strict=True)) for p in paths})
        return dict(mode='blender-static-v1', blender=self.inventory['blender'], build_hash=self.inventory['build_hash'],
                    discovered=canonical(self.inventory['paths']), libraries=canonical(self.inventory['libraries']),
                    supplemental=canonical(supplemental_paths(self.supplements, self.out)))


def prepare_inputs(blender, scene, out, fixed, supplements, config_digest, expected_job=None):
    """Verify the root/control files across inspection and recheck linked inventories.

    Blender loads libraries before their paths are known. With links, take a
    second inventory *bracketed* by identical file snapshots before accepting it.
    """
    start = time.monotonic()
    inputs = Inputs(scene, out, tuple(fixed), tuple(Path(p).absolute() for p in supplements),
                    {'paths': []}, scene.with_name('timeline.json'))
    # Validate explicit paths before launching even the read-only inspector.
    before = inputs.snapshot({})
    expected = {f['path']: f['sha256'] for f in before['files']}
    config = str(inputs.fixed[0].resolve())
    if expected.get(config) != config_digest:
        raise ValueError('ARP configuration changed after parsing')
    if expected_job is not None:
        job_path, canonical, digest = expected_job
        if str(job_path.resolve(strict=True)) != canonical or expected.get(canonical) != digest:
            raise ValueError('ARP job configuration changed after parsing')
    scanned = inspect_scene(blender, scene)
    inputs = Inputs(scene, out, inputs.fixed, inputs.supplements, scanned, inputs.timeline)
    checked = inputs.snapshot({})
    now = {f['path']: f['sha256'] for f in checked['files']}
    if ({str(p.resolve(strict=True)) for p in inputs.controls()} != expected.keys()
            or not expected.items() <= now.items()):
        raise ValueError('input changed during Blender dependency inspection')
    if scanned['libraries']:
        if inspect_scene(blender, scene) != scanned or inputs.snapshot({}) != checked:
            raise ValueError('linked-library dependencies changed during inspection')
    return inputs, checked, time.monotonic() - start
