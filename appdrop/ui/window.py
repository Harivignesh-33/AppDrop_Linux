"""Main window: adaptive sidebar navigation, toasts, drag-and-drop and transactions."""

import time

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from appdrop.services import memory
from appdrop.services.manager import Manager
from appdrop.ui import common
from appdrop.ui.apps import AppsPage
from appdrop.ui.history import HistoryPage
from appdrop.ui.install import InstallPage
from appdrop.ui.settings import SettingsPage

MIN_SHEET_SECONDS = 0.8
RELEASE_DELAY_SECONDS = 2

PAGES = (
    ("install", "Install", "folder-download-symbolic"),
    ("apps", "Installed Apps", "view-app-grid-symbolic"),
    ("history", "History", "document-open-recent-symbolic"),
    ("settings", "Settings", "emblem-system-symbolic"),
)


class Window(Adw.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="AppDrop", default_width=920, default_height=660,
                         width_request=360, height_request=420)
        self.manager = Manager()
        self.tasks = application.tasks
        self.transaction_label = None
        self.apps_stale = True
        self.release_source = None
        self._pages = {}

        self.toasts = Adw.ToastOverlay()
        overlay = Gtk.Overlay(child=self.toasts)
        self.set_content(overlay)
        self.drop_overlay = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, visible=False,
                                    can_target=False, valign=Gtk.Align.FILL, halign=Gtk.Align.FILL)
        self.drop_overlay.add_css_class("drop-overlay")
        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER, vexpand=True)
        center.append(Gtk.Image(icon_name="folder-download-symbolic", pixel_size=64))
        drop_label = Gtk.Label(label="Drop to review")
        drop_label.add_css_class("title-1")
        center.append(drop_label)
        self.drop_overlay.append(center)
        overlay.add_overlay(self.drop_overlay)

        self.split = Adw.NavigationSplitView(min_sidebar_width=200, max_sidebar_width=240,
                                             sidebar_width_fraction=0.24)
        self.toasts.set_child(self.split)

        sidebar_toolbar = Adw.ToolbarView()
        sidebar_header = Adw.HeaderBar()
        menu = Gio.Menu()
        section = Gio.Menu()
        section.append("_Open File…", "win.open")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append("_Keyboard Shortcuts", "win.show-help-overlay")
        section.append("_About AppDrop", "app.about")
        menu.append_section(None, section)
        sidebar_header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                               primary=True, tooltip_text="Main Menu"))
        sidebar_toolbar.add_top_bar(sidebar_header)
        self.sidebar = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar.add_css_class("navigation-sidebar")
        self.sidebar.update_property([Gtk.AccessibleProperty.LABEL], ["Sections"])
        self.sidebar_rows = {}
        for name, title, icon in PAGES:
            box = Gtk.Box(spacing=12, margin_top=2, margin_bottom=2)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=title, xalign=0, hexpand=True))
            row = Gtk.ListBoxRow(child=box)
            row.page_name = name
            self.sidebar.append(row)
            self.sidebar_rows[name] = row
        self.sidebar.connect("row-activated", lambda _l, row: self.select(row.page_name))
        sidebar_toolbar.set_content(Gtk.ScrolledWindow(child=self.sidebar,
                                                       hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.split.set_sidebar(Adw.NavigationPage(title="AppDrop", child=sidebar_toolbar, tag="sidebar"))

        content_toolbar = Adw.ToolbarView()
        content_toolbar.add_top_bar(Adw.HeaderBar())
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=150)
        content_toolbar.set_content(self.stack)
        self.content = Adw.NavigationPage(title="Install", child=content_toolbar, tag="content")
        self.split.set_content(self.content)

        # Only the Install page is built at startup; the others on first visit.
        for name, title, _ in PAGES:
            self.stack.add_titled(Gtk.Box(), name, title)
        self.install_page = self._page("install")

        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 640sp"))
        breakpoint.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(breakpoint)

        target = Gtk.DropTarget.new(Gdk.FileList.__gtype__, Gdk.DragAction.COPY)
        target.connect("enter", self._drag_enter)
        target.connect("leave", self._drag_leave)
        target.connect("drop", self._on_drop)
        overlay.add_controller(target)

        self._add_actions()
        self.connect("close-request", self._on_close)
        self.select("install", show_content=False)

    # Navigation -------------------------------------------------------------------------------

    def _add_actions(self):
        def action(name, callback, parameter=None):
            item = Gio.SimpleAction.new(name, GLib.VariantType.new(parameter) if parameter else None)
            item.connect("activate", callback)
            self.add_action(item)

        action("open", lambda *_: self.choose_file())
        action("page", lambda _a, value: self.select(value.get_string()), "s")
        action("search", lambda *_: (self.select("apps"), self.apps_page.focus_search()))
        action("refresh", lambda *_: self.select("apps") or self.apps_page.refresh())
        action("show-help-overlay", lambda *_: self.show_shortcuts())

    _FACTORIES = {"install": InstallPage, "apps": AppsPage, "history": HistoryPage, "settings": SettingsPage}

    def _page(self, name):
        page = self._pages.get(name)
        if page is None:
            page = self._pages[name] = self._FACTORIES[name](self)
            placeholder = self.stack.get_child_by_name(name)
            title = self.stack.get_page(placeholder).get_title()
            self.stack.remove(placeholder)
            self.stack.add_titled(page, name, title)
        return page

    @property
    def apps_page(self):
        return self._page("apps")

    @property
    def history_page(self):
        return self._page("history")

    @property
    def settings_page(self):
        return self._page("settings")

    def schedule_release(self):
        """Return freed memory to the system once the app has been idle for a moment."""
        if self.release_source is not None:
            GLib.source_remove(self.release_source)

        def release():
            self.release_source = None
            memory.release()
            return False

        self.release_source = GLib.timeout_add_seconds(RELEASE_DELAY_SECONDS, release)

    def show_shortcuts(self):
        """Build the shortcuts window on first use; most sessions never open it."""
        builder = Gtk.Builder.new_from_string(SHORTCUTS_UI, -1)
        shortcuts = builder.get_object("help_overlay")
        shortcuts.set_transient_for(self)
        shortcuts.present()

    def select(self, name, show_content=True):
        previous = self.stack.get_visible_child_name()
        if previous == "history" and name != "history" and "history" in self._pages:
            self.history_page.unload()
        self._page(name)
        self.stack.set_visible_child_name(name)
        self.content.set_title(dict((page, title) for page, title, _ in PAGES)[name])
        self.sidebar.select_row(self.sidebar_rows[name])
        if show_content:
            self.split.set_show_content(True)
        if name == "apps" and self.apps_stale:
            self.apps_stale = False
            self.apps_page.refresh()
        elif name == "history":
            self.history_page.refresh()
        elif name == "settings":
            self.settings_page.refresh()
        self.schedule_release()

    def inventory_changed(self):
        self.schedule_release()
        if self.stack.get_visible_child_name() == "apps":
            self.apps_page.refresh()
        else:
            self.apps_stale = True

    # Feedback ---------------------------------------------------------------------------------

    def toast(self, message, timeout=4):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=timeout))

    def alert(self, heading, body):
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response("close", "_Close")
        dialog.present(self)

    def notifier(self, callback):
        """Return a thread-safe function that forwards worker messages to the main loop."""
        return lambda message: GLib.idle_add(callback, message, priority=GLib.PRIORITY_DEFAULT)

    # Opening files ----------------------------------------------------------------------------

    def choose_file(self):
        if self.transaction_running:
            self.toast("Wait for the current installation or removal to finish.")
            return
        filters = Gio.ListStore.new(Gtk.FileFilter)
        packages = Gtk.FileFilter(name="Apps (AppImage, DEB)")
        for pattern in ("*.AppImage", "*.appimage", "*.deb"):
            packages.add_pattern(pattern)
        for mime in ("application/vnd.appimage", "application/x-iso9660-appimage",
                     "application/vnd.debian.binary-package"):
            packages.add_mime_type(mime)
        everything = Gtk.FileFilter(name="All files")
        everything.add_pattern("*")
        filters.append(packages)
        filters.append(everything)
        dialog = Gtk.FileDialog(title="Choose an App to Install", filters=filters, default_filter=packages,
                                modal=True)
        downloads = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        if downloads:
            dialog.set_initial_folder(Gio.File.new_for_path(downloads))
        dialog.open(self, None, self._on_chosen)

    def _on_chosen(self, dialog, result):
        try:
            file = dialog.open_finish(result)
        except GLib.Error as error:
            if not error.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED):
                self.toast(error.message)
            return
        self.open_file(file)

    def open_file(self, file):
        path = file.get_path()
        if path is None:
            self.alert("Can't open this file", "Choose a file stored on this computer. "
                                               "Files on network locations need to be downloaded first.")
            return
        self.select("install")
        self.install_page.open_path(path)

    def _drag_enter(self, *_):
        if self.transaction_running:
            return 0
        self.drop_overlay.set_visible(True)
        return Gdk.DragAction.COPY

    def _drag_leave(self, *_):
        self.drop_overlay.set_visible(False)

    def _on_drop(self, _target, files, _x, _y):
        self.drop_overlay.set_visible(False)
        files = files.get_files()
        if not files or self.transaction_running:
            return False
        if len(files) > 1:
            self.toast("Drop one app at a time. Showing the first one.")
        self.open_file(files[0])
        return True

    # Transactions -----------------------------------------------------------------------------

    @property
    def transaction_running(self):
        return self.transaction_label is not None

    def begin_transaction(self, label):
        self.transaction_label = label
        self.lookup_action("open").set_enabled(False)

    def end_transaction(self):
        self.transaction_label = None
        self.lookup_action("open").set_enabled(True)

    def _on_close(self, _window):
        if not self.transaction_running:
            return False
        dialog = Adw.AlertDialog(
            heading=f"{self.transaction_label} is still running",
            body="Closing now could leave the app half-installed. AppDrop will finish first; "
                 "you can close the window when it's done.")
        dialog.add_response("wait", "_Keep Waiting")
        dialog.present(self)
        return True

    # App actions ------------------------------------------------------------------------------

    def launch(self, app):
        name = app["name"]

        def start(target):
            if app["format"] == "AppImage" and not app.get("desktop"):
                self.tasks.lookup(lambda: self.manager.start_appimage(target),
                                  lambda _: self.toast(f"Opened {name}"),
                                  lambda error: self.alert(f"Couldn't open {name}", str(error)))
                return
            launcher = Gio.DesktopAppInfo.new_from_filename(str(target))
            try:
                if launcher is None:
                    raise GLib.Error("The launcher file is missing or invalid.")
                launcher.launch([], self.get_display().get_app_launch_context())
            except GLib.Error as error:
                self.alert(f"Couldn't open {name}", error.message)
                return
            self.toast(f"Opened {name}")

        self.tasks.lookup(lambda: self.manager.launch_target(app), start,
                          lambda error: self.alert(f"Couldn't open {name}", str(error)))

    def launch_installed(self, result):
        def find():
            for app, state in self.manager.inventory():
                if app["id"] == result.get("id") and state == "Available":
                    return app
            return None

        def found(app):
            if app is None:
                self.toast("Open it from your applications menu.")
            else:
                self.launch(app)

        self.tasks.run(find, found)

    def uninstall(self, app, gicon):
        if self.transaction_running:
            self.toast("Wait for the current installation or removal to finish.")
            return
        name = app["name"]
        self.tasks.run(lambda: self.manager.removal_review(app),
                       lambda plan: self._confirm_uninstall(app, gicon, plan),
                       lambda error: self.alert(f"Can't uninstall {name}", str(error)))

    def _confirm_uninstall(self, app, gicon, plan):
        dialog = Adw.AlertDialog(heading=f"Uninstall {app['name']}?", body=plan.summary)
        dialog.add_response("cancel", "_Cancel")
        dialog.add_response("remove", "_Uninstall")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        chosen = []
        dialog.connect("response", lambda _d, response: chosen.append(response))
        # Start only once the alert is gone: stacking the progress sheet on a closing alert
        # can leave the alert stuck open in Libadwaita 1.5.
        dialog.connect("closed", lambda _d: "remove" in chosen and self._run_uninstall(app, gicon))
        dialog.present(self)

    def _run_uninstall(self, app, gicon):
        name = app["name"]
        sheet = Adw.Dialog(title=f"Uninstalling {name}", content_width=440, can_close=False)
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar(show_title=False, show_end_title_buttons=False))
        view = common.TransactionView()
        toolbar.set_content(view)
        sheet.set_child(toolbar)
        icon = Gtk.Image(paintable=common.paintable_for_gicon(self, gicon, 64), pixel_size=64)
        view.start(f"Uninstalling {name}", icon,
                   "Waiting for authorization…" if app["format"] == "DEB" else "Removing…")
        sheet.present(self)
        shown = time.monotonic()
        self.begin_transaction(f"Uninstalling {name}")

        def finished(result):
            view.stop()
            self.end_transaction()
            view.push("Done")
            view.progress.set_fraction(1)
            self.toast(result["message"])
            self.inventory_changed()
            # Keep the sheet up long enough to read, and never close it mid-animation,
            # which Libadwaita 1.5 can ignore.
            delay = max(0, MIN_SHEET_SECONDS - (time.monotonic() - shown))
            GLib.timeout_add(int(delay * 1000), lambda: sheet.force_close() and False)

        def failed(error):
            view.stop()
            self.end_transaction()
            sheet.set_can_close(True)
            toolbar.set_content(common.status_page(
                "dialog-error-symbolic", f"{name} wasn't removed",
                f"{error}\n\nThe package manager output is saved in History.",
                _close_button(sheet)))
            toolbar.add_top_bar(Adw.HeaderBar(show_title=False))
            self.inventory_changed()

        self.tasks.run(lambda: self.manager.remove(app, self.notifier(view.push)), finished, failed)


def _close_button(dialog):
    button = common.pill_button("_Close")
    button.set_halign(Gtk.Align.CENTER)
    # Look the dialog up when clicked; capturing it in a closure would keep it alive forever.
    button.connect("clicked", lambda clicked: clicked.get_ancestor(Adw.Dialog).close())
    return button


SHORTCUTS_UI = """
<interface>
  <object class="GtkShortcutsWindow" id="help_overlay">
    <property name="modal">True</property>
    <child>
      <object class="GtkShortcutsSection">
        <property name="section-name">shortcuts</property>
        <child>
          <object class="GtkShortcutsGroup">
            <property name="title">General</property>
            <child><object class="GtkShortcutsShortcut">
              <property name="title">Open a file to install</property>
              <property name="accelerator">&lt;Control&gt;o</property></object></child>
            <child><object class="GtkShortcutsShortcut">
              <property name="title">Keyboard shortcuts</property>
              <property name="accelerator">&lt;Control&gt;question</property></object></child>
            <child><object class="GtkShortcutsShortcut">
              <property name="title">Quit</property>
              <property name="accelerator">&lt;Control&gt;q</property></object></child>
          </object>
        </child>
        <child>
          <object class="GtkShortcutsGroup">
            <property name="title">Navigation</property>
            <child><object class="GtkShortcutsShortcut">
              <property name="title">Install</property>
              <property name="accelerator">&lt;Control&gt;1</property></object></child>
            <child><object class="GtkShortcutsShortcut">
              <property name="title">Installed Apps</property>
              <property name="accelerator">&lt;Control&gt;2</property></object></child>
            <child><object class="GtkShortcutsShortcut">
              <property name="title">History</property>
              <property name="accelerator">&lt;Control&gt;3</property></object></child>
            <child><object class="GtkShortcutsShortcut">
              <property name="title">Settings</property>
              <property name="accelerator">&lt;Control&gt;comma</property></object></child>
          </object>
        </child>
        <child>
          <object class="GtkShortcutsGroup">
            <property name="title">Installed Apps</property>
            <child><object class="GtkShortcutsShortcut">
              <property name="title">Search apps</property>
              <property name="accelerator">&lt;Control&gt;f</property></object></child>
            <child><object class="GtkShortcutsShortcut">
              <property name="title">Refresh the list</property>
              <property name="accelerator">F5</property></object></child>
          </object>
        </child>
      </object>
    </child>
  </object>
</interface>
"""
