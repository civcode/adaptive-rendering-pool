"""Experimental per-GPU worker cadence (measurements only, not an adaptive rule)."""
import math


class StepSchedule:
    """Experimental fixed cadence: another worker on a GPU only `seconds` after that
    GPU's last worker change (normally the previous worker's first validated frame).

    For measurements of how a GPU responds to each added worker; not an adaptive rule.
    The first worker on a GPU is not gated.
    """
    def __init__(self, seconds):
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError('invalid worker step interval')
        self.seconds = float(seconds)
        self.since = {}

    def membership_changed(self, bdf, now):
        self.since[bdf] = float(now)

    def allows(self, bdf, now):
        since = self.since.get(bdf)
        return since is not None and now - since >= self.seconds
