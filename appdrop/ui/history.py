"""History: every install and removal with its result and diagnostics."""

from gi.repository import Adw, Gtk, Pango

from appdrop.services.units import parse_utc, relative_time
from appdrop.ui import common

RESULTS = {
    "Verified": ("emblem-ok-symbolic", "check-ok", "Completed"),
    "Failed": ("dialog-error-symbolic", "check-error", "Failed"),
    "Interrupted": ("dialog-warning-symbolic", "check-warning", "Interrupted"),
    "Running": ("content-loading-symbolic", "check-info", "In progress"),
}
VERBS = {
    ("Install", "Verified"): "Installed", ("Remove", "Verified"): "Removed",
    ("Install", "Failed"): "Couldn't install", ("Remove", "Failed"): "Couldn't remove",
    ("Install", "Interrupted"): "Install interrupted:", ("Remove", "Interrupted"): "Removal interrupted:",
    ("Install", "Running"): "Installing", ("Remove", "Running"): "Removing",
}


def event_title(event):
    verb = VERBS.get((event["operation"], event["result"]), f"{event['operation']} ·")
    return f"{verb} {event['name']}"


class HistoryPage(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=150,
                               vexpand=True)
        self.append(self.stack)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        clamp = Adw.Clamp(maximum_size=760, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        scroll.set_child(clamp)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        clamp.set_child(column)
        header = Gtk.Box(spacing=12)
        column.append(header)
        info = Gtk.Label(label="The latest 100 installs and removals, stored only on this computer.",
                         xalign=0, wrap=True, hexpand=True)
        info.add_css_class("dim-label")
        header.append(info)
        self.clear_button = Gtk.Button(label="_Clear…", use_underline=True, valign=Gtk.Align.CENTER)
        self.clear_button.connect("clicked", lambda *_: self.confirm_clear())
        header.append(self.clear_button)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.add_css_class("boxed-list")
        column.append(self.list)
        self.stack.add_named(scroll, "list")
        self.stack.add_named(common.status_page(
            "document-open-recent-symbolic", "No activity yet",
            "Apps you install or remove with AppDrop appear here, with the details of each step."), "empty")

    def refresh(self):
        self.window.tasks.run(self.window.manager.registry.history, self.populate,
                              lambda error: self.window.toast(f"Couldn't load history: {error}"))

    def populate(self, events):
        self.list.remove_all()
        for event in events:
            self.list.append(self._row(event))
        self.stack.set_visible_child_name("list" if events else "empty")

    def _row(self, event):
        icon_name, css, label = RESULTS.get(event["result"], RESULTS["Failed"])
        moment = parse_utc(event["time"])
        when = relative_time(moment)
        row = common.plain_row(event_title(event), f"{label} · {when}", Adw.ExpanderRow)
        if moment is not None:
            row.set_tooltip_text(moment.astimezone().strftime("%A %d %B %Y, %H:%M:%S"))
        row.add_css_class(css)
        icon = Gtk.Image(icon_name=icon_name, valign=Gtk.Align.CENTER)
        icon.add_css_class("check-icon")
        icon.update_property([Gtk.AccessibleProperty.LABEL], [label])
        row.add_prefix(icon)
        # Logs can be up to 32 kB each, so build the body only when someone expands it.
        row.connect("notify::expanded", self._on_expanded, event)
        return row

    def _on_expanded(self, row, _pspec, event):
        if not row.get_expanded() or getattr(row, "appdrop_loaded", False):
            return
        row.appdrop_loaded = True
        log = event["log"] or "No details were recorded."
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12, margin_bottom=12,
                       margin_start=12, margin_end=12)
        text = Gtk.Label(label=log, selectable=True, wrap=True, xalign=0, wrap_mode=Pango.WrapMode.WORD_CHAR)
        text.add_css_class("log-view")
        body.append(text)
        copy = Gtk.Button(label="Copy Details", halign=Gtk.Align.END)
        copy.add_css_class("flat")
        copy.connect("clicked", self._copy, event, log)
        body.append(copy)
        row.add_row(Gtk.ListBoxRow(activatable=False, child=body))

    def _copy(self, _button, event, log):
        common.copy_to_clipboard(self, f"{event_title(event)}\n{event['time']} UTC\n\n{log}")
        self.window.toast("Details copied")

    def unload(self):
        """Drop the rows while the page is hidden; they are rebuilt on the next visit."""
        self.list.remove_all()

    def confirm_clear(self):
        dialog = Adw.AlertDialog(heading="Clear history?",
                                 body="This removes the record of past installs and removals. "
                                      "Installed apps are not affected.")
        dialog.add_response("cancel", "_Cancel")
        dialog.add_response("clear", "C_lear")
        dialog.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, response: response == "clear" and self.window.tasks.run(
            self.window.manager.registry.clear_history, lambda _: (self.refresh(), self.window.toast("History cleared"))))
        dialog.present(self.window)
