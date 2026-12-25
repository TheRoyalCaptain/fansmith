"""Give every fan back its original state. Runs from ExecStopPost, also after a crash.

The restore file holds no paths: fans are looked up again by their id.
"""

import sys

from . import hardware, store

RESTORE_FILE = "/run/fansmith/restore.json"


def restore_all(restore_file=RESTORE_FILE, sysfs="/sys"):
    """Returns the list of fan ids that could not be handed back (they were set to 100 %)."""
    try:
        entries = dict(store.read_json(restore_file))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError):
        # The record is unusable, so the original state is unknown: full speed.
        entries = None
    fans = hardware.discover(sysfs).fans
    failed = []
    remaining = {}
    for fan_id in list(fans if entries is None else entries):
        fan = fans.get(fan_id)
        if fan is None:
            if entries:
                remaining[fan_id] = entries[fan_id]  # driver not loaded: keep for later
            continue
        try:
            if entries is None:
                if fan.controllable:
                    fan.full_speed()
                    failed.append(fan_id)
            elif not fan.restore_or_full_speed(entries[fan_id]):
                failed.append(fan_id)
                remaining[fan_id] = entries[fan_id]
        except OSError:
            failed.append(fan_id)
            if entries:
                remaining[fan_id] = entries[fan_id]
    store.write_json(restore_file, remaining)
    return failed


if __name__ == "__main__":
    bad = restore_all()
    if bad:
        print("could not restore, running at 100 %:", ", ".join(bad), file=sys.stderr)
        sys.exit(1)
