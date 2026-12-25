"""The D-Bus service on a private test bus. Without polkit every change must be refused."""

import os
import shutil
import tempfile
import unittest

try:
    from gi.repository import Gio, GLib

    from fansmith.client import DBusClient, DemoClient
    from fansmith.service import Service
except ImportError:  # pragma: no cover
    Gio = None


@unittest.skipIf(Gio is None or not shutil.which("dbus-daemon"), "needs PyGObject and D-Bus")
class DBus(unittest.TestCase):
    def setUp(self):
        bus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        bus.up()
        self.addCleanup(bus.down)
        flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                 | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
        connect = lambda: Gio.DBusConnection.new_for_address_sync(  # noqa: E731
            bus.get_bus_address(), flags, None, None)
        self.demo = DemoClient()
        self.addCleanup(self.demo.close)
        self.server = connect()
        self.service = Service(self.server, self.demo.controller, self.demo)
        self.server.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                              "org.freedesktop.DBus", "RequestName",
                              GLib.Variant("(su)", ("io.github.theroyalcaptain.Fansmith", 0)),
                              None, Gio.DBusCallFlags.NONE, 5000, None)
        self.client = DBusClient()
        self.client.connection = connect()

    def call(self, method, **args):
        answer = []
        self.client.call(method, args, lambda result, error: answer.append((result, error)))
        context = GLib.MainContext.default()
        for _ in range(2000):
            if answer:
                return answer[0]
            context.iteration(True)
        self.fail("no answer")

    def test_reading_needs_no_permission(self):
        state, error = self.call("get_state")
        self.assertIsNone(error)
        self.assertEqual(state["active"], "auto")

    def test_changes_are_refused_without_authorisation(self):
        for method, args in (("set_profile", {"profile_id": "silent"}),
                             ("set_critical", {"cpu": 95, "gpu": 100})):
            self.assertEqual(self.call(method, **args)[1], "not_authorised")
        self.assertEqual(self.demo.controller.config["active"], "auto")

    def test_unknown_methods_are_refused(self):
        self.assertEqual(self.call("release_all")[1], "invalid_request")
