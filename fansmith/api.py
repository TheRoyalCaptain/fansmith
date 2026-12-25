"""The methods the service offers, and what permission each one needs."""

import json

from . import FansmithError

READ, CONTROL, CONFIGURE = "", "control", "configure"

# name -> (permission, argument names)
METHODS = {
    "get_state": (READ, ()),
    "export_profile": (READ, ("profile_id",)),
    "get_history": (READ, ()),
    "export_settings": (READ, ()),
    "set_delay": (CONTROL, ("seconds",)),
    "set_schedule": (CONTROL, ("schedule",)),
    "set_rules": (CONTROL, ("rules",)),
    "start_calibration": (CONFIGURE, ("fan_id",)),
    "import_settings": (CONFIGURE, ("text",)),
    "rollback_update": (CONFIGURE, ()),
    "set_profile": (CONTROL, ("profile_id",)),
    "save_profile": (CONTROL, ("data",)),
    "delete_profile": (CONTROL, ("profile_id",)),
    "import_profile": (CONTROL, ("text",)),
    "set_fan_name": (CONTROL, ("fan_id", "name")),
    "disable_fan": (CONTROL, ("fan_id",)),
    "cancel_test": (CONTROL, ()),
    "check_updates": (CONTROL, ()),
    "start_test": (CONFIGURE, ("fan_id",)),
    "confirm_test": (CONFIGURE, ("fan_id", "responded", "role", "name", "allow_stop")),
    "set_fan_role": (CONFIGURE, ("fan_id", "role", "allow_stop")),
    "set_critical": (CONFIGURE, ("cpu", "gpu")),
    "set_update_mode": (CONFIGURE, ("mode",)),
    "install_update": (CONFIGURE, ()),
}

MAX_REQUEST = 128 * 1024


def parse(method, args_json):
    """Return the validated argument dict for a request."""
    if method not in METHODS or len(args_json) > MAX_REQUEST:
        raise FansmithError("invalid_request")
    try:
        args = json.loads(args_json)
    except (ValueError, RecursionError) as error:
        raise FansmithError("invalid_request") from error
    if not isinstance(args, dict) or set(args) != set(METHODS[method][1]):
        raise FansmithError("invalid_request")
    for key, value in args.items():
        if key.endswith("_id") and not isinstance(value, str):
            raise FansmithError("invalid_request")
    return args


def dispatch(controller, method, args, extra):
    """Run a method. ``extra`` supplies what the controller does not do itself (updates)."""
    if method == "get_state":
        return {**controller.state(), **extra.update_status()}
    if method in ("check_updates", "install_update", "rollback_update"):
        return getattr(extra, method)()
    try:
        return getattr(controller, method)(**args)
    except (TypeError, KeyError) as error:
        raise FansmithError("invalid_request") from error
    except OSError as error:
        raise FansmithError("hardware_error", str(error)) from error
