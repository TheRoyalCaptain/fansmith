"""Per-user preferences of the window and top bar icon (not of the fans)."""

import json
import os

from gi.repository import GLib

LOGIN = ("background", "window", "off")
UNITS = ("c", "f")
DEFAULTS = {"login": "background", "tray": True, "notify": True, "alarm": 0, "unit": "c"}


def path():
    return os.path.join(GLib.get_user_config_dir(), "fansmith", "prefs.json")


def load(file=None):
    try:
        with open(file or path(), encoding="utf-8") as f:
            data = json.load(f)
        alarm = data.get("alarm", 0)
        return {"login": data["login"] if data.get("login") in LOGIN else DEFAULTS["login"],
                "tray": data.get("tray") is not False,
                "notify": data.get("notify") is not False,
                "alarm": alarm if type(alarm) is int and 0 <= alarm <= 110 else 0,
                "unit": data["unit"] if data.get("unit") in UNITS else "c"}
    except (OSError, ValueError, KeyError, AttributeError):
        return dict(DEFAULTS)


def save(prefs, file=None):
    file = file or path()
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        json.dump(prefs, f)
