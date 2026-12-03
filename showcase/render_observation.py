"""Optional read-only inference identity observation; never an ARP control input."""
import subprocess

from showcase import render_scheduler as rs


def detect(policy):
    """Fresh Strata engine detection from the live process table plus unit metadata."""
    processes, error = rs.scan_processes()
    detection = rs.classify_processes(processes, policy['strata_identity'])
    if error:
        detection.state = rs.UNKNOWN; detection.evidence.append('process scan incomplete: '+error)
    for unit in policy['strata_identity'].get('systemd_units', []):
        if 'not engine' in unit['role'] or 'engine' not in unit['role']: continue
        scope = ['--user'] if unit.get('scope') == 'user' else []
        try:
            state = subprocess.run(['systemctl']+scope+['is-active', unit['unit']], capture_output=True, text=True, timeout=2).stdout.strip()
        except Exception as error:
            state = 'unknown'
            detection.evidence.append('unit %s state unreadable: %s' % (unit['unit'], error))
        detection.evidence.append('unit %s is %s (%s)' % (unit['unit'], state or 'unknown', unit['role']))
        if state not in ('active', 'inactive', 'failed') and detection.state != rs.PRESENT:
            detection.state = rs.UNKNOWN
        if state == 'active':
            detection.engine.append(rs.ProcessInfo(-1, [unit['unit']], None)); detection.state = rs.PRESENT
    return detection

