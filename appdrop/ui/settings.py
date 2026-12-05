"""Settings: install location, file associations, appearance and system readiness."""

from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

from appdrop.backends import appimage, deb
from appdrop.services.manager import INFO, OK, WARNING, Check
from appdrop.ui import common

APPEARANCE = (("system", "Follow system", Adw.ColorScheme.DEFAULT),
              ("light", "Light", Adw.ColorScheme.FORCE_LIGHT),
              ("dark", "Dark", Adw.ColorScheme.FORCE_DARK))
DESKTOP_ID = "io.github.appdrop.AppDrop.desktop"
DEB_TYPES = ("application/vnd.debian.binary-package",)
APPIMAGE_TYPES = ("application/vnd.appimage", "application/x-iso9660-appimage")


def apply_appearance(value):
    scheme = next((scheme for key, _, scheme in APPEARANCE if key == value), Adw.ColorScheme.DEFAULT)
    Adw.StyleManager.get_default().set_color_scheme(scheme)


def readiness_checks():
    checks = []
    if deb.available():
        checks.append(Check(OK, "DEB packages", "APT, dpkg, sudo and the graphical password prompt are available."))
    else:
        checks.append(Check(WARNING, "DEB packages unavailable",
                            "Install apt, dpkg, sudo and ssh-askpass-gnome to install DEB files."))
    if appimage.metadata_available():
        checks.append(Check(OK, "AppImage names and icons", "squashfs-tools can read app details without running them."))
    else:
        checks.append(Check(INFO, "AppImage names and icons",
                            "Install squashfs-tools so AppDrop can show each app's real name and icon."))
    if appimage.fuse2_installed():
        checks.append(Check(OK, "Older AppImages", "FUSE 2 is installed, so older AppImages can start."))
    else:
        checks.append(Check(INFO, "Older AppImages",
                            "Some older AppImages need FUSE 2: sudo apt install libfuse2t64. "
                            "AppDrop warns you before installing one."))
    return checks


class SettingsPage(Adw.PreferencesPage):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.loading = False

        apps = Adw.PreferencesGroup(title="AppImages",
                                    description="AppDrop keeps its own copy of each AppImage you install.")
        self.add(apps)
        self.location = Adw.ActionRow(title="Install location", use_markup=False, subtitle_selectable=True)
        self.location.add_prefix(Gtk.Image(icon_name="folder-symbolic"))
        self.reset_button = Gtk.Button(icon_name="edit-undo-symbolic", valign=Gtk.Align.CENTER,
                                       tooltip_text="Use the default location")
        self.reset_button.add_css_class("flat")
        self.reset_button.connect("clicked", lambda *_: self.save_location(self.window.manager.default_destination()))
        self.location.add_suffix(self.reset_button)
        change = Gtk.Button(label="_Change…", use_underline=True, valign=Gtk.Align.CENTER)
        change.connect("clicked", lambda *_: self.choose_location())
        self.location.add_suffix(change)
        apps.add(self.location)

        files = Adw.PreferencesGroup(title="Open files with AppDrop",
                                     description="Double-clicking a file opens its review first. "
                                                 "Nothing installs until you confirm.")
        self.add(files)
        for title, types in (("DEB packages", DEB_TYPES), ("AppImages", APPIMAGE_TYPES)):
            row = common.plain_row(title)
            button = Gtk.Button(label="Make Default", valign=Gtk.Align.CENTER)
            button.connect("clicked", lambda _b, t=types, n=title, r=row: self.make_default(t, n, r))
            row.add_suffix(button)
            row.appdrop_button = button
            row.appdrop_types = types
            files.add(row)
            self._show_default(row)

        look = Adw.PreferencesGroup(title="Appearance")
        self.add(look)
        self.style = Adw.ComboRow(title="Style", model=Gtk.StringList.new([label for _, label, _ in APPEARANCE]))
        self.style.connect("notify::selected", self.on_style)
        look.add(self.style)

        self.system = Adw.PreferencesGroup(title="This computer",
                                           description="What AppDrop can do with the tools installed here.")
        self.add(self.system)
        self.system_rows = []

        privacy = Adw.PreferencesGroup(title="Privacy",
                                       description="AppDrop does not send data anywhere. Its records stay in "
                                                   f"{_home_relative(window.manager.registry.directory)}.")
        self.add(privacy)

    def refresh(self):
        self.loading = True
        manager = self.window.manager

        def load():
            return manager.destination(), manager.registry.get("appearance", "system"), readiness_checks()

        def show(values):
            destination, appearance, checks = values
            self.location.set_subtitle(str(destination))
            self.reset_button.set_visible(destination != manager.default_destination())
            index = next((i for i, (key, _, _) in enumerate(APPEARANCE) if key == appearance), 0)
            self.style.set_selected(index)
            for row in self.system_rows:
                self.system.remove(row)
            self.system_rows = [common.check_row(check) for check in checks]
            for row in self.system_rows:
                self.system.add(row)
            self.loading = False

        self.window.tasks.run(load, show)

    def on_style(self, *_):
        if self.loading:
            return
        key = APPEARANCE[self.style.get_selected()][0]
        apply_appearance(key)
        self.window.tasks.run(lambda: self.window.manager.registry.set("appearance", key), lambda _: None)

    def choose_location(self):
        dialog = Gtk.FileDialog(title="Choose Where to Keep AppImages", modal=True)
        current = Path(self.location.get_subtitle() or str(Path.home()))
        while not current.exists() and current != current.parent:
            current = current.parent
        dialog.set_initial_folder(Gio.File.new_for_path(str(current)))

        def chosen(dialog, result):
            try:
                folder = dialog.select_folder_finish(result)
            except GLib.Error:
                return
            if folder is not None and folder.get_path():
                self.save_location(folder.get_path())

        dialog.select_folder(self.window, None, chosen)

    def save_location(self, path):
        def saved(destination):
            self.location.set_subtitle(str(destination))
            self.reset_button.set_visible(destination != self.window.manager.default_destination())
            self.window.toast("New AppImages will be installed here")

        self.window.tasks.run(lambda: self.window.manager.set_destination(path), saved,
                              lambda error: self.window.toast(str(error)))

    def _show_default(self, row):
        current = None
        for content_type in row.appdrop_types:
            info = Gio.AppInfo.get_default_for_type(content_type, False)
            if info is not None:
                current = info
                break
        if current is not None and current.get_id() == DESKTOP_ID:
            row.set_subtitle("AppDrop opens these files")
            row.appdrop_button.set_visible(False)
        else:
            row.set_subtitle(f"Currently opened with {current.get_display_name()}" if current else
                             "No app is set to open these files")
            row.appdrop_button.set_visible(True)

    def make_default(self, types, name, row):
        app = Gio.DesktopAppInfo.new(DESKTOP_ID)
        if app is None:
            self.window.toast("Install the AppDrop package first so your desktop can find it.")
            return
        try:
            for content_type in types:
                app.set_as_default_for_type(content_type)
        except GLib.Error as error:
            self.window.toast(f"Your desktop couldn't save this: {error.message}")
            return
        self._show_default(row)
        self.window.toast(f"AppDrop now opens {name}")


def _home_relative(path):
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text.startswith(home + "/") else text
