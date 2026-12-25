"""Translated names and helpers shared by the window, the top bar icon and the command line."""

from .i18n import _


def profile_name(profile):
    names = {"ultra_silent": _("Ultra silent"), "silent": _("Silent"), "balanced": _("Balanced"),
             "performance": _("Performance"), "max": _("Max power"), "auto": _("Automatic (BIOS)")}
    return names.get(profile["id"], profile.get("name", ""))


def with_entries(state, entries):
    """The profile to save when fans get new settings. Built-in profiles stay as they are."""
    active = next(p for p in state["profiles"] if p["id"] == state["active"])
    if active["id"] == "auto":
        data = {"name": _("Manual"), "base": "balanced", "fans": {}}
    elif active["builtin"]:
        data = {"name": _("{name} (custom)").format(name=profile_name(active)),
                "base": active["id"], "fans": {}}
    else:
        data = {"id": active["id"], "name": active["name"], "base": active["base"],
                "fans": dict(active["fans"])}
    data["fans"].update(entries)
    return data
