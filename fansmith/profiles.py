"""Fan roles, curves, built-in profiles and validation of everything that comes from outside."""

import json
import re

from . import FansmithError

ROLES = ("unknown", "cpu", "pump", "gpu", "case")
# Lowest duty per role. A CPU fan or pump is never stopped. Fans are controlled without being
# identified first, so an unknown one gets a floor that is also safe for most pumps.
FLOORS = {"unknown": 50, "cpu": 30, "pump": 60, "gpu": 30, "case": 20}
BUILTIN = ("ultra_silent", "silent", "balanced", "performance", "max", "auto")
FORMAT = "fansmith-profile"
MAX_PROFILES = 50
MAX_IMPORT = 64 * 1024
RPM_RANGE = (100, 10000)

_CPU = {
    "ultra_silent": [[50, 30], [70, 40], [80, 65], [88, 100]],
    "max": [[30, 100], [100, 100]],
    "silent": [[40, 30], [60, 40], [75, 65], [85, 100]],
    "balanced": [[40, 40], [60, 55], [70, 75], [80, 100]],
    "performance": [[35, 55], [55, 75], [70, 100]],
}
_GPU = {
    "ultra_silent": [[50, 30], [70, 45], [80, 70], [88, 100]],
    "max": [[30, 100], [100, 100]],
    "silent": [[40, 30], [60, 45], [75, 70], [85, 100]],
    "balanced": [[40, 40], [60, 60], [70, 80], [80, 100]],
    "performance": [[35, 55], [55, 80], [70, 100]],
}
_PUMP = {
    "ultra_silent": [[50, 60], [75, 80], [85, 100]],
    "max": [[30, 100], [100, 100]],
    "silent": [[40, 60], [70, 80], [80, 100]],
    "balanced": [[40, 70], [65, 90], [75, 100]],
    "performance": [[30, 100]],
}
_CASE = {
    "ultra_silent": [[50, 20], [65, 25], [75, 50], [88, 100]],
    "max": [[30, 100], [100, 100]],
    "silent": [[40, 25], [60, 35], [75, 60], [85, 100]],
    "balanced": [[40, 35], [60, 50], [70, 70], [80, 100]],
    "performance": [[35, 50], [55, 70], [70, 100]],
}
_BY_ROLE = {"unknown": _CPU, "cpu": _CPU, "pump": _PUMP, "gpu": _GPU, "case": _CASE}


def builtin_points(profile_id, role):
    return [list(p) for p in _BY_ROLE[role][profile_id]]


def interpolate(points, temp):
    if temp <= points[0][0]:
        return points[0][1]
    for (t0, p0), (t1, p1) in zip(points, points[1:]):
        if temp <= t1:
            return p0 + (p1 - p0) * (temp - t0) / (t1 - t0)
    return points[-1][1]


EDIT_TEMPS = (20, 100)


def move_point(points, index, temp, percent):
    """Drag one point without ever producing an invalid curve."""
    low = points[index - 1] if index > 0 else [EDIT_TEMPS[0] - 1, 0]
    high = points[index + 1] if index + 1 < len(points) else [EDIT_TEMPS[1] + 1, 100]
    points[index] = [round(max(low[0] + 1, min(high[0] - 1, temp))),
                     round(max(low[1], min(high[1], percent)))]


def add_point(points, temp, percent):
    """Insert a point; returns its index, or None when there is no room for it."""
    temp = round(temp)
    if len(points) >= 16 or any(p[0] == temp for p in points):
        return None
    index = sum(1 for p in points if p[0] < temp)
    low = points[index - 1][1] if index else 0
    high = points[index][1] if index < len(points) else 100
    points.insert(index, [temp, round(max(low, min(high, percent)))])
    return index


def clean_name(value, allow_empty=False):
    if not isinstance(value, str):
        raise FansmithError("invalid_name")
    value = value.strip()
    if len(value) > 60 or not value.isprintable() or (not value and not allow_empty):
        raise FansmithError("invalid_name")
    return value


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise FansmithError("invalid_curve")
    return round(value)


def validate_points(points):
    if not isinstance(points, list) or not 1 <= len(points) <= 16:
        raise FansmithError("invalid_curve")
    result = []
    for point in points:
        if not isinstance(point, list) or len(point) != 2:
            raise FansmithError("invalid_curve")
        temp, percent = _number(point[0], 0, 110), _number(point[1], 0, 100)
        if result and (temp <= result[-1][0] or percent < result[-1][1]):
            raise FansmithError("invalid_curve", "temperatures must rise and speeds must not fall")
        result.append([temp, percent])
    return result


def _validate_entry(entry):
    """One fan in a profile: a curve {sensors, points}, a fixed {percent} or a target {rpm}."""
    if not isinstance(entry, dict):
        raise FansmithError("invalid_profile")
    if set(entry) == {"percent"}:
        return {"percent": _number(entry["percent"], 0, 100)}
    if set(entry) == {"rpm"}:
        return {"rpm": _number(entry["rpm"], *RPM_RANGE)}
    if set(entry) - {"sensors", "points"}:
        raise FansmithError("invalid_profile")
    sensors = entry.get("sensors", [])
    if not isinstance(sensors, list) or len(sensors) > 8 or not all(map(_valid_id, sensors)):
        raise FansmithError("invalid_profile")
    return {"sensors": list(sensors), "points": validate_points(entry.get("points"))}


def validate_profile(data):
    """Return a clean copy of a custom profile: {name, base, fans: {fan_id: entry}}."""
    if not isinstance(data, dict) or set(data) - {"id", "name", "base", "fans"}:
        raise FansmithError("invalid_profile")
    base = data.get("base", "balanced")
    if base not in _CPU:
        raise FansmithError("invalid_profile")
    fans = data.get("fans", {})
    if not isinstance(fans, dict) or len(fans) > 64:
        raise FansmithError("invalid_profile")
    clean = {}
    for fan_id, entry in fans.items():
        if not _valid_id(fan_id):
            raise FansmithError("invalid_profile")
        clean[fan_id] = _validate_entry(entry)
    return {"name": clean_name(data.get("name")), "base": base, "fans": clean}


def _valid_id(value):
    """Ids are only ever compared with discovered ids, never used as a path."""
    return isinstance(value, str) and re.fullmatch(r"[\w.:@/\-]{1,200}", value) is not None


def export_profile(profile):
    return json.dumps({"format": FORMAT, "version": 1, "profile": validate_profile(profile)}, indent=2)


def import_profile(text):
    if not isinstance(text, str) or len(text) > MAX_IMPORT:
        raise FansmithError("invalid_import")
    try:
        data = json.loads(text)
        if data.get("format") != FORMAT or data.get("version") != 1:
            raise FansmithError("invalid_import")
        return validate_profile(data["profile"])
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise FansmithError("invalid_import") from error
