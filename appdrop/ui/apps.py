"""Installed Apps: search, filter, open, inspect and uninstall."""

from pathlib import Path

from gi.repository import Adw, Gio, Gtk

from appdrop.services.units import format_size
from appdrop.ui import common

FILTERS = ("All apps", "Installed with AppDrop", "System packages", "Other launchers")
SECTION_TITLES = {0: "Installed with AppDrop", 1: "System packages", 2: "Other launchers"}


def classify(app):
    """0 = AppDrop-managed, 1 = system DEB, 2 = other launcher."""
    if app.get("managed"):
        return 0
    return 1 if app["format"] == "DEB" else 2


def describe(app, state):
    kind = {"AppImage": "AppImage", "DEB": "System package", "Desktop": "Desktop launcher"}[app["format"]]
    parts = [kind]
    if app.get("version"):
        parts.append(app["version"])
    if app.get("size") is not None:
        parts.append(format_size(app["size"]))
    if state != "Available":
        parts.append(state)
    return " · ".join(parts)


def row_identity(app, state, gicon):
    """A stable key for the app, and a signature of everything its row displays."""
    key = (app["format"], app["id"], app.get("desktop") or app.get("path"))
    signature = (app["name"], describe(app, state), classify(app), bool(app.get("removable", True)),
                 gicon.to_string() if gicon is not None else None)
    return key, signature


class AppRow(Adw.ActionRow):
    def __init__(self, page, app, state, gicon):
        super().__init__(use_markup=False, activatable=True, title_lines=1, subtitle_lines=1)
        self.set_title(app["name"])
        self.set_subtitle(describe(app, state))
        self.app, self.state, self.gicon = app, state, gicon
        self.key, self.signature = row_identity(app, state, gicon)
        self.section = classify(app)
        self.search_text = " ".join(str(app.get(key) or "") for key in ("name", "id", "version")).casefold()
        icon = Gtk.Image(gicon=gicon, pixel_size=32)
        self.add_prefix(icon)
        if state != "Available":
            badge = Gtk.Label(label="Needs attention", valign=Gtk.Align.CENTER)
            badge.add_css_class("badge")
            badge.add_css_class("warning")
            self.add_suffix(badge)
        open_button = Gtk.Button(icon_name="media-playback-start-symbolic", valign=Gtk.Align.CENTER,
                                 tooltip_text=f"Open {app['name']}", sensitive=state == "Available")
        open_button.add_css_class("flat")
        open_button.update_property([Gtk.AccessibleProperty.LABEL], [f"Open {app['name']}"])
        open_button.connect("clicked", page.on_open_clicked, self.key)
        self.add_suffix(open_button)
        self.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.connect("activated", page.show_details)


class AppsPage(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.loaded = False
        self.loading = False
        self.icons = {}
        self.rows = []

        clamp = Adw.Clamp(maximum_size=760, margin_top=18, margin_start=16, margin_end=16)
        self.append(clamp)
        controls = Gtk.Box(spacing=8)
        clamp.set_child(controls)
        self.search = Gtk.SearchEntry(hexpand=True, placeholder_text="Search apps")
        self.search.update_property([Gtk.AccessibleProperty.LABEL], ["Search installed apps"])
        self.search.connect("search-changed", lambda *_: self.apply_filter())
        self.search.connect("stop-search", lambda *_: self.search.set_text(""))
        controls.append(self.search)
        self.filter = Gtk.DropDown.new_from_strings(FILTERS)
        self.filter.set_tooltip_text("Filter by source")
        self.filter.connect("notify::selected", lambda *_: self.apply_filter())
        controls.append(self.filter)
        self.refresh_button = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh (F5)")
        self.refresh_button.connect("clicked", lambda *_: self.refresh())
        controls.append(self.refresh_button)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=150,
                               vexpand=True)
        self.append(self.stack)
        loading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER)
        loading.append(Gtk.Spinner(spinning=True, width_request=32, height_request=32))
        label = Gtk.Label(label="Finding installed apps…")
        label.add_css_class("dim-label")
        loading.append(label)
        self.stack.add_named(loading, "loading")

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        list_clamp = Adw.Clamp(maximum_size=760, margin_top=12, margin_bottom=24, margin_start=16, margin_end=16)
        scroll.set_child(list_clamp)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        list_clamp.set_child(column)
        self.count = Gtk.Label(xalign=0)
        self.count.add_css_class("caption")
        self.count.add_css_class("dim-label")
        column.append(self.count)
        self.sections = {}
        for section, title in SECTION_TITLES.items():
            label = Gtk.Label(label=title, xalign=0, margin_top=12)
            label.add_css_class("heading")
            listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            listbox.add_css_class("boxed-list")
            listbox.set_filter_func(self._visible)
            listbox.set_sort_func(_compare_rows)
            listbox.update_property([Gtk.AccessibleProperty.LABEL], [title])
            column.append(label)
            column.append(listbox)
            self.sections[section] = (label, listbox)
        self.stack.add_named(scroll, "list")
        self.empty = Adw.StatusPage(icon_name="system-search-symbolic", title="No apps found",
                                    description="Try a different search or filter.")
        self.stack.add_named(self.empty, "empty")

    # Data -----------------------------------------------------------------------------------

    def refresh(self, quiet=False):
        if self.loading:
            return
        self.loading = True
        self.refresh_button.set_sensitive(False)
        if not self.loaded:
            self.stack.set_visible_child_name("loading")
        launchers, self.icons = [], {}
        for info in Gio.AppInfo.get_all():
            if isinstance(info, Gio.DesktopAppInfo) and info.should_show() and info.get_filename():
                launchers.append((info.get_filename(), info.get_display_name()))
                if info.get_icon() is not None:
                    self.icons[info.get_filename()] = info.get_icon()
        manager = self.window.manager

        def done(rows):
            self.loading = False
            self.loaded = True
            self.refresh_button.set_sensitive(True)
            self.populate(rows)
            self.window.schedule_release()

        def failed(error):
            self.loading = False
            self.refresh_button.set_sensitive(True)
            self.window.toast(f"Couldn't list apps: {error}")
            if not self.loaded:
                self.populate([])

        self.window.tasks.run(lambda: list(manager.inventory(launchers)), done, failed)

    def populate(self, rows):
        """Update the list in place: unchanged apps keep their widgets, so a refresh after
        installing one app touches one row instead of rebuilding all of them."""
        existing = {row.key: row for row in self.rows}
        updated = []
        for app, state in rows:
            gicon = common.icon_for_app(app, self.icons)
            key, signature = row_identity(app, state, gicon)
            row = existing.pop(key, None)
            if row is not None and row.signature != signature:
                self.sections[row.section][1].remove(row)
                row = None
            elif row is not None:
                # Same display, but keep the latest identity (inode, versions) for actions.
                row.app, row.state = app, state
            if row is None:
                row = AppRow(self, app, state, gicon)
                self.sections[row.section][1].append(row)
            updated.append(row)
        for row in existing.values():
            self.sections[row.section][1].remove(row)
        self.rows = updated
        self.apply_filter()

    # Filtering --------------------------------------------------------------------------------

    def _visible(self, row):
        query = self.search.get_text().strip().casefold()
        selected = self.filter.get_selected()
        if selected and row.section != selected - 1:
            return False
        return all(term in row.search_text for term in query.split())

    def apply_filter(self):
        if not self.loaded:
            return
        visible = 0
        for section, (label, listbox) in self.sections.items():
            listbox.invalidate_filter()
            count = sum(1 for row in self.rows if row.section == section and self._visible(row))
            label.set_visible(count > 0)
            listbox.set_visible(count > 0)
            visible += count
        self.count.set_text(f"{visible} {'app' if visible == 1 else 'apps'}")
        if visible:
            self.stack.set_visible_child_name("list")
        else:
            query = self.search.get_text().strip()
            self.empty.set_title(f"No results for “{query}”" if query else "No apps here yet")
            self.empty.set_description("Try a different search or filter." if query or self.filter.get_selected()
                                       else "Apps you install with AppDrop appear here.")
            self.stack.set_visible_child_name("empty")

    def on_open_clicked(self, _button, key):
        row = next((row for row in self.rows if row.key == key), None)
        if row is not None:
            self.window.launch(row.app)

    def focus_search(self):
        self.search.grab_focus()

    # Details ---------------------------------------------------------------------------------

    def show_details(self, row):
        AppDetails(self, row).present(self.window)


class AppDetails(Adw.Dialog):
    def __init__(self, page, row):
        app, state = row.app, row.state
        super().__init__(title=app["name"], content_width=440, content_height=560)
        self.page, self.app = page, app
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar(show_title=False))
        self.set_child(toolbar)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        toolbar.set_content(scroll)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_start=24, margin_end=24,
                      margin_bottom=24)
        scroll.set_child(box)
        frame = Gtk.Box(halign=Gtk.Align.CENTER)
        frame.add_css_class("app-icon-frame")
        frame.append(Gtk.Image(gicon=row.gicon, pixel_size=80))
        box.append(frame)
        title = Gtk.Label(label=app["name"], wrap=True, justify=Gtk.Justification.CENTER)
        title.add_css_class("title-1")
        box.append(title)
        subtitle = Gtk.Label(label=describe(app, state), wrap=True, justify=Gtk.Justification.CENTER)
        subtitle.add_css_class("dim-label")
        box.append(subtitle)

        actions = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        box.append(actions)
        open_button = common.pill_button("_Open", "suggested-action")
        open_button.set_sensitive(state == "Available")
        open_button.connect("clicked", _open_from_details, page.window, app)
        removable = app.get("removable", True) and state == "Available"
        remove = common.pill_button("_Uninstall…", "destructive-action")
        remove.set_sensitive(bool(removable))
        remove.connect("clicked", _uninstall_from_details, page.window, app, row.gicon)
        actions.append(remove)
        actions.append(open_button)
        if not app.get("removable", True):
            note = Gtk.Label(label="AppDrop can only remove apps it installed or DEB packages it can verify. "
                                   "Use the tool that installed this app to remove it.",
                             wrap=True, justify=Gtk.Justification.CENTER)
            note.add_css_class("caption")
            note.add_css_class("dim-label")
            box.append(note)
        elif state != "Available":
            note = Gtk.Label(label="This app was changed or removed outside AppDrop. Refresh to update the list.",
                             wrap=True, justify=Gtk.Justification.CENTER)
            note.add_css_class("caption")
            note.add_css_class("warning")
            box.append(note)

        group = Adw.PreferencesGroup()
        box.append(group)
        source = {0: "Installed with AppDrop", 1: "System package (APT/dpkg)", 2: "Desktop launcher"}[row.section]
        group.add(common.info_row("Source", source))
        if app["format"] == "DEB":
            group.add(common.info_row("Package", app["id"]))
        if app.get("version"):
            group.add(common.info_row("Version", app["version"]))
        if app.get("size") is not None:
            group.add(common.info_row("Size on disk", format_size(app["size"])))
        if app.get("path"):
            group.add(common.info_row("Location", app["path"]))
        if app.get("managed") and app.get("source"):
            group.add(common.info_row("Installed from", app["source"]))
        launcher = app.get("desktop") or app.get("launcher")
        if launcher:
            group.add(common.info_row("Launcher", launcher))
        if app.get("path") and Path(app["path"]).exists():
            reveal = Adw.ActionRow(title="Show in Files", activatable=True)
            reveal.add_suffix(Gtk.Image(icon_name="folder-open-symbolic"))
            reveal.connect("activated", _reveal, page.window, app["path"])
            group.add(reveal)



# Handlers for the details sheet live at module level and receive what they need as
# arguments: a closure that captures the sheet itself would keep it alive after closing.

def _close_sheet(widget):
    sheet = widget.get_ancestor(Adw.Dialog)
    if sheet is not None:
        sheet.close()


def _open_from_details(button, window, app):
    _close_sheet(button)
    window.launch(app)


def _uninstall_from_details(button, window, app, gicon):
    _close_sheet(button)
    window.uninstall(app, gicon)


def _reveal(_row, window, path):
    Gtk.FileLauncher.new(Gio.File.new_for_path(path)).open_containing_folder(window, None, None)


def _compare_rows(first, second):
    a = (first.section, first.app["name"].casefold())
    b = (second.section, second.app["name"].casefold())
    return (a > b) - (a < b)
