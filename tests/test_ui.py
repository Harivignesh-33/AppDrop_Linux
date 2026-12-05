"""End-to-end tests of the GTK window, driven on a private virtual display.

Run with:
    env -u WAYLAND_DISPLAY GDK_BACKEND=x11 APPDROP_UI_TESTS=1 \\
        xvfb-run -a /usr/bin/python3 -B -m unittest discover -s tests

These tests never run against a real desktop session.
"""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

HEADLESS = (os.environ.get("APPDROP_UI_TESTS") == "1" and not os.environ.get("WAYLAND_DISPLAY")
            and os.environ.get("GDK_BACKEND") == "x11")

try:
    if not HEADLESS:
        raise ImportError
    # A bare test session has no portal backend; waiting for one only adds timeouts.
    os.environ.setdefault("GDK_DEBUG", "no-portals")
    os.environ.setdefault("ADW_DISABLE_PORTAL", "1")
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gio, GLib
except (ImportError, ValueError):
    GLib = None

from fixtures import write_appimage

STATE = None


def setUpModule():
    global STATE
    if GLib is None:
        return
    STATE = tempfile.mkdtemp(prefix="appdrop-ui-")
    os.environ["XDG_STATE_HOME"] = os.path.join(STATE, "state")
    os.environ["XDG_DATA_HOME"] = os.path.join(STATE, "data")


def tearDownModule():
    if STATE:
        shutil.rmtree(STATE, ignore_errors=True)


def wait(condition, timeout=15, message="condition"):
    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"Timed out waiting for {message}" + _debug())
        context.iteration(False)
        time.sleep(0.005)


def settle(seconds=0.2):
    end = time.monotonic() + seconds
    wait(lambda: time.monotonic() > end, seconds + 5)


@unittest.skipIf(GLib is None, "UI tests run only on a virtual display (see module docstring)")
class WindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from appdrop import main
        import platform
        cls.machine = platform.machine()
        cls.app = main.Application()
        cls.app.set_flags(cls.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        cls.app.register(None)
        cls.app.activate()
        wait(lambda: cls.app.get_active_window() is not None, message="window")
        cls.win = cls.app.get_active_window()
        cls.folder = Path(STATE)
        cls.win.manager.registry.set("destination", str(cls.folder / "apps"))
        settle(0.5)

    @classmethod
    def tearDownClass(cls):
        cls.win.destroy()
        cls.app.tasks.shutdown()

    def setUp(self):
        wait(lambda: not self.win.transaction_running, message="idle")
        dialog = self.win.get_visible_dialog()
        if dialog is not None:
            dialog.force_close()
        self.win.install_page.reset()
        self.win.select("install")

    def appimage(self, name, **options):
        machine = {"x86_64": 62, "aarch64": 183}.get(self.machine, 62)
        options.setdefault("machine", machine)
        return write_appimage(self.folder / name, b"payload", **options)

    def review(self, path):
        page = self.win.install_page
        page.open_path(path)
        wait(lambda: page.stack.get_visible_child_name() in ("review", "error"), message="review")
        return page

    # Navigation --------------------------------------------------------------------------------

    def test_every_page_opens_with_matching_title_and_sidebar(self):
        for name, title, _ in __import__("appdrop.ui.window", fromlist=["PAGES"]).PAGES:
            self.win.activate_action("win.page", GLib.Variant.new_string(name))
            settle(0.05)
            self.assertEqual(self.win.stack.get_visible_child_name(), name)
            self.assertEqual(self.win.content.get_title(), title)
            self.assertIs(self.win.sidebar.get_selected_row(), self.win.sidebar_rows[name])

    def test_narrow_window_collapses_navigation(self):
        self.win.set_default_size(420, 640)
        try:
            wait(lambda: self.win.split.get_collapsed(), message="collapsed layout")
        finally:
            self.win.set_default_size(920, 660)
        wait(lambda: not self.win.split.get_collapsed(), message="wide layout")

    # Install ----------------------------------------------------------------------------------

    def test_review_install_open_and_uninstall(self):
        page = self.review(self.appimage("Field_Recorder-3.1.0-x86_64.AppImage"))
        self.assertEqual(page.stack.get_visible_child_name(), "review")
        self.assertEqual(page.name_label.get_text(), "Field Recorder")
        self.assertIn("Version 3.1.0", page.summary_label.get_text())
        self.assertTrue(page.install_button.get_sensitive())

        page.confirm_install()
        wait(lambda: page.stack.get_visible_child_name() == "done", message="install result")
        self.assertFalse(self.win.transaction_running)
        [app] = [row for row in self.win.manager.registry.list_apps() if row["name"] == "Field Recorder"]
        self.assertTrue(Path(app["path"]).exists())

        self.win.select("apps")
        apps = self.win.apps_page
        wait(lambda: any(row.app.get("id") == app["id"] for row in apps.rows), message="app row")
        row = next(row for row in apps.rows if row.app.get("id") == app["id"])
        self.assertEqual(row.section, 0)

        apps.search.set_text("recorder")
        wait(lambda: apps.count.get_text() == "1 app", message="search filter")
        apps.search.set_text("no such app at all")
        wait(lambda: apps.stack.get_visible_child_name() == "empty", message="empty search")
        apps.search.set_text("")

        self.win.uninstall(row.app, row.gicon)
        wait(lambda: isinstance(self.win.get_visible_dialog(), Adw.AlertDialog), message="confirmation")
        alert = self.win.get_visible_dialog()
        self.assertEqual(alert.get_heading(), "Uninstall Field Recorder?")
        settle(0.5)  # Let the dialog finish appearing, as it would before a person can click.
        alert.emit("response", "remove")
        alert.close()
        wait(lambda: not Path(app["path"]).exists(), message="removal")
        wait(lambda: self.win.get_visible_dialog() is None, message="progress sheet to close")
        wait(lambda: not any(r.app.get("id") == app["id"] for r in apps.rows), message="list refresh")

        self.win.select("history")
        history = self.win.history_page
        wait(lambda: history.list.get_first_child() is not None, message="history rows")
        titles = []
        child = history.list.get_first_child()
        while child is not None:
            titles.append(child.get_title())
            child = child.get_next_sibling()
        self.assertIn("Removed Field Recorder", titles)
        self.assertIn("Installed Field Recorder", titles)

    def test_wrong_architecture_disables_install(self):
        page = self.review(self.appimage("Other.AppImage", machine=243))
        self.assertEqual(page.stack.get_visible_child_name(), "review")
        self.assertFalse(page.install_button.get_sensitive())
        self.assertTrue(page.blocked_label.get_visible())
        page.confirm_install()
        settle(0.1)
        self.assertEqual(page.stack.get_visible_child_name(), "review")

    def test_unsupported_file_shows_an_explanation(self):
        text = self.folder / "readme.txt"
        text.write_text("hello")
        page = self.review(text)
        self.assertEqual(page.stack.get_visible_child_name(), "error")

    def test_names_are_never_parsed_as_markup(self):
        page = self.review(self.appimage("R&D <Tools>.AppImage"))
        self.assertEqual(page.name_label.get_text(), "R&D <Tools>")

    def test_closing_during_a_transaction_is_refused(self):
        self.win.begin_transaction("Installing Example")
        try:
            self.win.close()
            settle(0.1)
            self.assertTrue(self.win.get_visible())
            self.assertIsInstance(self.win.get_visible_dialog(), Adw.AlertDialog)
            self.win.open_file(Gio.File.new_for_path(str(self.appimage("Blocked.AppImage"))))
            settle(0.1)
            self.assertEqual(self.win.install_page.stack.get_visible_child_name(), "empty")
        finally:
            self.win.end_transaction()

    # Memory -----------------------------------------------------------------------------------

    def load_apps(self):
        self.win.select("apps")
        apps = self.win.apps_page
        wait(lambda: apps.loaded and not apps.loading and apps.rows, message="apps")
        return apps

    def test_refresh_keeps_unchanged_rows(self):
        apps = self.load_apps()
        before = {row.key: row for row in apps.rows}
        apps.refresh()
        wait(lambda: not apps.loading, message="refresh")
        self.assertTrue(all(before.get(row.key) is row for row in apps.rows))

    def test_closed_details_sheet_is_freed(self):
        import gc
        import weakref
        apps = self.load_apps()
        apps.show_details(apps.rows[0])
        wait(lambda: self.win.get_visible_dialog() is not None, message="details")
        sheet = weakref.ref(self.win.get_visible_dialog())
        settle(0.4)
        sheet().force_close()
        settle(0.4)
        gc.collect()
        self.assertIsNone(sheet())

    def test_history_logs_are_built_only_when_expanded(self):
        registry = self.win.manager.registry
        registry.finish(registry.begin("Install", "Log Sample"), "Failed", "line one\nline two")
        self.win.select("history")
        history = self.win.history_page
        wait(lambda: history.list.get_first_child() is not None, message="history rows")
        row = history.list.get_first_child()
        self.assertFalse(getattr(row, "appdrop_loaded", False))
        row.set_expanded(True)
        self.assertTrue(row.appdrop_loaded)
        self.win.select("install")
        self.assertIsNone(history.list.get_first_child())

    # Settings ---------------------------------------------------------------------------------

    def test_settings_change_location_and_appearance(self):
        self.win.select("settings")
        settings = self.win.settings_page
        wait(lambda: not settings.loading and settings.location.get_subtitle(), message="settings")
        target = self.folder / "elsewhere"
        settings.save_location(target)
        wait(lambda: settings.location.get_subtitle() == str(target), message="location saved")
        self.assertEqual(self.win.manager.destination(), target)
        settings.style.set_selected(2)
        wait(lambda: self.win.manager.registry.get("appearance", "") == "dark", message="appearance saved")
        self.assertEqual(Adw.StyleManager.get_default().get_color_scheme(), Adw.ColorScheme.FORCE_DARK)
        settings.style.set_selected(0)
        settings.save_location(self.folder / "apps")
        wait(lambda: self.win.manager.destination() == self.folder / "apps", message="location restored")


def _debug():
    """Describe the window state when a wait times out."""
    from gi.repository import Gtk
    window = Gtk.Window.list_toplevels()
    names = []
    for item in window:
        page = getattr(item, "install_page", None)
        if page is not None:
            dialog = item.get_visible_dialog()
            names.append(f" install={page.stack.get_visible_child_name()} "
                         f"running={item.transaction_running} dialog={dialog and dialog.get_title()}")
    return "".join(names)


if __name__ == "__main__":
    unittest.main()
