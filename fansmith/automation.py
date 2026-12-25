"""Temporary profile switching: while a program runs, or during the night hours.

The chosen profile is never changed; this only decides which one is in effect.
"""

import os
import re

from . import FansmithError

MAX_RULES = 32
NO_SCHEDULE = {"enabled": False, "start": "23:00", "end": "07:00", "profile_id": "silent"}


def basename(value):
    """File name of a Linux or Windows (Proton) program path, lower case."""
    return re.split(r"[/\\]", value)[-1].casefold()


def running_programs(proc="/proc", uid=None):
    """Names of running programs. With ``uid`` only those of that user."""
    names = set()
    try:
        entries = os.listdir(proc)
    except OSError:
        return names
    for pid in entries:
        if not pid.isdigit():
            continue
        try:
            if uid is not None and os.stat(os.path.join(proc, pid)).st_uid != uid:
                continue
            with open(os.path.join(proc, pid, "cmdline"), "rb") as f:
                first = f.read(4096).split(b"\0")[0].decode("utf-8", "replace")
            if not first:
                continue  # kernel thread
            with open(os.path.join(proc, pid, "comm"), encoding="utf-8", errors="replace") as f:
                names.add(f.read().strip().casefold())
            names.add(basename(first))
        except OSError:
            continue
    return names


def _minutes(text):
    match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text) if isinstance(text, str) else None
    if not match:
        raise FansmithError("invalid_time")
    return int(match[1]) * 60 + int(match[2])


def in_window(now, start, end):
    """Is ``now`` (minutes since midnight) in [start, end)? The window may cross midnight."""
    if start <= end:
        return start <= now < end
    return now >= start or now < end


def validate_schedule(data, profile_ids):
    if not isinstance(data, dict) or set(data) != set(NO_SCHEDULE) \
            or data["profile_id"] not in profile_ids:
        raise FansmithError("invalid_request")
    _minutes(data["start"]), _minutes(data["end"])
    return {**data, "enabled": data["enabled"] is True}


def validate_rules(rules, profile_ids):
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise FansmithError("invalid_request")
    clean = []
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"program", "profile_id"} \
                or rule["profile_id"] not in profile_ids:
            raise FansmithError("invalid_request")
        program = rule["program"]
        if not isinstance(program, str) or not program.strip() or len(program) > 64 \
                or not program.isprintable() or "/" in program:
            raise FansmithError("invalid_name")
        clean.append({"program": program.strip(), "profile_id": rule["profile_id"]})
    return clean


def override(rules, schedule, programs, now):
    """(key, profile_id, kind, name) of what is in force, or None. Programs go before the clock."""
    for rule in rules:
        # The kernel shortens process names to 15 characters.
        wanted = rule["program"].casefold()
        if wanted in programs or (len(wanted) > 15 and wanted[:15] in programs):
            return (f"app:{wanted}", rule["profile_id"], "app", rule["program"])
    if schedule["enabled"] and in_window(now, _minutes(schedule["start"]),
                                         _minutes(schedule["end"])):
        return ("schedule", schedule["profile_id"], "schedule", "")
    return None
