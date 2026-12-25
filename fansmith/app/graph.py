"""CPU and graphics card temperature over the last minutes."""

from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk, Pango

from .i18n import _
from .names import degrees

LEFT, LOW, HIGH = 46, 20, 100
SECONDS = 600


class Graph(Gtk.Widget):
    def __init__(self):
        super().__init__(hexpand=True, height_request=170)
        self.history = {"cpu": [], "gpu": []}
        self.unit = "c"
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Temperature history")])

    def set_history(self, history, unit):
        self.history, self.unit = history, unit
        self.queue_draw()

    def _text(self, snapshot, text, x, y, color):
        layout = self.create_pango_layout(text)
        layout.set_font_description(Pango.FontDescription("9"))
        snapshot.save()
        snapshot.translate(Graphene.Point().init(x, y))
        snapshot.append_layout(layout, color)
        snapshot.restore()

    def do_snapshot(self, snapshot):
        width, height = self.get_width() - LEFT, self.get_height() - 24
        if width <= 0:
            return
        faint = self.get_color().copy()
        faint.alpha = 0.15
        muted = self.get_color().copy()
        muted.alpha = 0.6

        def y_of(temp):
            return 8 + (1 - (max(LOW, min(HIGH, temp)) - LOW) / (HIGH - LOW)) * (height - 8)

        def stroke(points, color, thickness):
            builder = Gsk.PathBuilder()
            builder.move_to(*points[0])
            for point in points[1:]:
                builder.line_to(*point)
            snapshot.append_stroke(builder.to_path(), Gsk.Stroke(thickness), color)

        for temp in (40, 60, 80, 100):
            stroke([(LEFT, y_of(temp)), (LEFT + width, y_of(temp))], faint, 1)
            self._text(snapshot, degrees(temp, self.unit), 0, y_of(temp) - 8, muted)
        cpu, gpu = Gdk.RGBA(), Gdk.RGBA()
        cpu.parse("#3584e4")
        gpu.parse("#e66100" if Adw.StyleManager.get_default().get_dark() else "#c64600")
        for index, (key, color, label) in enumerate(
                (("cpu", cpu, _("CPU")), ("gpu", gpu, _("Graphics card")))):
            values = self.history[key][-SECONDS:]
            points = [(LEFT + width - (len(values) - 1 - i) * width / (SECONDS - 1), y_of(v))
                      for i, v in enumerate(values) if v is not None]
            if len(points) > 1:
                stroke(points, color, 2)
            self._text(snapshot, label, LEFT + index * 90, height + 6, color)
