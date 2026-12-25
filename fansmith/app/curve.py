"""A fan curve with draggable points, drawn with Gtk.Snapshot."""

from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk, Pango

from .. import profiles
from .i18n import _

LEFT, RIGHT, TOP, BOTTOM = 46, 14, 14, 26
RADIUS = 7


def _rgba(color, alpha):
    copy = color.copy()
    copy.alpha = alpha
    return copy


class CurveEditor(Gtk.Widget):
    def __init__(self, on_changed):
        super().__init__(hexpand=True, height_request=260)
        self.points = [[40, 40], [80, 100]]
        self.temperature = None
        self.floor = 0
        self.unit = "c"
        self.on_changed = on_changed
        self.dragging = None
        self.set_cursor_from_name("crosshair")
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Fan curve")])

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._begin)
        drag.connect("drag-update", self._update)
        drag.connect("drag-end", self._end)
        self.add_controller(drag)
        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("pressed", self._double_click)
        self.add_controller(click)
        remove = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        remove.connect("pressed", self._remove)
        self.add_controller(remove)

    def set_curve(self, points, floor):
        self.points = [list(p) for p in points]
        self.floor = floor
        self.queue_draw()

    # -- coordinates -------------------------------------------------------------------------

    def _to_screen(self, temp, percent):
        low, high = profiles.EDIT_TEMPS
        width = self.get_width() - LEFT - RIGHT
        height = self.get_height() - TOP - BOTTOM
        temp = max(low, min(high, temp))
        return (LEFT + (temp - low) / (high - low) * width,
                TOP + (1 - percent / 100) * height)

    def _from_screen(self, x, y):
        low, high = profiles.EDIT_TEMPS
        width = max(1, self.get_width() - LEFT - RIGHT)
        height = max(1, self.get_height() - TOP - BOTTOM)
        return (low + (x - LEFT) / width * (high - low),
                max(0, min(100, (1 - (y - TOP) / height) * 100)))

    def _hit(self, x, y):
        for index, point in enumerate(self.points):
            px, py = self._to_screen(*point)
            if (px - x) ** 2 + (py - y) ** 2 <= (RADIUS * 2) ** 2:
                return index
        return None

    # -- input -------------------------------------------------------------------------------

    def _begin(self, _gesture, x, y):
        self.dragging = self._hit(x, y)
        self.start = (x, y)

    def _update(self, _gesture, dx, dy):
        if self.dragging is not None:
            temp, percent = self._from_screen(self.start[0] + dx, self.start[1] + dy)
            profiles.move_point(self.points, self.dragging, temp, percent)
            self.queue_draw()

    def _end(self, *_args):
        if self.dragging is not None:
            self.dragging = None
            self.on_changed()

    def _double_click(self, _gesture, presses, x, y):
        if presses == 2 and self._hit(x, y) is None:
            if profiles.add_point(self.points, *self._from_screen(x, y)) is not None:
                self.queue_draw()
                self.on_changed()

    def _remove(self, _gesture, _presses, x, y):
        index = self._hit(x, y)
        if index is not None and len(self.points) > 2:
            del self.points[index]
            self.queue_draw()
            self.on_changed()

    # -- drawing -----------------------------------------------------------------------------

    def _line(self, snapshot, start, end, color, width=1):
        builder = Gsk.PathBuilder()
        builder.move_to(*start)
        builder.line_to(*end)
        snapshot.append_stroke(builder.to_path(), Gsk.Stroke(width), color)

    def _text(self, snapshot, text, x, y, color):
        layout = self.create_pango_layout(text)
        layout.set_font_description(Pango.FontDescription("9"))
        snapshot.save()
        snapshot.translate(Graphene.Point().init(x, y))
        snapshot.append_layout(layout, color)
        snapshot.restore()

    def do_snapshot(self, snapshot):
        if self.get_width() <= LEFT + RIGHT:
            return
        text = self.get_color()
        accent = Adw.StyleManager.get_default().get_accent_color_rgba() \
            if hasattr(Adw.StyleManager, "get_accent_color_rgba") else Gdk.RGBA()
        if not accent.alpha:
            accent.parse("#3584e4")
        grid = _rgba(text, 0.12)
        low, high = profiles.EDIT_TEMPS
        for percent in range(0, 101, 25):
            y = self._to_screen(low, percent)[1]
            self._line(snapshot, (LEFT, y), (self.get_width() - RIGHT, y), grid)
            self._text(snapshot, f"{percent}%", 4, y - 8, _rgba(text, 0.6))
        for temp in range(low, high + 1, 10):
            x = self._to_screen(temp, 0)[0]
            self._line(snapshot, (x, TOP), (x, self.get_height() - BOTTOM), grid)
            self._text(snapshot, f"{temp * 9 / 5 + 32:.0f}°" if self.unit == "f" else f"{temp}°", x - 9, self.get_height() - BOTTOM + 5,
                       _rgba(text, 0.6))
        if self.floor:
            y = self._to_screen(low, self.floor)[1]
            self._line(snapshot, (LEFT, y), (self.get_width() - RIGHT, y), _rgba(text, 0.45))

        builder = Gsk.PathBuilder()
        builder.move_to(*self._to_screen(low, self.points[0][1]))
        for point in self.points:
            builder.line_to(*self._to_screen(*point))
        builder.line_to(*self._to_screen(high, self.points[-1][1]))
        snapshot.append_stroke(builder.to_path(), Gsk.Stroke(2.5), accent)

        if self.temperature is not None:
            x = self._to_screen(self.temperature, 0)[0]
            self._line(snapshot, (x, TOP), (x, self.get_height() - BOTTOM), _rgba(accent, 0.5), 2)
        for point in self.points:
            dot = Gsk.PathBuilder()
            dot.add_circle(Graphene.Point().init(*self._to_screen(*point)), RADIUS)
            snapshot.append_fill(dot.to_path(), Gsk.FillRule.WINDING, accent)
