"""Install page: choose a package, review it, install it, and see the verified result."""

from pathlib import Path

from gi.repository import Adw, Gdk, GObject, Gtk, Pango

from appdrop.backends import deb
from appdrop.services.units import format_size
from appdrop.ui import common

DRAG_TOKEN = "appdrop-install"


class InstallPage(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.review = None
        self.result = None
        self.identity_request = 0
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                               transition_duration=160, vexpand=True)
        self.append(self.stack)
        self.stack.add_named(self._build_empty(), "empty")
        self.stack.add_named(self._build_loading(), "loading")
        self.error_slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.stack.add_named(self.error_slot, "error")
        self.stack.add_named(self._build_review(), "review")
        self.transaction = common.TransactionView()
        clamp = Adw.Clamp(maximum_size=520, child=self.transaction)
        self.stack.add_named(clamp, "progress")
        self.done_slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.stack.add_named(self.done_slot, "done")
        self.stack.set_visible_child_name("empty")

    # Empty state -----------------------------------------------------------------------------

    def _build_empty(self):
        clamp = Adw.Clamp(maximum_size=560, valign=Gtk.Align.CENTER, vexpand=True,
                          margin_top=24, margin_bottom=24, margin_start=16, margin_end=16)
        zone = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        zone.add_css_class("drop-zone")
        clamp.set_child(zone)
        self.drop_zone = zone
        icon = Gtk.Image(icon_name="folder-download-symbolic", pixel_size=64, margin_bottom=8)
        icon.add_css_class("dim-label")
        zone.append(icon)
        title = Gtk.Label(label="Drop an app here to install it", wrap=True,
                          justify=Gtk.Justification.CENTER)
        title.add_css_class("title-2")
        zone.append(title)
        subtitle = Gtk.Label(label="AppImage and DEB files are supported. Nothing is installed until you confirm.",
                             wrap=True, justify=Gtk.Justification.CENTER)
        subtitle.add_css_class("dim-label")
        zone.append(subtitle)
        choose = common.pill_button("_Choose File…", "suggested-action")
        choose.set_halign(Gtk.Align.CENTER)
        choose.set_margin_top(12)
        choose.set_action_name("win.open")
        zone.append(choose)
        hint = Gtk.Label(label="or press Ctrl+O")
        hint.add_css_class("caption")
        hint.add_css_class("dim-label")
        zone.append(hint)
        return clamp

    def set_drag_hover(self, hovering):
        if hovering:
            self.drop_zone.add_css_class("drag-hover")
        else:
            self.drop_zone.remove_css_class("drag-hover")

    def _build_loading(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, valign=Gtk.Align.CENTER)
        spinner = Gtk.Spinner(spinning=True, width_request=32, height_request=32, halign=Gtk.Align.CENTER)
        box.append(spinner)
        self.loading_label = Gtk.Label(label="Reading package…")
        self.loading_label.add_css_class("title-4")
        box.append(self.loading_label)
        detail = Gtk.Label(label="AppDrop inspects the file without running it.")
        detail.add_css_class("dim-label")
        box.append(detail)
        return box

    # Review ----------------------------------------------------------------------------------

    def _build_review(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        outer.append(scroll)
        clamp = Adw.Clamp(maximum_size=680, margin_top=24, margin_bottom=24, margin_start=16, margin_end=16)
        scroll.set_child(clamp)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        clamp.set_child(page)

        hero = Gtk.Box(spacing=20, halign=Gtk.Align.CENTER)
        page.append(hero)
        self.icon_frame = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.icon_frame.add_css_class("app-icon-frame")
        self.icon_frame.set_cursor(Gdk.Cursor.new_from_name("grab"))
        self.icon_frame.set_tooltip_text("Drag onto the destination to install")
        hero.append(self.icon_frame)
        source = Gtk.DragSource(actions=Gdk.DragAction.COPY)
        source.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(
            GObject.Value(str, DRAG_TOKEN)))
        source.connect("drag-begin", self._on_drag_begin)
        self.icon_frame.add_controller(source)

        arrow = Gtk.Image(icon_name="go-next-symbolic", pixel_size=32, valign=Gtk.Align.CENTER)
        arrow.add_css_class("flow-arrow")
        hero.append(arrow)

        destination = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        hero.append(destination)
        self.destination_frame = Gtk.Box(halign=Gtk.Align.CENTER)
        self.destination_frame.add_css_class("destination-frame")
        self.destination_icon = Gtk.Image(pixel_size=64)
        self.destination_frame.append(self.destination_icon)
        destination.append(self.destination_frame)
        self.destination_label = Gtk.Label()
        self.destination_label.add_css_class("caption-heading")
        destination.append(self.destination_label)
        drop = Gtk.DropTarget.new(str, Gdk.DragAction.COPY)
        drop.connect("enter", lambda *_: self.destination_frame.add_css_class("drag-hover") or Gdk.DragAction.COPY)
        drop.connect("leave", lambda *_: self.destination_frame.remove_css_class("drag-hover"))
        drop.connect("drop", self._on_destination_drop)
        self.destination_frame.add_controller(drop)

        identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.append(identity)
        self.name_label = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.name_label.add_css_class("title-1")
        identity.append(self.name_label)
        self.summary_label = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.summary_label.add_css_class("dim-label")
        identity.append(self.summary_label)
        self.comment_label = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=60)
        identity.append(self.comment_label)

        self.storage = common.StorageCard()
        page.append(self.storage)

        self.checks_group = Adw.PreferencesGroup(title="Before you install")
        page.append(self.checks_group)
        self.changes_group = Adw.PreferencesGroup(title="Package changes")
        page.append(self.changes_group)
        self.details_group = Adw.PreferencesGroup(title="Details")
        page.append(self.details_group)

        bar = Gtk.ActionBar()
        outer.append(bar)
        cancel = Gtk.Button(label="_Cancel", use_underline=True)
        cancel.connect("clicked", lambda *_: self.reset())
        bar.pack_start(cancel)
        self.install_button = Gtk.Button(label="_Install", use_underline=True)
        self.install_button.add_css_class("suggested-action")
        self.install_button.connect("clicked", lambda *_: self.confirm_install())
        bar.pack_end(self.install_button)
        self.blocked_label = Gtk.Label(ellipsize=Pango.EllipsizeMode.END)
        self.blocked_label.add_css_class("error")
        self.blocked_label.add_css_class("caption")
        bar.pack_end(self.blocked_label)
        return outer

    def _on_drag_begin(self, source, _drag):
        paintable = Gtk.WidgetPaintable.new(self.icon_frame.get_first_child())
        source.set_icon(paintable, 48, 48)

    def _on_destination_drop(self, _target, value, _x, _y):
        self.destination_frame.remove_css_class("drag-hover")
        if value == DRAG_TOKEN and self.review is not None:
            self.confirm_install()
            return True
        return False

    # Flow ------------------------------------------------------------------------------------

    @property
    def busy(self):
        return self.stack.get_visible_child_name() in ("loading", "progress")

    def reset(self):
        self.review = None
        self.result = None
        self.identity_request += 1
        self.stack.set_visible_child_name("empty")
        # Free the previous package's icon, rows and result page.
        common.clear_box(self.icon_frame)
        common.clear_box(self.done_slot)
        common.clear_box(self.error_slot)
        for group in (self.checks_group, self.changes_group, self.details_group):
            _fill_group(group, [])
        self.window.schedule_release()

    def open_path(self, path):
        if self.window.transaction_running:
            self.window.toast("Wait for the current installation or removal to finish.")
            return
        path = Path(path)
        self.review = None
        self.identity_request += 1
        self.loading_label.set_text(f"Reading {path.name}…")
        self.stack.set_visible_child_name("loading")
        self.window.tasks.run(lambda: self.window.manager.inspect(path), self.show_review,
                              lambda error: self.show_error(path, error))

    def show_error(self, path, error):
        common.clear_box(self.error_slot)
        choose = common.pill_button("_Choose Another File…", "suggested-action")
        choose.set_halign(Gtk.Align.CENTER)
        choose.set_action_name("win.open")
        message = str(error) if isinstance(error, (ValueError, OSError)) else f"Unexpected error: {error}"
        if isinstance(error, FileNotFoundError):
            message = "The file was moved or deleted."
        elif isinstance(error, PermissionError):
            message = "AppDrop does not have permission to read this file."
        page = common.status_page("dialog-warning-symbolic", f"Can't install {path.name}", message, choose)
        self.error_slot.append(page)
        self.stack.set_visible_child_name("error")

    def show_review(self, review):
        self.review = review
        package = review.package
        is_deb = review.format == "DEB"
        texture = common.texture_from_bytes(review.icon)
        self._set_icon(texture)
        self.name_label.set_text(review.name)
        parts = [f"Version {review.version}" if review.version else None, review.format,
                 format_size(package.size)]
        self.summary_label.set_text(" · ".join(part for part in parts if part))
        comment = review.comment if review.comment and review.comment.casefold() != review.name.casefold() else ""
        self.comment_label.set_text(comment)
        self.comment_label.set_visible(bool(comment))
        if is_deb:
            self.destination_icon.set_from_icon_name("drive-harddisk-system-symbolic")
            self.destination_label.set_text("System")
            self.storage.show("Storage · System volume (/usr)", package.capacity, package.free,
                              package.installed_size,
                              "Estimate from the package. Dependencies and APT's download cache can use more space.",
                              estimate=True)
        else:
            self.destination_icon.set_from_icon_name("folder-symbolic")
            self.destination_label.set_text("Applications")
            self.storage.show(f"Storage · {_short_path(package.destination)}", package.capacity,
                              package.free, package.size,
                              "AppDrop keeps a copy of the AppImage. Your download is not changed.")

        _fill_group(self.checks_group, [common.check_row(check) for check in review.checks])
        changes = [deb.parse_change(line) for line in getattr(package, "changes", ())]
        changes = [change for change in changes if change]
        self.changes_group.set_visible(bool(changes))
        if changes:
            self.changes_group.set_description(
                f"APT simulated this transaction. {len(changes)} "
                f"{'package' if len(changes) == 1 else 'packages'} will be installed.")
            _fill_group(self.changes_group, [_change_row(name, version, name.split(':')[0] == package.name)
                                             for name, version in changes])
        rows = [common.info_row("File", str(package.path))]
        if is_deb:
            rows += [common.info_row("Package", package.package),
                     common.info_row("Section", package.section),
                     common.info_row("Maintainer", package.maintainer)]
            if package.homepage:
                rows.append(common.info_row("Homepage", package.homepage))
            rows.append(common.info_row("Installs to", "System-wide (all users)"))
        else:
            rows += [common.info_row("Architecture", package.architecture),
                     common.info_row("Format", f"AppImage type {package.image_type}"),
                     common.info_row("Installs to", str(package.destination / package.path.name)),
                     common.info_row("Available to", "Your account only")]
        _fill_group(self.details_group, rows)

        blocked = review.blocked
        self.install_button.set_sensitive(not blocked)
        self.install_button.set_tooltip_text("Resolve the blocked checks first" if blocked else None)
        self.blocked_label.set_text("Can't install — see the checks above" if blocked else "")
        self.blocked_label.set_visible(blocked)
        self.stack.set_visible_child_name("review")
        if not blocked:
            self.install_button.grab_focus()
        if is_deb:
            self._load_deb_identity(review)

    def _set_icon(self, texture):
        common.clear_box(self.icon_frame)
        fallback = "application-x-deb" if self.review and self.review.format == "DEB" else "application-x-executable"
        self.icon_frame.append(common.app_image(64, texture, fallback=fallback))

    def _load_deb_identity(self, review):
        self.identity_request += 1
        request = self.identity_request

        def apply(identity):
            if request != self.identity_request or self.review is not review:
                return
            if identity.icon:
                review.icon, review.icon_type = identity.icon, identity.icon_type
                self._set_icon(common.texture_from_bytes(identity.icon))
            if identity.name and identity.name.casefold() != review.name.casefold():
                self.name_label.set_text(identity.name)
                self.summary_label.set_text(f"{review.name} · {self.summary_label.get_text()}")
            if identity.comment and not review.comment:
                self.comment_label.set_text(identity.comment)
                self.comment_label.set_visible(True)

        self.window.tasks.lookup(lambda: self.window.manager.deb_identity(review), apply)

    def confirm_install(self):
        review = self.review
        if review is None or review.blocked or self.busy:
            return
        if self.window.transaction_running:
            self.window.toast("Wait for the current installation or removal to finish.")
            return
        if review.format != "DEB":
            self.start_install()
            return
        dialog = Adw.AlertDialog(
            heading=f"Install {self.name_label.get_text()}?",
            body=("This package installs system-wide and can run setup scripts with administrator "
                  "rights. Install it only if you trust where it came from.\n\n"
                  "You'll be asked for your password next."),
        )
        dialog.add_response("cancel", "_Cancel")
        dialog.add_response("install", "_Install")
        dialog.set_response_appearance("install", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("install")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, response: response == "install" and self.start_install())
        dialog.present(self.window)

    def start_install(self):
        review = self.review
        name = self.name_label.get_text()
        texture = common.texture_from_bytes(review.icon)
        fallback = "application-x-deb" if review.format == "DEB" else "application-x-executable"
        self.transaction.start(f"Installing {name}", common.app_image(64, texture, fallback=fallback),
                               "Waiting for authorization…" if review.format == "DEB" else "Preparing…")
        self.stack.set_visible_child_name("progress")
        self.window.begin_transaction(f"Installing {name}")

        def work():
            return self.window.manager.install(review, self.window.notifier(self.transaction.push))

        self.window.tasks.run(work, lambda result: self._finished(review, name, result),
                              lambda error: self._failed(review, name, error))

    def _finished(self, review, name, result):
        self.transaction.stop()
        self.window.end_transaction()
        self.result = result
        texture = common.texture_from_bytes(review.icon)
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        open_button = common.pill_button("_Open", "suggested-action")
        open_button.connect("clicked", lambda *_: self.window.launch_installed(result))
        done = common.pill_button("_Done")
        done.connect("clicked", lambda *_: self.reset())
        buttons.append(done)
        buttons.append(open_button)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, valign=Gtk.Align.CENTER,
                          vexpand=True, margin_start=16, margin_end=16)
        frame = Gtk.Box(halign=Gtk.Align.CENTER)
        frame.add_css_class("app-icon-frame")
        frame.append(common.app_image(80, texture, fallback="application-x-executable"))
        content.append(frame)
        title = Gtk.Label(label=f"{name} is ready", wrap=True, justify=Gtk.Justification.CENTER)
        title.add_css_class("title-1")
        content.append(title)
        where = ("Open it from your applications menu, or right here."
                 if review.format != "DEB" else "Installed system-wide and verified with dpkg.")
        subtitle = Gtk.Label(label=where, wrap=True, justify=Gtk.Justification.CENTER)
        subtitle.add_css_class("dim-label")
        content.append(subtitle)
        content.append(buttons)
        self._show_done(content)
        open_button.grab_focus()
        self.window.toast(result["message"])
        self.window.inventory_changed()

    def _failed(self, review, name, error):
        self.transaction.stop()
        self.window.end_transaction()
        log = self.transaction.log_text()
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        done = common.pill_button("_Done")
        done.connect("clicked", lambda *_: self.reset())
        retry = common.pill_button("_Review Again", "suggested-action")
        retry.connect("clicked", lambda *_: self.open_path(review.package.path))
        buttons.append(done)
        buttons.append(retry)
        child = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        child.append(buttons)
        if log:
            expander = Gtk.Expander(label="Technical details", halign=Gtk.Align.CENTER)
            text = Gtk.Label(label=log, selectable=True, wrap=True, xalign=0,
                             wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=70)
            text.add_css_class("log-view")
            expander.set_child(text)
            child.append(expander)
        after = ("AppDrop removed its partial copy. The details are saved in History."
                 if review.format != "DEB" else
                 "The package manager output is saved in History.")
        page = common.status_page("dialog-error-symbolic", f"{name} wasn't installed",
                                  f"{error}\n\n{after}",
                                  Adw.Clamp(maximum_size=560, child=child))
        self._show_done(page)
        retry.grab_focus()

    def _show_done(self, widget):
        common.clear_box(self.done_slot)
        self.done_slot.append(widget)
        self.stack.set_visible_child_name("done")


def _fill_group(group, rows):
    for row in getattr(group, "_appdrop_rows", []):
        group.remove(row)
    group._appdrop_rows = rows
    for row in rows:
        group.add(row)


def _change_row(name, version, selected):
    row = common.plain_row(name, f"Version {version}")
    icon = Gtk.Image(icon_name="list-add-symbolic", valign=Gtk.Align.CENTER)
    icon.add_css_class("dim-label")
    row.add_prefix(icon)
    if selected:
        badge = Gtk.Label(label="This package", valign=Gtk.Align.CENTER)
        badge.add_css_class("badge")
        row.add_suffix(badge)
    else:
        badge = Gtk.Label(label="Dependency", valign=Gtk.Align.CENTER)
        badge.add_css_class("dim-label")
        badge.add_css_class("caption")
        row.add_suffix(badge)
    return row


def _short_path(path):
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text == home or text.startswith(home + "/") else text
