"""Top bar icon: the StatusNotifierItem and DBusMenu protocols, without extra libraries.

Ubuntu shows these through its AppIndicator extension, which is on by default.
"""

from gi.repository import Gio, GLib

from .. import APP_ID
from .i18n import _
from .names import profile_name

ITEM_PATH, MENU_PATH = "/StatusNotifierItem", "/MenuBar"
WATCHER = "org.kde.StatusNotifierWatcher"
XML = """
<node>
 <interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
 </interface>
 <interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/>
  <property name="Status" type="s" access="read"/>
  <method name="GetLayout">
   <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
   <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
  </method>
  <method name="GetGroupProperties">
   <arg type="ai" direction="in"/><arg type="as" direction="in"/>
   <arg type="a(ia{sv})" direction="out"/>
  </method>
  <method name="GetProperty">
   <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/>
  </method>
  <method name="Event">
   <arg type="i" direction="in"/><arg type="s" direction="in"/>
   <arg type="v" direction="in"/><arg type="u" direction="in"/>
  </method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
 </interface>
</node>
"""
SEPARATOR, OPEN, QUIT, FIRST_PROFILE = 1, 2, 3, 10


class Tray:
    def __init__(self, connection, client, on_open, on_quit, on_available):
        self.connection = connection
        self.client = client
        self.on_open, self.on_quit = on_open, on_quit
        self.profiles, self.active, self.revision = [], "", 1
        self.available = False
        node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.objects = [
            connection.register_object(path, interface, self._call, self._property, None)
            for path, interface in zip((ITEM_PATH, MENU_PATH), node.interfaces)]

        def appeared(*_args):
            connection.call(WATCHER, "/StatusNotifierWatcher", WATCHER,
                            "RegisterStatusNotifierItem",
                            GLib.Variant("(s)", (connection.get_unique_name(),)), None,
                            Gio.DBusCallFlags.NONE, 5000, None, None)
            self.available = True
            on_available()

        def vanished(*_args):
            self.available = False

        self.watch = Gio.bus_watch_name_on_connection(
            connection, WATCHER, Gio.BusNameWatcherFlags.NONE, appeared, vanished)
        self.source = GLib.timeout_add_seconds(2, self.refresh)
        self.refresh()

    def close(self):
        GLib.source_remove(self.source)
        Gio.bus_unwatch_name(self.watch)
        for registration in self.objects:
            self.connection.unregister_object(registration)

    def refresh(self):
        self.client.call("get_state", {}, self._on_state)
        return True

    def _on_state(self, state, error):
        if error:
            return
        profiles = [(p["id"], profile_name(p)) for p in state["profiles"]]
        if (profiles, state["active"]) != (self.profiles, self.active):
            self.profiles, self.active = profiles, state["active"]
            self.revision += 1
            self.connection.emit_signal(None, MENU_PATH, "com.canonical.dbusmenu",
                                        "LayoutUpdated",
                                        GLib.Variant("(ui)", (self.revision, 0)))

    def _items(self):
        """(id, properties) of every menu entry, in order."""
        items = [(FIRST_PROFILE + i, {
            "label": GLib.Variant("s", name.replace("_", "__")),
            "toggle-type": GLib.Variant("s", "radio"),
            "toggle-state": GLib.Variant("i", int(profile_id == self.active)),
        }) for i, (profile_id, name) in enumerate(self.profiles)]
        items.append((SEPARATOR, {"type": GLib.Variant("s", "separator")}))
        items.append((OPEN, {"label": GLib.Variant("s", _("Open Fansmith"))}))
        items.append((QUIT, {"label": GLib.Variant("s", _("Quit"))}))
        return items

    def _property(self, _connection, _sender, _path, interface, name):
        if interface == "com.canonical.dbusmenu":
            return {"Version": GLib.Variant("u", 3), "Status": GLib.Variant("s", "normal")}[name]
        return {
            "Category": GLib.Variant("s", "Hardware"), "Id": GLib.Variant("s", "fansmith"),
            "Title": GLib.Variant("s", "Fansmith"), "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", APP_ID), "ItemIsMenu": GLib.Variant("b", True),
            "Menu": GLib.Variant("o", MENU_PATH),
        }[name]

    def click(self, item):
        if item == OPEN:
            self.on_open()
        elif item == QUIT:
            self.on_quit()
        elif 0 <= item - FIRST_PROFILE < len(self.profiles):
            self.client.call("set_profile", {"profile_id": self.profiles[item - FIRST_PROFILE][0]},
                             lambda *_args: self.refresh())

    def _call(self, _connection, _sender, _path, _interface, method, parameters, invocation):
        args = parameters.unpack()
        result = None
        if method == "GetLayout":
            children = [GLib.Variant("(ia{sv}av)", (i, p, [])) for i, p in self._items()] \
                if args[0] == 0 else []
            root = (args[0], {"children-display": GLib.Variant("s", "submenu")}, children)
            result = GLib.Variant("(u(ia{sv}av))", (self.revision, root))
        elif method == "GetGroupProperties":
            wanted = set(args[0])
            result = GLib.Variant("(a(ia{sv}))",
                                  ([(i, p) for i, p in self._items() if not wanted or i in wanted],))
        elif method == "GetProperty":
            value = dict(self._items()).get(args[0], {}).get(args[1], GLib.Variant("s", ""))
            result = GLib.Variant("(v)", (value,))
        elif method == "AboutToShow":
            result = GLib.Variant("(b)", (False,))
        elif method == "Event" and args[1] == "clicked":
            self.click(args[0])
        elif method in ("Activate", "SecondaryActivate"):
            self.on_open()
        invocation.return_value(result)
