"""Entry point: fansmith [--demo] [--screenshot DIR]"""

import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gtk  # noqa: E402

from .. import APP_ID  # noqa: E402
from ..client import DBusClient, DemoClient  # noqa: E402
from . import prefs  # noqa: E402
from .alerts import Notifier  # noqa: E402
from .tray import Tray  # noqa: E402
from .window import Window  # noqa: E402


def prepare_demo(client):
    """Give the screenshots some enabled, named fans."""
    c = client.controller
    board = "it8688@platform/it87.2624:pwm"
    for channel, role, name in ((1, "cpu", "CPU"), (2, "case", "Front"), (3, "gpu", "GPU")):
        c.config["fans"][f"{board}{channel}"] = {
            "name": name, "role": role, "enabled": True, "allow_stop": False}
    c.config.update(active="balanced", update_mode="download")
    c.programs = lambda: set()  # the demo ignores what really runs here
    c.set_rules([{"program": "steam", "profile_id": "performance"}])
    for step in range(600):
        client.fake.animate()
        c.tick()


def screenshot(window, directory):
    """Render every page to a PNG, then quit."""
    pages = ["overview", "fans", "profiles", "settings"]
    paintable = Gtk.WidgetPaintable.new(window.get_content())

    def shoot(index=0, ready=False):
        if index == len(pages):
            window.close()
            return False
        if not ready:
            window.stack.set_visible_child_name(pages[index])
            GLib.timeout_add(1200, shoot, index, True)
            return False
        content = window.get_content()
        width, height = content.get_width(), content.get_height()
        snapshot = Gtk.Snapshot()
        background = Gdk.RGBA()
        background.parse("#222226" if Adw.StyleManager.get_default().get_dark() else "#fafafb")
        snapshot.append_color(background, Graphene.Rect().init(0, 0, width, height))
        paintable.snapshot(snapshot, width, height)
        texture = window.get_native().get_renderer().render_texture(snapshot.to_node(), None)
        texture.save_to_png(os.path.join(directory, f"{pages[index]}.png"))
        GLib.idle_add(shoot, index + 1)
        return False

    os.makedirs(directory, exist_ok=True)
    GLib.timeout_add(1500, shoot)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if os.geteuid() == 0:
        print("Fansmith must not run as root.", file=sys.stderr)
        return 1
    demo = "--demo" in argv
    shots = argv[argv.index("--screenshot") + 1] if "--screenshot" in argv else None
    autostart = "--autostart" in argv
    if autostart and prefs.load()["login"] == "off":
        return 0
    flags = Gio.ApplicationFlags.NON_UNIQUE if demo else Gio.ApplicationFlags.DEFAULT_FLAGS
    application = Adw.Application(application_id=APP_ID, flags=flags)
    client = window = tray = prefs_file = notifier = None

    def show():
        nonlocal window
        if window is None:
            window = Window(application, client, prefs_file)
            window.tray = tray
            if demo:
                window.sysfs = client.fake.root
            if shots:
                screenshot(window, shots)
        window.start_refreshing()
        window.present()

    def start(app):
        nonlocal client, tray, prefs_file, notifier
        client = DemoClient() if demo else DBusClient()
        if demo:
            prefs_file = os.path.join(client.tmp, "prefs.json")
            prepare_demo(client)
        chosen = prefs.load(prefs_file)
        if not demo:
            notifier = Notifier(app, client, prefs_file)
        if chosen["tray"] and not shots and app.get_dbus_connection():
            tray = Tray(app.get_dbus_connection(), client, show, app.quit, lambda: None)
            app.hold()
        if autostart and tray and chosen["login"] == "background":
            def check():
                # No top bar to live in: better visible than running unnoticed.
                if not tray.available:
                    show()
                return False
            GLib.timeout_add_seconds(15, check)
        else:
            show()

    def activate(_app):
        # A second launch shows the window of the running app.
        if client is not None and not first[0]:
            show()
        first[0] = False

    first = [True]
    application.connect("startup", start)
    application.connect("activate", activate)
    application.set_accels_for_action("window.close", ["<Control>w"])
    quit_action = Gio.SimpleAction.new("quit", None)
    quit_action.connect("activate", lambda *_args: application.quit())
    application.add_action(quit_action)
    application.set_accels_for_action("app.quit", ["<Control>q"])
    status = application.run([sys.argv[0]])
    if notifier:
        notifier.close()
    if tray:
        tray.close()
    if client:
        client.close()
    if window is not None and window.restart_requested:
        # Same command again; loads the files of a newly installed version.
        os.execv(sys.executable, [a for a in sys.orig_argv if a != "--autostart"])
    return status


if __name__ == "__main__":
    sys.exit(main())
