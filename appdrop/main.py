"""Native AppDrop window and asynchronous transaction controller."""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

from appdrop.backends import deb
from appdrop.services.manager import Manager, display_name


class Window(Adw.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="AppDrop", default_width=880, default_height=600)
        self.manager = Manager()
        self.selected = None
        self.pending = None
        self.timer = None
        self.apps = []
        self.started = 0
        self.last_output = ""

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)
        self.set_content(toolbar)
        self.stack = Adw.ViewStack()
        tabs = Gtk.Box(halign=Gtk.Align.CENTER)
        tabs.add_css_class("linked")
        install_tab = Gtk.ToggleButton(label="Install", active=True)
        apps_tab = Gtk.ToggleButton(label="Installed Apps")
        apps_tab.set_group(install_tab)
        tabs.append(install_tab)
        tabs.append(apps_tab)
        header.set_title_widget(tabs)
        self.tabs = {"install": install_tab, "apps": apps_tab}
        for page_name, tab in self.tabs.items():
            tab.connect("clicked", self.select_tab, page_name)
        menu = Gio.Menu()
        menu.append("History", "win.history")
        menu.append("Settings", "win.settings")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="AppDrop menu"))
        for name in ("history", "settings"):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _action, _parameter, view=name: self.stack.set_visible_child_name(view))
            self.add_action(action)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        toolbar.set_content(body)
        body.append(self.stack)
        self.progress = Gtk.ProgressBar(visible=False)
        body.append(self.progress)
        self.status = Gtk.Label(xalign=0, wrap=True, margin_start=16, margin_end=16, margin_bottom=8)
        body.append(self.status)
        self.build_install()
        self.build_apps()
        self.history_group = Adw.PreferencesGroup(title="Recent transactions")
        self.page("history", "History", "document-open-recent-symbolic").append(self.history_group)
        self.build_settings()
        self.stack.connect("notify::visible-child-name", self.on_view)
        self.connect("close-request", self.on_close)
        self.run_task(self.manager.registry.recover, lambda _: None)

    def select_tab(self, tab, name):
        tab.set_active(True)
        self.stack.set_visible_child_name(name)

    def page(self, name, title, icon):
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        clamp = Adw.Clamp(maximum_size=740)
        scroll.set_child(clamp)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=20,
                      margin_bottom=20, margin_start=20, margin_end=20)
        clamp.set_child(box)
        self.stack.add_titled_with_icon(scroll, name, title, icon)
        return box

    def build_install(self):
        page = self.page("install", "Install", "document-open-symbolic")
        drop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, height_request=144)
        drop.add_css_class("card")
        page.append(drop)
        self.file_drop = drop
        drop.append(Gtk.Label(label="Drop an AppImage or DEB here", vexpand=True, valign=Gtk.Align.END))
        choose = Gtk.Button(label="_Choose file…", use_underline=True, halign=Gtk.Align.CENTER,
                            valign=Gtk.Align.START, vexpand=True)
        choose.connect("clicked", self.choose)
        drop.append(choose)
        target = Gtk.DropTarget.new(Gdk.FileList.__gtype__, Gdk.DragAction.COPY)
        target.connect("drop", self.on_drop)
        drop.add_controller(target)
        self.install_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, visible=False)
        page.append(self.install_panel)
        hero = Gtk.Box(spacing=28, halign=Gtk.Align.CENTER, margin_top=28, margin_bottom=16)
        self.install_panel.append(hero)

        package_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        icon = Gtk.Image(icon_name="system-software-install-symbolic", pixel_size=72)
        icon.set_tooltip_text("Drag to the destination to review installation")
        package_box.append(icon)
        self.package_name = Gtk.Label(max_width_chars=24, ellipsize=Pango.EllipsizeMode.END)
        self.package_name.add_css_class("title-2")
        package_box.append(self.package_name)
        hero.append(package_box)
        source = Gtk.DragSource(actions=Gdk.DragAction.COPY)
        source.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(GObject.Value(str, "appdrop-install")))
        icon.add_controller(source)

        hero.append(Gtk.Image(icon_name="go-next-symbolic", pixel_size=24))
        destination_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        folder = Gtk.Image(icon_name="folder-symbolic", pixel_size=72)
        destination_box.append(folder)
        hero.append(destination_box)
        self.destination_name = Gtk.Label()
        self.destination_name.add_css_class("title-2")
        destination_box.append(self.destination_name)
        review = Gtk.DropTarget.new(str, Gdk.DragAction.COPY)
        review.connect("drop", self.on_install_drop)
        destination_box.add_controller(review)

        self.package_summary = Gtk.Label()
        self.package_summary.add_css_class("dim-label")
        self.install_panel.append(self.package_summary)
        self.authorization_note = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.authorization_note.add_css_class("card")
        self.install_panel.append(self.authorization_note)

        actions = Gtk.Box(spacing=12, halign=Gtk.Align.FILL)
        self.install_panel.append(actions)
        details = Gtk.ToggleButton(label="Details")
        actions.append(details)
        actions.append(Gtk.Box(hexpand=True))
        another = Gtk.Button(label="Choose another…")
        another.connect("clicked", self.choose)
        actions.append(another)
        button = Gtk.Button(label="_Review install…", use_underline=True)
        button.add_css_class("suggested-action")
        button.connect("clicked", lambda *_: self.review_install())
        actions.append(button)
        self.preview_group = Adw.PreferencesGroup(title="Package details", visible=False)
        self.install_panel.append(self.preview_group)
        details.connect("toggled", lambda control: self.preview_group.set_visible(control.get_active()))
        self.details_button = details

    def clear_preview(self):
        self.selected = None
        self.details_button.set_active(False)
        self.install_panel.set_visible(False)
        self.file_drop.set_visible(True)

    def build_apps(self):
        page = self.page("apps", "Installed Apps", "view-grid-symbolic")
        controls = Gtk.Box(spacing=8)
        self.search = Gtk.SearchEntry(hexpand=True, placeholder_text="Search installed apps")
        self.search.connect("search-changed", lambda *_: self.render_inventory())
        controls.append(self.search)
        self.format_filter = Gtk.DropDown.new_from_strings(["All sources", "Managed by AppDrop", "System packages", "Other launchers"])
        self.format_filter.connect("notify::selected", lambda *_: self.render_inventory())
        controls.append(self.format_filter)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh installed apps")
        refresh.connect("clicked", lambda *_: self.refresh_apps())
        controls.append(refresh)
        page.append(controls)
        self.app_group = Adw.PreferencesGroup(title="Installed applications")
        page.append(self.app_group)

    def build_settings(self):
        page = self.page("settings", "Settings", "preferences-system-symbolic")
        group = Adw.PreferencesGroup(title="AppImage installation directory")
        page.append(group)
        self.destination = Adw.EntryRow(title="Absolute path")
        group.add(self.destination)
        save = Gtk.Button(label="_Save location", use_underline=True, halign=Gtk.Align.END)
        save.connect("clicked", self.save_destination)
        page.append(save)
        association = Gtk.Button(label="Set as default DEB installer", halign=Gtk.Align.START)
        association.connect("clicked", self.set_default_deb)
        page.append(association)
        page.append(Gtk.Label(label="Double-clicking a local DEB opens its review screen. "
                                   "You confirm before installation starts.", wrap=True, xalign=0))

    def set_default_deb(self, _button):
        app = Gio.DesktopAppInfo.new("io.github.appdrop.AppDrop.desktop")
        if app is None:
            self.status.set_text("Install the AppDrop package to register its desktop launcher first.")
            return
        try:
            if not app.set_as_default_for_type("application/vnd.debian.binary-package"):
                raise ValueError("Your desktop could not save the DEB file association.")
        except (GLib.Error, ValueError) as error:
            self.status.set_text(str(error))
            return
        self.status.set_text("AppDrop is now the default DEB installer for your account.")

    def save_destination(self, _button):
        path = Path(self.destination.get_text()).expanduser()
        if not path.is_absolute():
            self.status.set_text("Enter an absolute path.")
            return
        self.run_task(lambda: self.manager.registry.set("destination", str(path)), self.saved_destination)

    def saved_destination(self, _result):
        self.clear_preview()
        self.status.set_text("Location saved for future AppImage installations.")

    def run_task(self, work, done, message=""):
        if self.pending is not None:
            self.status.set_text("Wait for the current operation to finish.")
            return False
        self.status.set_text(message)
        self.started = time.monotonic()
        self.last_output = message
        self.progress.set_fraction(0)
        self.progress.set_visible(True)
        self.pending = self.get_application().worker.submit(work)
        self.pending.add_done_callback(lambda result: GLib.idle_add(self.task_finished, result, done))
        self.timer = GLib.timeout_add(200, self.tick)
        return True

    def notify_worker(self, message):
        GLib.idle_add(self.set_output, message)

    def set_output(self, message):
        self.last_output = message

    def tick(self):
        if self.pending is None:
            return False
        if self.last_output.startswith("Copying AppImage · ") and self.last_output.endswith("%"):
            percent = self.last_output.rsplit(" ", 1)[-1][:-1]
            self.progress.set_fraction(int(percent) / 100)
        else:
            self.progress.pulse()
        seconds = int(time.monotonic() - self.started)
        self.status.set_text(f"{self.last_output or 'Working…'}  ·  {seconds}s")
        return True

    def task_finished(self, result, done):
        self.pending = None
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None
        self.progress.set_visible(False)
        try:
            value = result.result()
            self.status.set_text("")
            done(value)
        except Exception as error:
            self.status.set_text(str(error))
        return False

    def on_close(self, _window):
        if self.pending is not None:
            self.status.set_text("Wait for the current operation to finish before closing.")
            return True
        return False

    def on_view(self, *_):
        view = self.stack.get_visible_child_name()
        for name, tab in self.tabs.items():
            tab.set_active(name == view)
        if self.pending is not None:
            return
        if view == "apps":
            self.refresh_apps()
        elif view == "history":
            self.run_task(self.manager.registry.history, self.render_history)
        elif view == "settings":
            self.run_task(self.manager.destination, lambda path: self.destination.set_text(str(path)))

    def choose(self, _button):
        dialog = Gtk.FileDialog(title="Choose an AppImage or DEB")
        dialog.open(self, None, self.on_chosen)

    def on_chosen(self, dialog, result):
        try:
            selected = dialog.open_finish(result)
        except GLib.Error as error:
            if not error.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED):
                self.status.set_text(error.message)
            return
        self.preview(selected)

    def on_drop(self, _target, file_list, _x, _y):
        files = file_list.get_files()
        if len(files) != 1:
            self.status.set_text("Drop one package at a time.")
            return False
        self.preview(files[0])
        return True

    def preview(self, file):
        path = file.get_path()
        if path is None:
            self.status.set_text("Choose a local file.")
            return
        if self.run_task(lambda: self.manager.inspect(Path(path)), self.show_preview, "Inspecting package…"):
            self.clear_preview()
            self.stack.set_visible_child_name("install")

    def show_preview(self, result):
        package, warnings = result
        self.selected = package
        is_deb = isinstance(package, deb.Preview)
        estimate = package.installed_size if is_deb else package.size
        items = [
            ("Name", display_name(package)), ("Source", str(package.path)),
            ("Format", "DEB" if is_deb else f"AppImage type {package.image_type}"),
            ("Version", package.version if is_deb else "Unknown"),
            ("Architecture", package.architecture), ("Publisher", "Unverified local file"),
            ("Scope", "System" if is_deb else "Current user"),
            ("Location", "/usr (system volume)" if is_deb else str(package.destination)),
            ("Local package size", GLib.format_size(package.size)),
            ("Volume capacity", GLib.format_size(package.capacity)),
            ("Free now", GLib.format_size(package.free)),
            ("Installed size estimate", GLib.format_size(estimate) if estimate is not None else "Unknown"),
            ("Peak additional space", "Unknown (depends on downloads and unpacking)" if is_deb else GLib.format_size(package.size)),
            ("Free after (estimate)", "Unknown (depends on APT changes)" if is_deb else GLib.format_size(package.free - package.size)),
        ]
        if is_deb:
            items.append(("Temporary file", f"{GLib.format_size(package.size)} on the temporary filesystem"))
        items.extend(("Review", warning) for warning in warnings)
        self.fill_group(self.preview_group, items)
        self.package_name.set_text(display_name(package))
        self.destination_name.set_text("Install to system" if is_deb else "Applications")
        format_name = "DEB" if is_deb else "AppImage"
        version = f" · {package.version}" if is_deb else ""
        self.package_summary.set_text(f"{format_name}{version} · {GLib.format_size(package.size)}")
        note = "Administrator permission required (sudo)" if is_deb else "Installs for your account"
        extra = "\n" + "\n".join(warnings) if warnings else ""
        self.authorization_note.set_text(f"{note}\nPublisher unverified{extra}")
        self.file_drop.set_visible(False)
        self.install_panel.set_visible(True)

    def on_install_drop(self, _target, value, _x, _y):
        if value == "appdrop-install" and self.selected is not None:
            self.review_install()
            return True
        return False

    def review_install(self):
        package = self.selected
        if package is None or self.pending is not None:
            return
        if isinstance(package, deb.Preview):
            body = "This local DEB can run maintainer scripts with system privileges. Install only from a source you trust."
            details = "\n".join(package.changes)
        else:
            body = f"Copy {package.path.name} to {package.destination} and register its desktop launcher. Publisher verification is unavailable."
            details = ""
        self.confirm("Install package?", body, "Install", Adw.ResponseAppearance.SUGGESTED,
                     lambda: self.run_task(lambda: self.manager.install(package, self.notify_worker),
                                           self.after_change, "Installing package…"), details)

    def confirm(self, heading, body, button, appearance, action, details=""):
        dialog = Adw.AlertDialog(heading=heading, body=body, body_use_markup=False)
        if details:
            scroll = Gtk.ScrolledWindow(max_content_height=260, propagate_natural_height=True,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER)
            scroll.set_child(Gtk.Label(label=details, wrap=True, selectable=True, xalign=0))
            dialog.set_extra_child(scroll)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("confirm", button)
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        dialog.set_response_appearance("confirm", appearance)
        dialog.connect("response", lambda _dialog, response: action() if response == "confirm" else None)
        dialog.present(self)

    def after_change(self, message):
        self.clear_preview()
        self.status.set_text(message)
        if self.stack.get_visible_child_name() == "apps":
            self.refresh_apps(message)

    def refresh_apps(self, message=""):
        def discover():
            launchers = []
            for app in Gio.AppInfo.get_all():
                if isinstance(app, Gio.DesktopAppInfo) and app.should_show() and app.get_filename():
                    launchers.append((app.get_filename(), app.get_display_name()))
            return sorted(self.manager.inventory(launchers), key=lambda item: item[0]["name"].casefold())

        self.run_task(discover, lambda rows: self.store_apps(rows, message), "Finding installed applications…")

    def store_apps(self, rows, message):
        self.apps = rows
        self.render_inventory()
        self.status.set_text(message)

    def render_inventory(self):
        self.clear_group(self.app_group)
        query = self.search.get_text().casefold()
        selected_source = self.format_filter.get_selected_item().get_string()
        for app, state in self.apps:
            metadata = dict(app)
            source = "Managed by AppDrop"
            if metadata.get("desktop"):
                source = "System packages" if app["format"] == "DEB" else "Other launchers"
            if query not in app["name"].casefold() or selected_source not in ("All sources", source):
                continue
            subtitle = {"System packages": "System package", "Other launchers": "Desktop launcher"}.get(source, source)
            if state != "Available":
                subtitle += f" · {state}"
            row = Adw.ExpanderRow(title=app["name"], subtitle=subtitle, use_markup=False)
            row.add_prefix(Gtk.Image(icon_name="application-x-executable-symbolic"))
            context = f"{app['format']} · {app['version'] or 'Version unknown'}"
            if app["size"] is not None:
                context += f" · {GLib.format_size(app['size'])}"
            row.add_row(self.row("Details", f"{context}\n{app['source']}"))
            actions = self.row("Actions", "")
            for label, action, allowed in (
                ("Launch", self.launch, True),
                ("Uninstall…", self.uninstall, metadata.get("removable", True)),
            ):
                button = Gtk.Button(label=label, valign=Gtk.Align.CENTER, sensitive=state == "Available" and allowed)
                button.connect("clicked", lambda _button, item=app, callback=action: callback(item))
                actions.add_suffix(button)
            row.add_row(actions)
            self.add_row(self.app_group, row)

    def launch(self, app):
        def launch_path(path):
            if app["format"] != "AppImage":
                launcher = Gio.DesktopAppInfo.new_from_filename(str(path))
                if launcher is None or not launcher.launch([], None):
                    raise ValueError("The desktop launcher could not start the application.")
            else:
                subprocess.Popen([str(path)], cwd=Path.home(), start_new_session=True)
            self.status.set_text(f"Started {app['name']}")

        self.run_task(lambda: self.manager.launch_target(app), launch_path)

    def uninstall(self, app):
        self.run_task(lambda: self.manager.removal_review(app), lambda text: self.confirm(
            "Remove application?", text, "Remove", Adw.ResponseAppearance.DESTRUCTIVE,
            lambda: self.run_task(lambda: self.manager.remove(app, self.notify_worker),
                                  self.after_change, "Removing application…")))

    def render_history(self, history):
        self.clear_group(self.history_group)
        for event in history:
            row = Adw.ExpanderRow(title=f"{event['operation']} · {event['name']}", use_markup=False,
                                  subtitle=f"{event['result']} · {event['time']} UTC")
            row.add_row(self.row("Log", event["log"] or "No diagnostics recorded."))
            self.add_row(self.history_group, row)

    @staticmethod
    def row(title, subtitle):
        return Adw.ActionRow(title=title, subtitle=subtitle, subtitle_selectable=True, use_markup=False)

    @staticmethod
    def add_row(group, row):
        if not hasattr(group, "appdrop_rows"):
            group.appdrop_rows = []
        group.appdrop_rows.append(row)
        group.add(row)

    @staticmethod
    def clear_group(group):
        for row in getattr(group, "appdrop_rows", []):
            group.remove(row)
        group.appdrop_rows = []

    def fill_group(self, group, items):
        self.clear_group(group)
        for title, subtitle in items:
            self.add_row(group, self.row(title, subtitle))


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id="io.github.appdrop.AppDrop", flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.worker = ThreadPoolExecutor(max_workers=1)

    def do_activate(self):
        window = self.get_active_window() or Window(self)
        window.present()

    def do_open(self, files, _count, _hint):
        self.activate()
        window = self.get_active_window()
        if len(files) == 1:
            # Startup recovery runs before the first command-line package is opened.
            if window.pending is not None:
                window.pending.add_done_callback(lambda _: GLib.idle_add(window.preview, files[0]))
            else:
                window.preview(files[0])
        else:
            window.status.set_text("Open one package at a time.")


def main():
    if os.geteuid() == 0:
        print("Run AppDrop as your desktop user. System transactions request authorization when needed.", file=sys.stderr)
        return 1
    application = Application()
    try:
        return application.run(sys.argv)
    finally:
        application.worker.shutdown(wait=True)


if __name__ == "__main__":
    raise SystemExit(main())
