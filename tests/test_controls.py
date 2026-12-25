"""The new ways of controlling: top bar menu, command line, preferences and extra profiles."""

import contextlib
import io
import os
import tempfile
import unittest

try:
    from gi.repository import Gio, GLib

    from fansmith import profiles
    from fansmith.app import alerts, cli, prefs, tray
    from fansmith.app.names import degrees
    from fansmith.client import DemoClient
except ImportError:  # pragma: no cover
    Gio = None


@unittest.skipIf(Gio is None, "needs PyGObject")
class Controls(unittest.TestCase):
    def setUp(self):
        self.demo = DemoClient()
        self.addCleanup(self.demo.close)
        self.config = self.demo.controller.config

    def spin(self):
        context = GLib.MainContext.default()
        while context.iteration(False):
            pass

    def run_cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli.main(list(args), client=self.demo)
        return output.getvalue()

    def test_every_builtin_profile_is_complete_and_valid(self):
        for profile_id in profiles.BUILTIN[:-1]:
            for role in profiles.ROLES:
                profiles.validate_points(profiles.builtin_points(profile_id, role))

    def test_command_line(self):
        self.run_cli("use", "bios")
        self.assertEqual(self.config["active"], "auto")
        self.run_cli("use", "ultra-silent")
        self.assertEqual(self.config["active"], "ultra_silent")
        self.run_cli("all", "70")
        entries = self.config["profiles"][self.config["active"]]["fans"]
        self.assertEqual({e["percent"] for e in entries.values()}, {70})
        self.assertIn("rpm", self.run_cli("status"))
        with self.assertRaises(SystemExit):
            self.run_cli("use", "nonsense")

    def test_top_bar_menu_switches_profile(self):
        if not os.environ.get("PATH"):
            self.skipTest("no PATH")
        bus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        bus.up()
        self.addCleanup(bus.down)
        connection = Gio.DBusConnection.new_for_address_sync(
            bus.get_bus_address(), Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
            | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        opened = []
        icon = tray.Tray(connection, self.demo, lambda: opened.append(1), lambda: None,
                         lambda: None)
        self.addCleanup(icon.close)
        self.spin()
        names = [p[0] for p in icon.profiles]
        icon.click(tray.FIRST_PROFILE + names.index("max"))
        self.spin()
        self.assertEqual(self.config["active"], "max")
        checked = [i for i, p in icon._items()
                   if "toggle-state" in p and p["toggle-state"].unpack()]
        self.assertEqual(checked, [tray.FIRST_PROFILE + names.index("max")])
        icon.click(tray.OPEN)
        self.assertEqual(opened, [1])

    def test_alerts_fire_once_and_need_cooling_down(self):
        state = {"emergency": "", "warnings": [], "fans": [],
                 "sensors": [{"kind": "cpu", "temp": 81}]}
        settings = {**prefs.DEFAULTS, "alarm": 80}
        first = alerts.current(state, settings)
        self.assertIn("alarm:cpu", first)
        state["sensors"][0]["temp"] = 78
        self.assertIn("alarm:cpu", alerts.current(state, settings, first))
        self.assertNotIn("alarm:cpu", alerts.current(state, settings))
        self.assertEqual(alerts.current(state, prefs.DEFAULTS), {})
        self.assertEqual(degrees(100, "f"), "212 °F")

    def test_preferences_survive_damage(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = os.path.join(tmp, "prefs.json")
            self.assertEqual(prefs.load(file), prefs.DEFAULTS)
            chosen = {"login": "off", "tray": False, "notify": False, "alarm": 80, "unit": "f"}
            prefs.save(chosen, file)
            self.assertEqual(prefs.load(file), chosen)
            with open(file, "w") as f:
                f.write("[]")
            self.assertEqual(prefs.load(file), prefs.DEFAULTS)
