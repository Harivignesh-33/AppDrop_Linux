"""AppDrop application entry point."""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from appdrop.services import memory

memory.limit_arenas()  # Before GTK and the worker pools start their threads.

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from appdrop import __version__  # noqa: E402
from appdrop.ui.settings import apply_appearance  # noqa: E402
from appdrop.ui.window import Window  # noqa: E402

APP_ID = "io.github.appdrop.AppDrop"
REPOSITORY = "https://github.com/Harivignesh-33/AppDrop_Linux"


class Tasks:
    """Run blocking work off the GTK main thread and deliver results on it.

    Package transactions and registry access share one serial worker, so installs,
    removals and inventory reads never overlap. Slow read-only lookups (package icons,
    launching) use a separate pool so they never delay a transaction.
    """

    def __init__(self):
        self.serial = ThreadPoolExecutor(max_workers=1, thread_name_prefix="appdrop-serial")
        self.lookups = ThreadPoolExecutor(max_workers=2, thread_name_prefix="appdrop-lookup")

    def run(self, work, done, failed=None):
        return self._submit(self.serial, work, done, failed)

    def lookup(self, work, done, failed=None):
        return self._submit(self.lookups, work, done, failed)

    def _submit(self, pool, work, done, failed):
        future = pool.submit(work)
        # Default priority: results must not wait behind redraws of a spinner or progress bar.
        future.add_done_callback(lambda result: GLib.idle_add(
            self._deliver, result, done, failed, priority=GLib.PRIORITY_DEFAULT))
        return future

    @staticmethod
    def _deliver(future, done, failed):
        try:
            value = future.result()
        except Exception as error:  # Reported to the user; never crash the main loop.
            if failed is not None:
                failed(error)
            else:
                print(f"AppDrop: {error}", file=sys.stderr)
            return False
        done(value)
        return False

    def shutdown(self):
        self.lookups.shutdown(wait=False, cancel_futures=True)
        self.serial.shutdown(wait=True)


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.tasks = Tasks()
        self.recovered = False

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name("AppDrop")
        display = Gdk.Display.get_default()
        css = Gtk.CssProvider()
        css.load_from_path(str(Path(__file__).parent / "ui" / "style.css"))
        Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        source_icons = Path(__file__).resolve().parent.parent / "data" / "icons"
        if source_icons.is_dir():
            Gtk.IconTheme.get_for_display(display).add_search_path(str(source_icons))
        Gtk.Window.set_default_icon_name(APP_ID)

        for name, callback in (("quit", lambda *_: self.quit_when_idle()), ("about", lambda *_: self.about())):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        for action, accels in (
            ("app.quit", ["<Control>q"]), ("win.open", ["<Control>o"]),
            ("win.search", ["<Control>f"]), ("win.refresh", ["F5"]),
            ("win.show-help-overlay", ["<Control>question"]),
            ("win.page::install", ["<Control>1"]), ("win.page::apps", ["<Control>2"]),
            ("win.page::history", ["<Control>3"]), ("win.page::settings", ["<Control>4", "<Control>comma"]),
        ):
            self.set_accels_for_action(action, accels)

    def window(self):
        window = self.get_active_window()
        if window is None:
            window = Window(self)
            self._load_preferences(window)
        return window

    def _load_preferences(self, window):
        if self.recovered:
            return
        self.recovered = True
        manager = window.manager
        self.tasks.run(lambda: manager.registry.get("appearance", "system"), apply_appearance)

        def recovered(report):
            if report["interrupted"]:
                count = report["interrupted"]
                window.toast(f"{count} unfinished {'operation was' if count == 1 else 'operations were'} "
                             "interrupted last time. See History.", timeout=6)

        self.tasks.run(manager.recover, recovered)

    def do_activate(self):
        self.window().present()

    def do_open(self, files, _count, _hint):
        window = self.window()
        window.present()
        if len(files) > 1:
            window.toast("Open one app at a time. Showing the first one.")
        if files:
            # Startup recovery is queued first on the serial worker, so it finishes before inspection.
            window.open_file(files[0])

    def quit_when_idle(self):
        window = self.get_active_window()
        if window is not None and window.transaction_running:
            window.close()  # Shows the explanation instead of quitting mid-transaction.
            return
        self.quit()

    def about(self):
        dialog = Adw.AboutDialog(
            application_name="AppDrop", application_icon=APP_ID, version=__version__,
            developer_name="Harivignesh K", website=REPOSITORY, issue_url=f"{REPOSITORY}/issues",
            copyright="© 2026 Harivignesh K",
            comments="Review, install, open and remove AppImages and DEB packages — "
                     "with clear storage estimates and no surprises.",
            license_type=Gtk.License.CUSTOM,
            license="Official releases are free to install and run for personal or commercial use. "
                    "Source reuse and redistribution require prior written permission. "
                    "See the AppDrop Software License in the repository for details.",
        )
        dialog.present(self.get_active_window())


def main():
    if os.geteuid() == 0:
        print("Run AppDrop as your desktop user. System transactions request authorization when needed.",
              file=sys.stderr)
        return 1
    application = Application()
    try:
        return application.run(sys.argv)
    finally:
        application.tasks.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
