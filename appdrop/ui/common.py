"""Widgets and helpers shared by AppDrop pages."""

import time

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from appdrop.services.manager import ERROR, INFO, OK, WARNING
from appdrop.services.units import format_size

CHECK_ICONS = {
    OK: "emblem-ok-symbolic",
    WARNING: "dialog-warning-symbolic",
    ERROR: "dialog-error-symbolic",
    INFO: "dialog-information-symbolic",
}
CHECK_LABELS = {OK: "Passed", WARNING: "Warning", ERROR: "Blocked", INFO: "Note"}
FORMAT_ICONS = {
    "AppImage": "application-x-executable",
    "DEB": "application-x-deb",
    "Desktop": "application-x-executable",
}


def texture_from_bytes(data):
    if not data:
        return None
    try:
        return Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
    except GLib.Error:
        return None


def app_image(size, texture=None, gicon=None, fallback="application-x-executable"):
    """An app icon that degrades to a themed fallback when the package has none."""
    image = Gtk.Image(pixel_size=size)
    if texture is not None:
        image.set_from_paintable(texture)
    elif gicon is not None:
        image.set_from_gicon(gicon)
    else:
        image.set_from_icon_name(fallback)
    if size >= 48:
        image.add_css_class("icon-dropshadow")
    return image


def icon_for_app(app, launcher_icons):
    """Resolve a GIcon for an inventory row."""
    if app.get("icon"):
        file = Gio.File.new_for_path(app["icon"])
        if file.query_exists(None):
            return Gio.FileIcon.new(file)
    for key in ("desktop", "icon_desktop"):
        icon = launcher_icons.get(app.get(key))
        if icon is not None:
            return icon
    return Gio.ThemedIcon.new_with_default_fallbacks(FORMAT_ICONS.get(app["format"], "application-x-executable"))


def plain_row(title, subtitle="", kind=None, **props):
    """Create a row whose title and subtitle are shown literally, never parsed as markup.

    Construct properties are applied in no guaranteed order, so text is set only after
    use-markup is off; otherwise names like "R&D <team@example.com>" render incorrectly.
    """
    row = (kind or Adw.ActionRow)(use_markup=False, **props)
    row.set_title(title)
    if subtitle:
        row.set_subtitle(subtitle)
    return row


def check_row(check):
    row = plain_row(check.title, check.detail, subtitle_selectable=True)
    row.add_css_class(f"check-{check.state}")
    icon = Gtk.Image(icon_name=CHECK_ICONS[check.state], valign=Gtk.Align.CENTER)
    icon.add_css_class("check-icon")
    icon.update_property([Gtk.AccessibleProperty.LABEL], [CHECK_LABELS[check.state]])
    row.add_prefix(icon)
    return row


def info_row(title, value):
    """A label/value property row; long values such as paths wrap instead of squeezing."""
    row = plain_row(title, value or "Unknown", subtitle_selectable=True)
    row.add_css_class("property")
    return row


def paintable_for_gicon(widget, gicon, size):
    """Load an icon now, so it still renders after its file is removed."""
    if isinstance(gicon, Gio.FileIcon):
        try:
            return Gdk.Texture.new_from_file(gicon.get_file())
        except GLib.Error:
            gicon = Gio.ThemedIcon.new("application-x-executable")
    theme = Gtk.IconTheme.get_for_display(widget.get_display())
    return theme.lookup_by_gicon(gicon, size, widget.get_scale_factor(), Gtk.TextDirection.NONE, 0)


def pill_button(label, style=None, icon=None):
    button = Gtk.Button(use_underline=True)
    if icon:
        content = Adw.ButtonContent(label=label, icon_name=icon, use_underline=True)
        button.set_child(content)
    else:
        button.set_label(label)
    button.add_css_class("pill")
    if style:
        button.add_css_class(style)
    return button


def clear_box(box):
    child = box.get_first_child()
    while child is not None:
        following = child.get_next_sibling()
        box.remove(child)
        child = following


def clear_listbox(listbox):
    listbox.remove_all()


class StorageBar(Gtk.DrawingArea):
    """Volume usage bar: used now, what this install adds, and what stays free."""

    def __init__(self):
        super().__init__(content_height=10, hexpand=True)
        self.add_css_class("storage-bar")
        self.capacity = self.used = self.adding = 0
        self.set_draw_func(self._draw)
        self.update_property([Gtk.AccessibleProperty.LABEL], ["Storage usage"])

    def set_values(self, capacity, used, adding):
        self.capacity, self.used, self.adding = max(capacity, 1), max(used, 0), max(adding, 0)
        percent = min(100, round((self.used + self.adding) * 100 / self.capacity))
        self.set_tooltip_text(f"{percent}% of the volume will be in use")
        self.queue_draw()

    @staticmethod
    def _rounded(cr, x, y, width, height, radius):
        if width <= 0:
            return
        radius = min(radius, width / 2, height / 2)
        cr.new_sub_path()
        cr.arc(x + width - radius, y + radius, radius, -1.5708, 0)
        cr.arc(x + width - radius, y + height - radius, radius, 0, 1.5708)
        cr.arc(x + radius, y + height - radius, radius, 1.5708, 3.1416)
        cr.arc(x + radius, y + radius, radius, 3.1416, 4.7124)
        cr.close_path()

    def _draw(self, _area, cr, width, height):
        # The stylesheet sets this widget's color to the accent; the parent's is the text color.
        accent = self.get_color()
        foreground = self.get_parent().get_color()
        cr.save()
        self._rounded(cr, 0, 0, width, height, height / 2)
        cr.clip()
        cr.set_source_rgba(foreground.red, foreground.green, foreground.blue, 0.10)
        cr.paint()
        used = width * min(self.used / self.capacity, 1)
        cr.set_source_rgba(foreground.red, foreground.green, foreground.blue, 0.38)
        cr.rectangle(0, 0, used, height)
        cr.fill()
        adding = max(width * min(self.adding / self.capacity, 1), 3 if self.adding else 0)
        cr.set_source_rgba(accent.red, accent.green, accent.blue, 1)
        cr.rectangle(used, 0, min(adding, width - used), height)
        cr.fill()
        cr.restore()


class StorageCard(Gtk.Box):
    """Free now → required → free after, with a usage bar and an honest volume label."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add_css_class("card")
        self.add_css_class("storage-card")
        self.heading = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.heading.add_css_class("heading")
        self.append(self.heading)
        stats = Gtk.Box(homogeneous=True, spacing=12)
        self.append(stats)
        self.values = []
        for caption in ("Free now", "Required", "Free after"):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            value = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
            value.add_css_class("stat-value")
            label = Gtk.Label(label=caption, xalign=0)
            label.add_css_class("stat-caption")
            label.add_css_class("dim-label")
            column.append(value)
            column.append(label)
            stats.append(column)
            self.values.append(value)
        self.bar = StorageBar()
        self.append(self.bar)
        self.note = Gtk.Label(xalign=0, wrap=True)
        self.note.add_css_class("caption")
        self.note.add_css_class("dim-label")
        self.append(self.note)

    def show(self, heading, capacity, free, required, note="", estimate=False):
        self.heading.set_text(heading)
        prefix = "≈ " if estimate else ""
        after = None if required is None else free - required
        self.values[0].set_text(format_size(free))
        self.values[1].set_text(prefix + format_size(required) if required is not None else "Unknown")
        self.values[2].set_text(prefix + format_size(after) if after is not None else "Unknown")
        if after is not None and after < 0:
            self.values[2].add_css_class("error")
        else:
            self.values[2].remove_css_class("error")
        self.bar.set_values(capacity, capacity - free, required or 0)
        self.note.set_text(note)
        self.note.set_visible(bool(note))


class TransactionView(Gtk.Box):
    """Live progress for an install or removal: phase, progress, elapsed time and a log."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18, valign=Gtk.Align.CENTER,
                         margin_top=24, margin_bottom=24, margin_start=24, margin_end=24)
        self.icon_slot = Gtk.Box(halign=Gtk.Align.CENTER)
        self.append(self.icon_slot)
        self.title = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.title.add_css_class("title-2")
        self.append(self.title)
        self.phase = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER,
                               ellipsize=Pango.EllipsizeMode.END, lines=2)
        self.phase.add_css_class("transaction-phase")
        self.phase.add_css_class("dim-label")
        self.append(self.phase)
        self.progress = Gtk.ProgressBar(margin_start=24, margin_end=24, pulse_step=0.08)
        self.progress.update_property([Gtk.AccessibleProperty.LABEL], ["Progress"])
        self.append(self.progress)
        self.elapsed = Gtk.Label()
        self.elapsed.add_css_class("caption")
        self.elapsed.add_css_class("dim-label")
        self.elapsed.add_css_class("elapsed")
        self.append(self.elapsed)
        self.expander = Gtk.Expander(label="Show details", margin_start=12, margin_end=12)
        self.buffer = Gtk.TextBuffer()
        log = Gtk.TextView(buffer=self.buffer, editable=False, cursor_visible=False, monospace=True,
                           wrap_mode=Gtk.WrapMode.WORD_CHAR)
        log.add_css_class("log-view")
        self.log_scroll = Gtk.ScrolledWindow(min_content_height=140, max_content_height=220,
                                             propagate_natural_height=True,
                                             hscrollbar_policy=Gtk.PolicyType.NEVER, margin_top=8)
        self.log_scroll.set_child(log)
        self.expander.set_child(self.log_scroll)
        self.append(self.expander)
        self.started = 0
        self.timer = None
        self.determinate = False

    def start(self, title, icon_widget, phase="Preparing…"):
        clear_box(self.icon_slot)
        self.icon_slot.append(icon_widget)
        self.title.set_text(title)
        self.phase.set_text(phase)
        self.buffer.set_text("")
        self.progress.set_fraction(0)
        self.determinate = False
        self.started = time.monotonic()
        self.elapsed.set_text("0:00 elapsed")
        if self.timer is None:
            self.timer = GLib.timeout_add(120, self._tick)

    def push(self, message):
        if not message:
            return
        if message.startswith("Copying AppImage · ") and message.endswith("%"):
            percent = message.rsplit(" ", 1)[-1][:-1]
            if percent.isdigit():
                self.determinate = True
                self.progress.set_fraction(int(percent) / 100)
                self.progress.set_text(f"{percent}%")
                self.phase.set_text("Copying the app into your Applications folder…")
                return
        self.phase.set_text(message)
        end = self.buffer.get_end_iter()
        self.buffer.insert(end, ("\n" if self.buffer.get_char_count() else "") + message)
        adjustment = self.log_scroll.get_vadjustment()
        GLib.idle_add(lambda: adjustment.set_value(adjustment.get_upper()) and False)

    def stop(self):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

    def log_text(self):
        return self.buffer.get_text(self.buffer.get_start_iter(), self.buffer.get_end_iter(), False)

    def _tick(self):
        if not self.determinate:
            self.progress.pulse()
        seconds = int(time.monotonic() - self.started)
        self.elapsed.set_text(f"{seconds // 60}:{seconds % 60:02d} elapsed")
        return True


def status_page(icon, title, description="", child=None):
    page = Adw.StatusPage(icon_name=icon, title=title, vexpand=True,
                          description=GLib.markup_escape_text(description or ""))
    if child is not None:
        page.set_child(child)
    return page


def copy_to_clipboard(widget, text):
    widget.get_clipboard().set(text)
