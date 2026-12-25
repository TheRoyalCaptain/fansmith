"""Atomic JSON files for the configuration and the original fan states."""

import json
import os
import tempfile

from . import FansmithError, profiles

UPDATE_MODES = ("", "auto", "download", "off")


def write_json(path, data):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def default_config():
    return {
        "active": "auto",
        "fans": {},      # fan id -> {name, role, enabled, allow_stop}
        "profiles": {},  # profile id -> profile
        "critical": {"cpu": 90, "gpu": 90},
        "update_mode": "",
    }


def _fan_settings(data):
    role = data.get("role", "unknown")
    if role not in profiles.ROLES:
        raise FansmithError("invalid_config")
    return {
        "name": profiles.clean_name(data.get("name", ""), allow_empty=True),
        "role": role,
        "enabled": data.get("enabled") is True,
        "allow_stop": data.get("allow_stop") is True and role == "case",
    }


def load_config(path):
    """Return (config, ok). A damaged file is set aside and never silently overwritten."""
    config = default_config()
    try:
        data = read_json(path)
        config["fans"] = {k: _fan_settings(v) for k, v in data["fans"].items()}
        config["profiles"] = {k: profiles.validate_profile(v) for k, v in data["profiles"].items()}
        for key, high in (("cpu", 95), ("gpu", 100)):
            value = data["critical"][key]
            config["critical"][key] = max(60, min(high, int(value)))
        if data["active"] in profiles.BUILTIN or data["active"] in config["profiles"]:
            config["active"] = data["active"]
        if data["update_mode"] in UPDATE_MODES:
            config["update_mode"] = data["update_mode"]
    except FileNotFoundError:
        return config, True
    except (OSError, ValueError, KeyError, TypeError, AttributeError, FansmithError):
        try:
            os.replace(path, path + ".broken")
        except OSError:
            pass
        return default_config(), False
    return config, True
