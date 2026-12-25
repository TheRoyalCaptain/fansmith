"""How the app talks to the service: over D-Bus, or in-process for the demo.

call(method, args, done) always calls done(result, error_code) from the main loop.
"""

import json
import shutil
import tempfile

from gi.repository import Gio, GLib

from . import APP_ID, BUS_PATH, FansmithError, __version__, api, demo
from .controller import Controller


class DBusClient:
    def __init__(self):
        self.connection = None

    def call(self, method, args, done):
        try:
            if self.connection is None:
                self.connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            GLib.idle_add(done, None, "no_service")
            return
        self.connection.call(
            APP_ID, BUS_PATH, APP_ID, "Call",
            GLib.Variant("(ss)", (method, json.dumps(args))), GLib.VariantType("(s)"),
            Gio.DBusCallFlags.NONE, 130000, None, self._finish, done)

    def _finish(self, connection, result, done):
        try:
            value = json.loads(connection.call_finish(result).unpack()[0])
        except GLib.Error as error:
            name = Gio.DBusError.get_remote_error(error) or ""
            prefix = f"{APP_ID}.Error."
            done(None, name[len(prefix):] if name.startswith(prefix) else "no_service")
            return
        done(value, None)

    def close(self):
        pass


class DemoClient:
    """A real controller on simulated hardware. Never touches the machine."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="fansmith-demo-")
        self.fake = demo.FakeSysfs.desktop(f"{self.tmp}/sys")
        self.controller = Controller(f"{self.tmp}/state", f"{self.tmp}/run", f"{self.tmp}/sys")
        self.source = GLib.timeout_add_seconds(1, self._tick)

    def _tick(self):
        self.fake.animate()
        self.controller.tick()
        return True

    def update_status(self):
        return {"version": __version__, "update": {}}

    def check_updates(self):
        return None

    install_update = rollback_update = check_updates

    @staticmethod
    def _later(done, result, error):
        def once():
            done(result, error)
            return False  # whatever the callback returns, answer only once
        GLib.idle_add(once)

    def call(self, method, args, done):
        try:
            args = api.parse(method, json.dumps(args))
            result = api.dispatch(self.controller, method, args, self)
            self._later(done, json.loads(json.dumps(result)), None)
        except FansmithError as error:
            self._later(done, None, error.code)

    def close(self):
        GLib.source_remove(self.source)
        shutil.rmtree(self.tmp, ignore_errors=True)
