"""Desktop notifications about heat and fans that need attention."""

from gi.repository import Gio, GLib

from . import prefs
from .i18n import _
from .names import degrees, fan_name


def current(state, settings, previous=()):
    """{key: text} of everything worth a warning right now."""
    found = {}
    if state["emergency"] == "temperature":
        found["emergency"] = _("Too hot: fans are at full speed.")
    elif state["emergency"] == "sensor":
        found["emergency"] = _("CPU sensor failed: fans are at full speed.")
    for fan in state["fans"]:
        if fan["stalled"] or fan["faulted"]:
            found[f"fan:{fan['id']}"] = _("Check this fan: {names}").format(names=fan_name(fan))
    if "restore_failed" in state["warnings"]:
        found["restore"] = _("A fan could not be restored and runs at full speed. Restart the PC.")
    alarm = settings["alarm"]
    for kind, label in (("cpu", _("CPU")), ("gpu", _("Graphics card"))):
        temps = [s["temp"] for s in state["sensors"] if s["kind"] == kind and s["temp"] is not None]
        key = f"alarm:{kind}"
        # Once raised, it has to cool 3 degrees before it can warn again.
        if alarm and temps and max(temps) >= alarm - (3 if key in previous else 0):
            found[key] = _("{what} is at {temperature}").format(
                what=label, temperature=degrees(max(temps), settings["unit"]))
    return found


class Notifier:
    def __init__(self, application, client, prefs_file=None):
        self.application, self.client, self.prefs_file = application, client, prefs_file
        self.seen = set()
        self.source = GLib.timeout_add_seconds(3, self.poll)

    def poll(self):
        self.client.call("get_state", {}, self.on_state)
        return True

    def on_state(self, state, error):
        if error:
            return
        settings = prefs.load(self.prefs_file)
        found = current(state, settings, self.seen)
        for key in set(found) - self.seen:
            if settings["notify"]:
                notification = Gio.Notification.new("Fansmith")
                notification.set_body(found[key])
                notification.set_priority(Gio.NotificationPriority.HIGH)
                self.application.send_notification(key, notification)
        self.seen = set(found)

    def close(self):
        GLib.source_remove(self.source)
