"""GTK entry point for the AppDrop preview milestone."""

import platform
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from appdrop.backends.appimage import inspect, install


class Window(Adw.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="AppDrop", default_width=880, default_height=600)
        self.destination = Path.home() / "Applications" / "AppDrop"

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        self.set_content(toolbar)

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        toolbar.set_content(scroll)
        clamp = Adw.Clamp(maximum_size=680)
        scroll.set_child(clamp)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        page.set_margin_top(24)
        page.set_margin_bottom(24)
        page.set_margin_start(24)
        page.set_margin_end(24)
        clamp.set_child(page)

        title = Gtk.Label(label="Open an AppImage", xalign=0)
        title.add_css_class("title-1")
        page.append(title)

        drop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        drop.add_css_class("card")
        drop.set_size_request(-1, 144)
        drop.set_valign(Gtk.Align.FILL)
        page.append(drop)
        prompt = Gtk.Label(label="Drop an AppImage here", vexpand=True, valign=Gtk.Align.END)
        drop.append(prompt)
        choose = Gtk.Button(label="_Choose file…", use_underline=True, halign=Gtk.Align.CENTER, vexpand=True)
        choose.set_valign(Gtk.Align.START)
        choose.connect("clicked", self.choose)
        drop.append(choose)

        target = Gtk.DropTarget.new(Gdk.FileList.__gtype__, Gdk.DragAction.COPY)
        target.connect("drop", self.on_drop)
        drop.add_controller(target)

        self.status = Gtk.Label(xalign=0, wrap=True)
        page.append(self.status)
        self.details = Adw.PreferencesGroup(title="Package preview", visible=False)
        page.append(self.details)
        labels = ("File", "Source", "Format", "Architecture", "Publisher", "Install location",
                  "Volume capacity", "Free now", "Space needed for copy", "Free after copy (estimate)")
        self.selected = None
        self.install_button = Gtk.Button(label="_Install…", use_underline=True, halign=Gtk.Align.END)
        self.install_button.add_css_class("suggested-action")
        self.install_button.set_visible(False)
        self.install_button.connect("clicked", self.confirm_install)
        page.append(self.install_button)
        self.connect("close-request", self.on_close)
        self.rows = []
        for label in labels:
            row = Adw.ActionRow(title=label, subtitle_selectable=True, use_markup=False)
            self.details.add(row)
            self.rows.append(row)

    def choose(self, _button):
        dialog = Gtk.FileDialog(title="Choose an AppImage")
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
            self.status.set_text("Drop one AppImage at a time.")
            return False
        self.preview(files[0])
        return True

    def preview(self, file):
        application = self.get_application()
        if application.pending is not None:
            self.status.set_text("Wait for the current operation to finish.")
            return
        self.details.set_visible(False)
        self.install_button.set_visible(False)
        self.selected = None
        path = file.get_path()
        if path is None:
            self.status.set_text("Choose a local file.")
            return

        self.status.set_text("Reading AppImage header…")
        future = application.worker.submit(inspect, Path(path), self.destination)
        application.pending = future
        future.add_done_callback(lambda completed: GLib.idle_add(application.show_preview, completed))

    def show_preview(self, future):
        try:
            preview = future.result()
        except (OSError, ValueError) as error:
            self.status.set_text(str(error))
            return

        remaining = preview.free - preview.size
        values = (
            preview.path.name, str(preview.path), f"AppImage (type {preview.image_type})",
            preview.architecture, "Unknown", str(preview.destination),
            GLib.format_size(preview.capacity), GLib.format_size(preview.free),
            GLib.format_size(preview.size),
            GLib.format_size(remaining) if remaining >= 0 else "Insufficient space",
        )
        for row, value in zip(self.rows, values):
            row.set_subtitle(value)
        self.details.set_visible(True)
        self.selected = preview
        compatible = preview.architecture == platform.machine()
        self.install_button.set_visible(True)
        self.install_button.set_sensitive(compatible and remaining >= 0)
        if not compatible:
            self.status.set_text(f"This computer reports {platform.machine()}. The AppImage architecture must match.")
        elif remaining < 0:
            self.status.set_text("There is insufficient space for this AppImage.")
        else:
            self.status.set_text("Ready to review installation.")

    def confirm_install(self, _button):
        if self.selected is None or self.get_application().pending is not None:
            return
        preview = self.selected
        dialog = Adw.AlertDialog(
            heading="Install this AppImage?",
            body=f"Copy {preview.path.name} to {preview.destination} and make it executable. "
                 "Publisher verification is unavailable.",
            body_use_markup=False,
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("install", "Install")
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        dialog.set_response_appearance("install", Adw.ResponseAppearance.SUGGESTED)
        dialog.connect("response", self.on_install_response, preview)
        dialog.present(self)

    def on_install_response(self, _dialog, response, preview):
        application = self.get_application()
        if response != "install" or application.pending is not None or self.selected is not preview:
            return
        self.install_button.set_sensitive(False)
        self.status.set_text("Copying and verifying the AppImage…")
        future = application.worker.submit(install, preview)
        application.pending = future
        future.add_done_callback(lambda completed: GLib.idle_add(self.show_install_result, completed))

    def show_install_result(self, future):
        self.get_application().pending = None
        try:
            installed = future.result()
        except (OSError, ValueError) as error:
            self.install_button.set_sensitive(True)
            self.status.set_text(str(error))
        else:
            self.status.set_text(f"Installed to {installed}")

    def on_close(self, _window):
        if self.get_application().pending is not None:
            self.status.set_text("Wait for the current operation to finish before closing.")
            return True
        return False


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id="io.github.appdrop.AppDrop", flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.pending = None

    def do_activate(self):
        window = self.get_active_window() or Window(self)
        window.present()

    def do_open(self, files, _count, _hint):
        self.activate()
        window = self.get_active_window()
        if len(files) == 1:
            window.preview(files[0])
        else:
            window.status.set_text("Open one AppImage at a time.")

    def show_preview(self, future):
        self.pending = None
        window = self.get_active_window()
        if window is not None:
            window.show_preview(future)


def main():
    application = Application()
    try:
        return application.run(sys.argv)
    finally:
        application.worker.shutdown(wait=True)


if __name__ == "__main__":
    raise SystemExit(main())
