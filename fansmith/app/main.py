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
from .window import Window  # noqa: E402


def prepare_demo(client):
    """Give the screenshots some enabled, named fans."""
    c = client.controller
    board = "it8688@platform/it87.2624:pwm"
    for channel, role, name in ((1, "cpu", "CPU"), (2, "case", "Front"), (3, "gpu", "GPU")):
        c.config["fans"][f"{board}{channel}"] = {
            "name": name, "role": role, "enabled": True, "allow_stop": False}
    c.config.update(active="balanced", update_mode="download")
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
    flags = Gio.ApplicationFlags.NON_UNIQUE if demo else Gio.ApplicationFlags.DEFAULT_FLAGS
    application = Adw.Application(application_id=APP_ID, flags=flags)
    client = window = None

    def activate(app):
        nonlocal client, window
        window = app.get_active_window()
        if window is None:
            client = DemoClient() if demo else DBusClient()
            if demo:
                prepare_demo(client)
            window = Window(app, client)
            if shots:
                screenshot(window, shots)
        window.present()

    application.connect("activate", activate)
    application.set_accels_for_action("window.close", ["<Control>q", "<Control>w"])
    status = application.run([sys.argv[0]])
    if client:
        client.close()
    if window is not None and window.restart_requested:
        # Same command again; loads the files of a newly installed version.
        os.execv(sys.executable, sys.orig_argv)
    return status


if __name__ == "__main__":
    sys.exit(main())
