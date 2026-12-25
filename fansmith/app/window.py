"""The main window: overview, fans, profiles and settings."""

from gi.repository import Adw, Gio, GLib, Gtk

from .. import URL, __version__, profiles
from . import prefs
from .curve import CurveEditor
from .i18n import _
from .names import profile_name, with_entries

MODES = ("auto", "download", "off")
KINDS = ("curve", "percent", "rpm")


def kind_name(kind):
    return {"curve": _("Curve"), "percent": _("Fixed percentage"),
            "rpm": _("Target speed (rpm)")}[kind]


def kind_of(curve):
    return next((k for k in ("percent", "rpm") if k in curve), "curve")


def number_row(title, low, high, step, value):
    row = Adw.SpinRow.new_with_range(low, high, step)
    row.set_title(title)
    row.set_value(value)
    return row


def role_name(role):
    return {"unknown": _("Not set (at least 50 %)"), "cpu": _("CPU cooler"),
            "pump": _("Pump"), "gpu": _("Graphics card cooling"), "case": _("Case fan")}[role]


def mode_name(mode):
    return {"auto": _("Install automatically"), "download": _("Download only"),
            "off": _("Do not download")}[mode]


def error_text(code):
    return {
        "no_service": _("The Fansmith service is not running."),
        "not_authorised": _("Permission was not given."),
        "too_hot": _("The computer is too warm to test a fan now. Let it cool down first."),
        "test_running": _("Another test is still running."),
        "invalid_import": _("This is not a valid Fansmith profile."),
        "invalid_name": _("Use a name of 1 to 60 characters."),
        "invalid_curve": _("This curve is not valid."),
        "hardware_error": _("The hardware refused the request."),
    }.get(code, _("Something went wrong ({code}).").format(code=code))


def reason_text(reason):
    return {
        "laptop": _("Laptop: its own controller runs the fans."),
        "no_mode_switch": _("The driver cannot hand this fan back, so it is read only."),
        "unsupported_driver": _("This driver is not supported yet: read only."),
        "gpu_firmware_curve": _("Newer AMD cards are not supported yet: read only."),
        "no_cpu_sensor": _("No CPU temperature found, so fans cannot be controlled safely."),
    }.get(reason, reason)


def warning_text(warning):
    return {
        "no_board_fans": _("No motherboard fans found. A driver may be missing."),
        "laptop": _("This is a laptop: readings only."),
        "no_cpu_sensor": _("No CPU temperature found: readings only."),
        "config_reset": _("The settings file was damaged. Default settings are in use."),
        "restore_failed": _("A fan could not be restored and runs at full speed. Restart the PC."),
    }.get(warning)


def fan_name(fan):
    if fan["name"]:
        return fan["name"]
    if fan["chip"] in ("amdgpu", "radeon", "nouveau"):
        return _("Graphics card fan")
    return _("Fan {number}").format(number=fan["channel"])


def sensor_name(sensor):
    kind = {"cpu": _("CPU"), "gpu": _("Graphics card"), "drive": _("Drive"),
            "board": _("Motherboard")}[sensor["kind"]]
    return f"{kind} · {sensor['label']}"


def reading(fan):
    parts = []
    if fan["rpm"] is not None:
        parts.append(f"{fan['rpm']} rpm")
    if fan["percent"] is not None:
        parts.append(f"{fan['percent']} %")
    return " · ".join(parts) or _("no reading")


def icon_button(icon, tooltip, callback, *args):
    button = Gtk.Button(icon_name=icon, tooltip_text=tooltip, valign=Gtk.Align.CENTER)
    button.add_css_class("flat")
    button.connect("clicked", lambda _b: callback(*args))
    return button


class Window(Adw.ApplicationWindow):
    def __init__(self, application, client, prefs_file=None):
        super().__init__(application=application, title="Fansmith",
                         default_width=820, default_height=760)
        self.client = client
        self.prefs_file = prefs_file
        self.tray = None
        self.state = None
        self.shape = None
        self.selected_fan = None
        self.edited_profile = None
        self.dirty = False
        self.filling = False
        self.test_dialog = None
        self.asked_updates = False
        self.live = []  # callbacks that refresh readings without rebuilding widgets

        self.stack = Adw.ViewStack()
        self.pages = {}
        for name, title, icon in (
                ("overview", _("Overview"), "speedometer-symbolic"),
                ("fans", _("Fans"), "weather-windy-symbolic"),
                ("profiles", _("Profiles"), "view-list-symbolic"),
                ("settings", _("Settings"), "emblem-system-symbolic")):
            box = Adw.Bin()
            self.pages[name] = box
            self.stack.add_titled_with_icon(box, name, title, icon)
        header = Adw.HeaderBar(title_widget=Adw.ViewSwitcher(stack=self.stack,
                                                             policy=Adw.ViewSwitcherPolicy.WIDE))
        self.banner = Adw.Banner()
        self.banner.connect("button-clicked", lambda _b: self.restart())
        self.restart_requested = False
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.add_top_bar(self.banner)
        view.set_content(self.stack)
        self.toasts = Adw.ToastOverlay(child=view)
        self.set_content(self.toasts)

        self.source = None
        self.connect("close-request", self._closing)
        for index, profile_id in enumerate(profiles.BUILTIN, 1):
            action = Gio.SimpleAction.new(f"profile{index}", None)
            action.connect("activate", lambda _a, _p, i=profile_id:
                           self.call("set_profile", profile_id=i))
            self.add_action(action)
            application.set_accels_for_action(f"win.profile{index}", [f"<Control>{index}"])
        self.start_refreshing()

    def start_refreshing(self):
        if self.source is None:
            self.source = GLib.timeout_add_seconds(1, self.refresh)
            self.refresh()

    def quit(self):
        self.get_application().quit()

    def restart(self):
        """Close and start the app again, e.g. to load a new version."""
        self.restart_requested = True
        self.quit()

    def _closing(self, *_args):
        if self.source is not None:
            GLib.source_remove(self.source)
            self.source = None
        if self.tray and self.tray.available:
            self.set_visible(False)  # stays in the top bar
            return True
        self.quit()
        return False

    # -- talking to the service --------------------------------------------------------------

    def call(self, method, done=None, **args):
        if method == "set_profile":
            self.dirty = False  # unsaved edits belong to the profile being left
        def finished(result, error):
            if error:
                self.toast(error_text(error))
            elif done:
                done(result)
            if method != "get_state":
                self.shape = None
                self.refresh()
        self.client.call(method, args, finished)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text))

    def refresh(self):
        self.client.call("get_state", {}, self._on_state)
        return True

    def _on_state(self, state, error):
        if error:
            self.banner.set_title(error_text(error))
            self.banner.set_revealed(True)
            return
        self.state = state
        texts = [t for t in map(warning_text, state["warnings"]) if t]
        if state["emergency"] == "temperature":
            texts.insert(0, _("Too hot: fans are at full speed."))
        elif state["emergency"] == "sensor":
            texts.insert(0, _("CPU sensor failed: fans are at full speed."))
        stalled = [fan_name(f) for f in state["fans"] if f["stalled"] or f["faulted"]]
        if stalled:
            texts.insert(0, _("Check this fan: {names}").format(names=", ".join(stalled)))
        updated = state["version"] != __version__
        if updated:
            texts.insert(0, _("Fansmith was updated. Restart the app."))
        self.banner.set_button_label(_("Restart") if updated else "")
        self.banner.set_title(" ".join(texts))
        self.banner.set_revealed(bool(texts))

        shape = repr((state["active"], state["profiles"], state["update_mode"], state["update"],
                      state["critical"],
                      [(f["id"], f["name"], f["role"], f["enabled"], f["allow_stop"],
                        f["controllable"], f["curve"]) for f in state["fans"]],
                      [s["id"] for s in state["sensors"]]))
        if shape != self.shape and not self.dirty:
            self.shape = shape
            self.rebuild()
        for update in self.live:
            update(state)
        self._update_test_dialog()
        if not state["update_mode"] and not self.asked_updates:
            self.asked_updates = True
            self.ask_update_mode()

    def rebuild(self):
        self.live = []
        self.filling = True
        for name, build in (("overview", self._overview), ("fans", self._fans),
                            ("profiles", self._profiles), ("settings", self._settings)):
            old = self.pages[name].get_child()
            position = self._scroll_of(old)
            page = build()
            self.pages[name].set_child(page)
            if position:
                GLib.idle_add(self._restore_scroll, page, position)
        self.filling = False

    def _scroll_of(self, widget):
        scrolled = self._find_scrolled(widget)
        return scrolled.get_vadjustment().get_value() if scrolled else 0

    def _restore_scroll(self, page, position):
        scrolled = self._find_scrolled(page)
        if scrolled:
            scrolled.get_vadjustment().set_value(position)

    def _find_scrolled(self, widget):
        if widget is None or isinstance(widget, Gtk.ScrolledWindow):
            return widget
        child = widget.get_first_child()
        while child:
            found = self._find_scrolled(child)
            if found:
                return found
            child = child.get_next_sibling()
        return None

    def _combo(self, title, labels, selected, on_selected):
        row = Adw.ComboRow(title=title, model=Gtk.StringList.new(labels))
        row.set_selected(selected)
        row.connect("notify::selected",
                    lambda r, _p: None if self.filling else on_selected(r.get_selected()))
        return row

    # -- overview ----------------------------------------------------------------------------

    def _overview(self):
        state = self.state
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup()
        items = state["profiles"]
        ids = [p["id"] for p in items]
        group.add(self._combo(_("Active profile"), [profile_name(p) for p in items],
                              ids.index(state["active"]),
                              lambda i: self.call("set_profile", profile_id=ids[i])))
        if any(f["controllable"] and f["enabled"] for f in state["fans"]):
            group.add(self._all_fans_row())
        page.add(group)

        fans = Adw.PreferencesGroup(title=_("Fans"))
        for fan in state["fans"]:
            row = Adw.ActionRow(title=fan_name(fan))
            row.set_use_markup(False)
            row.set_subtitle(role_name(fan["role"]) if fan["enabled"] else
                             reason_text(fan["reason"]) if not fan["controllable"] else
                             _("Not controlled by Fansmith"))
            value = Gtk.Label()
            value.add_css_class("numeric")
            row.add_suffix(value)
            fans.add(row)
            self.live.append(self._value_updater(value, "fans", fan["id"], reading))
        page.add(fans)

        temps = Adw.PreferencesGroup(title=_("Temperatures"))
        for sensor in state["sensors"]:
            if sensor["temp"] is None:
                continue
            row = Adw.ActionRow(title=sensor_name(sensor))
            row.set_use_markup(False)
            value = Gtk.Label()
            value.add_css_class("numeric")
            row.add_suffix(value)
            temps.add(row)
            self.live.append(self._value_updater(
                value, "sensors", sensor["id"],
                lambda s: "–" if s["temp"] is None else f"{s['temp']:.0f} °C"))
        page.add(temps)
        return page

    def _all_fans_row(self):
        """One fixed speed for every controlled fan at once."""
        expander = Adw.ExpanderRow(title=_("Set all fans at once"),
                                   subtitle=_("Ignores temperature until the safety limit"))
        kinds = ["percent", "rpm"]
        choice = Adw.ComboRow(title=_("How"),
                              model=Gtk.StringList.new([kind_name(k) for k in kinds]))
        percent = number_row(_("Percentage"), 0, 100, 5, 60)
        rpm = number_row(_("Speed (rpm)"), *profiles.RPM_RANGE, 50, 1000)
        rpm.set_visible(False)

        def switched(row, _spec):
            percent.set_visible(row.get_selected() == 0)
            rpm.set_visible(row.get_selected() == 1)

        choice.connect("notify::selected", switched)
        apply = Gtk.Button(label=_("Apply to all"), valign=Gtk.Align.CENTER)
        apply.add_css_class("suggested-action")
        apply.connect("clicked", lambda _b: self.set_all(
            kinds[choice.get_selected()],
            int((percent if choice.get_selected() == 0 else rpm).get_value())))
        row = Adw.ActionRow(title=_("Each fan keeps its own lowest speed"))
        row.add_suffix(apply)
        for child in (choice, percent, rpm, row):
            expander.add_row(child)
        return expander

    def set_all(self, kind, value):
        fans = [f for f in self.state["fans"] if f["controllable"] and f["enabled"]
                and (kind != "rpm" or f["rpm"] is not None)]
        self.save_entries({f["id"]: {kind: value} for f in fans}, _("Speed set"))

    def _value_updater(self, label, key, item_id, render):
        def update(state):
            for item in state[key]:
                if item["id"] == item_id:
                    label.set_label(render(item))
        return update

    # -- fans --------------------------------------------------------------------------------

    def _fans(self):
        state = self.state
        page = Adw.PreferencesPage()
        fans = state["fans"]
        if not fans:
            group = Adw.PreferencesGroup(description=_("No fans were found on this computer."))
            page.add(group)
            return page
        ids = [f["id"] for f in fans]
        if self.selected_fan not in ids:
            self.selected_fan = ids[0]
        fan = fans[ids.index(self.selected_fan)]

        choose = Adw.PreferencesGroup()

        def select(index):
            self.selected_fan, self.dirty, self.shape = ids[index], False, None
            self.refresh()

        choose.add(self._combo(_("Fan"), [fan_name(f) for f in fans], ids.index(fan["id"]), select))
        live = Adw.ActionRow(title=_("Now"))
        value = Gtk.Label()
        live.add_suffix(value)
        choose.add(live)
        self.live.append(self._value_updater(value, "fans", fan["id"], reading))
        page.add(choose)

        if not fan["controllable"]:
            page.add(Adw.PreferencesGroup(description=reason_text(fan["reason"])))
            return page

        settings = Adw.PreferencesGroup()
        name = Adw.EntryRow(title=_("Name"), show_apply_button=True, text=fan["name"])
        name.connect("apply", lambda r: self.call("set_fan_name", fan_id=fan["id"],
                                                  name=r.get_text()))
        settings.add(name)
        if fan["enabled"]:
            roles = list(profiles.ROLES)
            settings.add(self._combo(
                _("What does it cool?"), [role_name(r) for r in roles], roles.index(fan["role"]),
                lambda i: self.call("set_fan_role", fan_id=fan["id"], role=roles[i],
                                    allow_stop=fan["allow_stop"])))
            if fan["role"] == "case":
                stop = Adw.SwitchRow(title=_("May stop when cool"), active=fan["allow_stop"])
                stop.connect("notify::active", lambda r, _p: self.call(
                    "set_fan_role", fan_id=fan["id"], role="case", allow_stop=r.get_active()))
                settings.add(stop)
            row = Adw.ActionRow(title=_("Fansmith controls this fan"))
            off = Gtk.Button(label=_("Stop controlling"), valign=Gtk.Align.CENTER)
            off.connect("clicked", lambda _b: self.call("disable_fan", fan_id=fan["id"]))
            row.add_suffix(off)
        else:
            row = Adw.ActionRow(
                title=_("Not controlled by Fansmith"),
                subtitle=_("Test it to let Fansmith control it again."))
        test = Gtk.Button(label=_("Test fan"), valign=Gtk.Align.CENTER)
        if not fan["enabled"]:
            test.add_css_class("suggested-action")
        test.connect("clicked", lambda _b: self.start_test(fan["id"]))
        row.add_suffix(test)
        settings.add(row)
        page.add(settings)

        if fan["enabled"]:
            page.add(self._curve_group(fan))
        return page

    def _curve_group(self, fan):
        state = self.state
        group = Adw.PreferencesGroup(title=_("Speed"))
        curve = fan["curve"]
        if curve is None:
            group.set_description(_("The BIOS controls the fans. Pick another profile to edit."))
            return group
        kinds = [k for k in KINDS if k != "rpm" or fan["rpm"] is not None]
        kind = kind_of(curve)
        if kind not in kinds:
            kinds.append(kind)
        chosen = list(curve.get("sensors", []))

        def changed():
            self.dirty = True
            save.set_sensitive(True)

        choice = Adw.ComboRow(title=_("How"),
                              model=Gtk.StringList.new([kind_name(k) for k in kinds]))
        choice.set_selected(kinds.index(kind))
        group.add(choice)
        percent = number_row(_("Percentage"), fan["floor"], 100, 5,
                             curve.get("percent", max(fan["floor"], 60)))
        rpm = number_row(_("Speed (rpm)"), *profiles.RPM_RANGE, 50,
                         curve.get("rpm", fan["rpm"] or 1000))
        for row in (percent, rpm):
            row.connect("notify::value", lambda *_a: changed())
            group.add(row)

        editor = CurveEditor(changed)
        editor.set_curve(curve.get("points") or profiles.builtin_points("balanced", fan["role"]),
                         fan["floor"])
        curve_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12)
        help_text = Gtk.Label(
            label=_("Drag points. Double-click adds one, right-click removes one. "
                    "The thin line is the lowest allowed speed."), wrap=True, xalign=0)
        help_text.add_css_class("dim-label")
        curve_box.append(help_text)
        curve_box.append(editor)

        def follow(latest):
            temps = [s["temp"] for s in latest["sensors"]
                     if s["id"] in chosen and s["temp"] is not None]
            editor.temperature = max(temps) if temps else None
            editor.queue_draw()
        self.live.append(follow)

        sensors = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        sensors.add_css_class("boxed-list")
        expander = Adw.ExpanderRow(title=_("Temperature sensors"),
                                   subtitle=_("The warmest one counts"))
        sensors.append(expander)
        for sensor in state["sensors"]:
            if sensor["temp"] is None and sensor["id"] not in chosen:
                continue
            row = Adw.ActionRow(title=sensor_name(sensor))
            row.set_use_markup(False)
            check = Gtk.CheckButton(active=sensor["id"] in chosen, valign=Gtk.Align.CENTER)

            def toggled(button, sensor_id=sensor["id"]):
                if button.get_active():
                    chosen.append(sensor_id)
                elif sensor_id in chosen:
                    chosen.remove(sensor_id)
                changed()

            check.connect("toggled", toggled)
            row.add_prefix(check)
            row.set_activatable_widget(check)
            expander.add_row(row)
        curve_box.append(sensors)
        group.add(curve_box)

        def show_kind():
            selected = kinds[choice.get_selected()]
            percent.set_visible(selected == "percent")
            rpm.set_visible(selected == "rpm")
            curve_box.set_visible(selected == "curve")

        def switched(*_args):
            show_kind()
            changed()

        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.END, margin_top=12)
        undo = Gtk.Button(label=_("Undo"))
        save = Gtk.Button(label=_("Save"), sensitive=False)
        save.add_css_class("suggested-action")
        choice.connect("notify::selected", switched)
        show_kind()

        def revert(_button):
            self.dirty, self.shape = False, None
            self.refresh()

        def store(_button):
            selected = kinds[choice.get_selected()]
            if selected == "curve":
                entry = {"sensors": chosen[:8], "points": editor.points}
            else:
                row = percent if selected == "percent" else rpm
                entry = {selected: int(row.get_value())}
            self.save_entries({fan["id"]: entry}, _("Saved"))

        undo.connect("clicked", revert)
        save.connect("clicked", store)
        buttons.append(undo)
        buttons.append(save)
        group.add(buttons)
        return group

    def save_entries(self, entries, message):
        data = with_entries(self.state, entries)

        def saved(profile_id):
            self.dirty = False
            self.call("set_profile", profile_id=profile_id or data["id"])
            self.toast(message)

        self.call("save_profile", saved, data=data)

    # -- testing a fan -----------------------------------------------------------------------

    def start_test(self, fan_id):
        self.call("start_test", lambda _r: self._open_test_dialog(fan_id), fan_id=fan_id)

    def _open_test_dialog(self, fan_id):
        fan = next(f for f in self.state["fans"] if f["id"] == fan_id)
        dialog = Adw.AlertDialog(heading=_("Testing {name}").format(name=fan_name(fan)))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        status = Gtk.Label(wrap=True)
        box.append(status)
        form = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, visible=False)
        form.add_css_class("boxed-list")
        name = Adw.EntryRow(title=_("Name"), text=fan["name"])
        roles = list(profiles.ROLES)
        role = Adw.ComboRow(title=_("What does it cool?"),
                            model=Gtk.StringList.new([role_name(r) for r in roles]))
        role.set_selected(roles.index(fan["role"]))
        form.append(name)
        form.append(role)
        box.append(form)
        dialog.set_extra_child(box)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("no", _("Nothing changed"))
        dialog.add_response("yes", _("It responded"))
        dialog.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_response_enabled("yes", False)
        dialog.set_response_enabled("no", False)
        dialog.set_close_response("cancel")

        def respond(_dialog, response):
            self.test_dialog = None
            if response == "cancel":
                self.call("cancel_test")
                return
            self.call("confirm_test", fan_id=fan_id, responded=response == "yes",
                      role=roles[role.get_selected()], name=name.get_text(), allow_stop=False)

        dialog.connect("response", respond)
        self.test_dialog = (dialog, status, form, fan_id)
        dialog.present(self)

    def _update_test_dialog(self):
        if not self.test_dialog:
            return
        dialog, status, form, fan_id = self.test_dialog
        test = self.state["test"]
        if not test or test["fan"] != fan_id:
            status.set_label(_("The test was stopped for safety. Try again when cooler."))
            return
        fan = next((f for f in self.state["fans"] if f["id"] == fan_id), None)
        rpm = fan and fan["rpm"]
        if test["phase"] == "high":
            text = _("The other fans stop for a moment. Full speed: watch and listen.")
        elif test["phase"] == "low":
            text = _("Now slower.")
        else:
            text = _("Done. Did the fan you expect get faster and then slower?")
            if test["rpm_high"] is not None and test["rpm_low"] is not None:
                text += f"\n{test['rpm_high']} → {test['rpm_low']} rpm"
                rpm = None
            form.set_visible(True)
            dialog.set_response_enabled("yes", True)
            dialog.set_response_enabled("no", True)
        status.set_label(text if rpm is None else f"{text}\n{rpm} rpm")

    # -- profiles ----------------------------------------------------------------------------

    def _profiles(self):
        state = self.state
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title=_("Profiles"))
        first = None
        for profile in state["profiles"]:
            row = Adw.ActionRow(title=profile_name(profile))
            row.set_use_markup(False)
            radio = Gtk.CheckButton(valign=Gtk.Align.CENTER, group=first)
            first = first or radio
            radio.set_active(profile["id"] == state["active"])
            radio.connect("toggled", lambda b, i=profile["id"]:
                          b.get_active() and not self.filling
                          and self.call("set_profile", profile_id=i))
            row.add_prefix(radio)
            row.set_activatable_widget(radio)
            if profile["id"] != "auto":
                row.add_suffix(icon_button("edit-copy-symbolic", _("Duplicate"),
                                           self.duplicate, profile))
            if not profile["builtin"]:
                row.add_suffix(icon_button("document-edit-symbolic", _("Rename"),
                                           self.rename, profile))
                row.add_suffix(icon_button("document-save-symbolic", _("Export"),
                                           self.export, profile))
                row.add_suffix(icon_button("user-trash-symbolic", _("Delete"),
                                           self.delete, profile))
            group.add(row)
        page.add(group)

        actions = Adw.PreferencesGroup()
        box = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        new = Gtk.Button(label=_("New profile"))
        new.connect("clicked", lambda _b: self.ask_name(
            _("New profile"), "", lambda text: self.call(
                "save_profile", data={"name": text, "base": "balanced", "fans": {}})))
        imports = Gtk.Button(label=_("Import…"))
        imports.connect("clicked", lambda _b: self.import_file())
        box.append(new)
        box.append(imports)
        actions.add(box)
        page.add(actions)
        return page

    def ask_name(self, heading, current, done):
        dialog = Adw.AlertDialog(heading=heading)
        entry = Gtk.Entry(text=current, max_length=60, activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("ok", _("Save"))
        dialog.set_default_response("ok")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.connect("response", lambda _d, r: done(entry.get_text()) if r == "ok" else None)
        dialog.present(self)

    def duplicate(self, profile):
        data = {"name": _("{name} (copy)").format(name=profile_name(profile))[:60],
                "base": profile["id"] if profile["builtin"] else profile["base"],
                "fans": {} if profile["builtin"] else profile["fans"]}
        self.call("save_profile", data=data)

    def rename(self, profile):
        data = {key: profile[key] for key in ("id", "base", "fans")}
        self.ask_name(_("Rename profile"), profile["name"],
                      lambda text: self.call("save_profile", data={**data, "name": text}))

    def delete(self, profile):
        dialog = Adw.AlertDialog(heading=_("Delete profile?"), body=profile["name"])
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("delete", _("Delete"))
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _d, r: self.call(
            "delete_profile", profile_id=profile["id"]) if r == "delete" else None)
        dialog.present(self)

    def export(self, profile):
        def write(text):
            chooser = Gtk.FileDialog(initial_name=profile["name"].replace("/", "-") + ".json")

            def chosen(source, result):
                try:
                    target = source.save_finish(result)
                    target.replace_contents(text.encode(), None, False,
                                            Gio.FileCreateFlags.NONE, None)
                    self.toast(_("Profile exported"))
                except GLib.Error as error:
                    if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                        self.toast(error.message)

            chooser.save(self, None, chosen)

        self.call("export_profile", write, profile_id=profile["id"])

    def import_file(self):
        chooser = Gtk.FileDialog()

        def chosen(source, result):
            try:
                stream = source.open_finish(result).read(None)
                data = stream.read_bytes(profiles.MAX_IMPORT + 1, None).get_data()
                stream.close(None)
                # Only the contents go to the service, never the path.
                self.call("import_profile", text=data.decode("utf-8"))
            except UnicodeDecodeError:
                self.toast(error_text("invalid_import"))
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.toast(error.message)

        chooser.open(self, None, chosen)

    # -- settings ----------------------------------------------------------------------------

    def _settings(self):
        state = self.state
        page = Adw.PreferencesPage()

        updates = Adw.PreferencesGroup(title=_("Updates"))
        current = state["update_mode"] or "off"
        updates.add(self._combo(_("When there is a new version"), [mode_name(m) for m in MODES],
                                MODES.index(current),
                                lambda i: self.call("set_update_mode", mode=MODES[i])))
        info = state["update"]
        row = Adw.ActionRow(title=_("Installed version"), subtitle=state["version"])
        if info.get("available"):
            row.set_subtitle(_("{current} · {new} is available").format(
                current=state["version"], new=info["available"]))
            install = Gtk.Button(label=_("Install"), valign=Gtk.Align.CENTER)
            install.add_css_class("suggested-action")
            install.connect("clicked", lambda _b: self.call("install_update"))
            row.add_suffix(install)
        elif info.get("error"):
            row.set_subtitle(_("{current} · checking for updates failed").format(
                current=state["version"]))
        check = Gtk.Button(label=_("Check now"), valign=Gtk.Align.CENTER)
        check.connect("clicked", lambda _b: self.call("check_updates"))
        row.add_suffix(check)
        updates.add(row)
        page.add(updates)

        safety = Adw.PreferencesGroup(
            title=_("Safety"), description=_("Above these temperatures all fans run at full speed."))
        rows = {}
        for key, title, high in (("cpu", _("CPU limit (°C)"), 95),
                                 ("gpu", _("Graphics card limit (°C)"), 100)):
            rows[key] = Adw.SpinRow.new_with_range(60, high, 1)
            rows[key].set_title(title)
            rows[key].set_value(state["critical"][key])
            safety.add(rows[key])
        apply = Gtk.Button(label=_("Apply limits"), halign=Gtk.Align.END, margin_top=12)
        apply.connect("clicked", lambda _b: self.call(
            "set_critical", cpu=int(rows["cpu"].get_value()), gpu=int(rows["gpu"].get_value())))
        safety.add(apply)
        page.add(safety)

        application = Adw.PreferencesGroup(
            title=_("App"), description=_("The fans stay controlled when the app is closed."))
        row = Adw.ActionRow(title=_("This window"))
        restart = Gtk.Button(label=_("Restart"), valign=Gtk.Align.CENTER)
        restart.connect("clicked", lambda _b: self.restart())
        leave = Gtk.Button(label=_("Quit"), valign=Gtk.Align.CENTER)
        leave.connect("clicked", lambda _b: self.quit())
        row.add_suffix(restart)
        row.add_suffix(leave)
        application.add(row)
        current = prefs.load(self.prefs_file)

        def change(key, value):
            prefs.save({**prefs.load(self.prefs_file), key: value}, self.prefs_file)

        application.add(self._combo(
            _("At login"), [_("Start in the background"), _("Open the window"), _("Do not start")],
            prefs.LOGIN.index(current["login"]), lambda i: change("login", prefs.LOGIN[i])))
        icon = Adw.SwitchRow(title=_("Icon in the top bar"),
                             subtitle=_("Applies after a restart of the app"),
                             active=current["tray"])
        icon.connect("notify::active", lambda r, _p: change("tray", r.get_active()))
        application.add(icon)
        application.add(Adw.ActionRow(
            title=_("Keyboard shortcuts"),
            subtitle=_("Ctrl+1 to Ctrl+6 pick a profile, Ctrl+Q quits")))
        page.add(application)

        about = Adw.PreferencesGroup(title=_("Help"))
        row = Adw.ActionRow(title=_("Documentation and bug reports"), subtitle=URL,
                            activatable=True)
        row.connect("activated", lambda _r: Gtk.UriLauncher(uri=URL).launch(self, None, None))
        about.add(row)
        page.add(about)
        return page

    def ask_update_mode(self):
        dialog = Adw.AlertDialog(
            heading=_("Updates"),
            body=_("What should Fansmith do when there is a new version? "
                   "You can change this later."))
        for mode in reversed(MODES):
            dialog.add_response(mode, mode_name(mode))
        dialog.set_response_appearance("auto", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("off")
        dialog.set_prefer_wide_layout(False) if hasattr(dialog, "set_prefer_wide_layout") else None
        dialog.connect("response", lambda _d, r: self.call("set_update_mode", mode=r))
        dialog.present(self)
