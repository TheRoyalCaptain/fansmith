"""The root service: control loop, D-Bus API, polkit authorisation, suspend handling."""

import json
import os
import socket
import subprocess
import sys
import traceback

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from . import APP_ID, BUS_PATH, FansmithError, __version__, api, store, updater  # noqa: E402
from .controller import Controller  # noqa: E402

XML = f"""
<node><interface name="{APP_ID}">
  <method name="Call">
    <arg type="s" name="method" direction="in"/>
    <arg type="s" name="args" direction="in"/>
    <arg type="s" name="result" direction="out"/>
  </method>
</interface></node>
"""
POLKIT_PREFIX = "io.github.theroyalcaptain.fansmith."
LOGIN = ("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")


def notify(message):
    """sd_notify, for readiness and the watchdog."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.sendto(message.encode(), address)


class SystemUpdates:
    def update_status(self):
        try:
            status = store.read_json(updater.STATUS)
            # A status written by an older version is stale after an upgrade.
            if status.get("version") != __version__:
                status = {}
        except (OSError, ValueError, AttributeError):
            status = {}
        return {"version": __version__, "update": status}

    def _start(self, unit):
        subprocess.run(["/usr/bin/systemctl", "start", "--no-block", unit], check=False)

    def check_updates(self):
        self._start("fansmith-update@check.service")

    def install_update(self):
        self._start("fansmith-update@install.service")

    def rollback_update(self):
        self._start("fansmith-update@rollback.service")


class Service:
    def __init__(self, connection, controller, extra):
        self.connection = connection
        self.controller = controller
        self.extra = extra
        self.loop = GLib.MainLoop()
        self.exit_code = 0
        self.inhibitor = None
        interface = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
        connection.register_object(BUS_PATH, interface, self._on_call, None, None)

    # -- requests ----------------------------------------------------------------------------

    def _on_call(self, _connection, sender, _path, _interface, _name, parameters, invocation):
        method, args_json = parameters.unpack()
        try:
            args = api.parse(method, args_json)
        except FansmithError as error:
            self._fail(invocation, error)
            return
        permission = api.METHODS[method][0]
        if not permission:
            self._run(invocation, method, args)
            return
        # Asynchronous: a password dialog must never stall the control loop.
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        self.connection.call(
            "org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
            "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
            GLib.Variant("((sa{sv})sa{ss}us)",
                         (subject, POLKIT_PREFIX + permission, {}, 1, "")),
            GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE, 120000, None,
            self._on_authorised, (invocation, method, args))

    def _on_authorised(self, connection, result, request):
        invocation, method, args = request
        try:
            allowed = connection.call_finish(result).unpack()[0][0]
        except GLib.Error:
            allowed = False
        if allowed:
            self._run(invocation, method, args)
        else:
            self._fail(invocation, FansmithError("not_authorised"))

    def _run(self, invocation, method, args):
        try:
            result = api.dispatch(self.controller, method, args, self.extra)
            invocation.return_value(GLib.Variant("(s)", (json.dumps(result),)))
        except FansmithError as error:
            self._fail(invocation, error)
        except Exception:
            traceback.print_exc()
            self._fail(invocation, FansmithError("internal_error"))

    def _fail(self, invocation, error):
        invocation.return_dbus_error(f"{APP_ID}.Error.{error.code}", error.detail or error.code)

    # -- loop and suspend --------------------------------------------------------------------

    def tick(self):
        try:
            self.controller.tick()
        except Exception:
            traceback.print_exc()
            self.exit_code = 1  # systemd restarts us; fans are released below
            self.loop.quit()
            return False
        notify("WATCHDOG=1")
        return True

    def take_inhibitor(self):
        """Delay sleep until the fans are handed back."""
        try:
            result, fds = self.connection.call_with_unix_fd_list_sync(
                *LOGIN, "Inhibit",
                GLib.Variant("(ssss)", ("sleep", "Fansmith", "Hand fans back to the BIOS",
                                        "delay")),
                GLib.VariantType("(h)"), Gio.DBusCallFlags.NONE, 5000, None, None)
            self.inhibitor = fds.get(result.unpack()[0])
        except GLib.Error as error:
            print(f"no sleep inhibitor: {error.message}", file=sys.stderr)

    def on_sleep(self, *args):
        sleeping = args[5].unpack()[0]
        if sleeping:
            self.controller.suspend()
            if self.inhibitor is not None:
                os.close(self.inhibitor)
                self.inhibitor = None
        else:
            self.controller.resume()
            self.take_inhibitor()

    def run(self):
        self.connection.signal_subscribe(LOGIN[0], LOGIN[2], "PrepareForSleep", LOGIN[1], None,
                                         Gio.DBusSignalFlags.NONE, self.on_sleep)
        self.take_inhibitor()
        for signum in (2, 15):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, signum, lambda *_: self.loop.quit())
        owner = Gio.bus_own_name_on_connection(
            self.connection, APP_ID, Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
            lambda *_: notify("READY=1"), lambda *_: self.loop.quit())
        GLib.timeout_add_seconds(1, self.tick)
        try:
            self.loop.run()
        finally:
            self.controller.stop()
            Gio.bus_unown_name(owner)
        return self.exit_code


def main():
    connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    controller = Controller("/var/lib/fansmith", "/run/fansmith")
    return Service(connection, controller, SystemUpdates()).run()


if __name__ == "__main__":
    sys.exit(main())
