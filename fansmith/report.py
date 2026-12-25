"""An anonymous description of the fan hardware, for bug reports. No names, serials or users."""

import json
import os
import platform

from . import __version__, hardware


def build(sysfs="/sys"):
    dmi = os.path.join(sysfs, "class", "dmi", "id")
    found = hardware.discover(sysfs)
    return json.dumps({
        "fansmith": __version__,
        "kernel": platform.release(),
        "board_vendor": hardware.read_text(os.path.join(dmi, "board_vendor")),
        "board": hardware.read_text(os.path.join(dmi, "board_name")),
        "chassis_type": hardware.read_int(os.path.join(dmi, "chassis_type")),
        "fans": [{"id": f.id, "controllable": f.controllable, "reason": f.reason, "rpm": f.rpm(),
                  "percent": f.percent(), "mode": hardware.read_int(f.enable_path)}
                 for f in found.fans.values()],
        "sensors": [{"id": s.id, "label": s.label, "kind": s.kind, "temp": s.read()}
                    for s in found.sensors.values()],
        "notes": found.notes,
    }, indent=2)
