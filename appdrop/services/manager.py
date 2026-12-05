"""Coordinate package review, inventory, verification, and transaction history."""

import os
import platform
import shutil
import subprocess
import tempfile
import time
import uuid
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path

from appdrop.backends import appimage, deb
from appdrop.services import desktop
from appdrop.services.registry import Registry
from appdrop.services.units import format_size

OK, WARNING, ERROR, INFO = "ok", "warning", "error", "info"


@dataclass(frozen=True)
class Check:
    """One line of the readiness checklist shown before installation."""

    state: str
    title: str
    detail: str = ""


@dataclass
class Review:
    """Everything the install screen needs to describe a package before confirmation."""

    package: object
    name: str
    version: str | None
    format: str
    checks: list = field(default_factory=list)
    comment: str | None = None
    icon: bytes | None = None
    icon_type: str | None = None

    @property
    def blocked(self):
        return any(check.state == ERROR for check in self.checks)

    @property
    def warnings(self):
        return [check.title for check in self.checks if check.state == WARNING]

    def __iter__(self):
        # Allow `package, warnings = manager.inspect(path)` for older callers.
        return iter((self.package, self.warnings))


@dataclass(frozen=True)
class RemovalPlan:
    name: str
    format: str
    reclaimable: int | None
    system: bool

    @property
    def summary(self):
        amount = (f"About {format_size(self.reclaimable)} will be freed."
                  if self.reclaimable is not None else "The space that will be freed is unknown.")
        scope = ("AppDrop removes the system package with dpkg after you authorize it."
                 if self.system else "AppDrop removes its managed copy and menu launcher.")
        return (f"{scope} {amount}\n\n"
                "User data, settings, the original download, and shared dependencies are kept.")


class Manager:
    def __init__(self):
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
        self.registry = Registry(state / "appdrop")

    @staticmethod
    def default_destination():
        return Path.home() / "Applications" / "AppDrop"

    def destination(self):
        return Path(self.registry.get("destination", str(self.default_destination())))

    def set_destination(self, path):
        path = Path(path).expanduser()
        if not path.is_absolute():
            raise ValueError("Choose an absolute folder path.")
        if any(ord(character) < 32 for character in str(path)):
            raise ValueError("Choose a folder without control characters in its name.")
        parent = path
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        if not parent.is_dir():
            raise ValueError(f"{parent} is a file, not a folder.")
        if not os.access(parent, os.W_OK | os.X_OK):
            raise ValueError(f"AppDrop cannot write to {parent}.")
        if path == self.default_destination():
            self.registry.unset("destination")
        else:
            self.registry.set("destination", str(path))
        return path

    def recover(self):
        """Mark interrupted transactions and remove staging files left by an interrupted copy."""
        interrupted = self.registry.recover()
        removed = 0
        folder = self.destination()
        if folder.is_dir():
            for entry in folder.iterdir():
                if entry.name.startswith(".appdrop-") and entry.is_file() and not entry.is_symlink():
                    entry.unlink(missing_ok=True)
                    removed += 1
        return {"interrupted": interrupted, "staging_removed": removed}

    def inspect(self, path):
        path = Path(path)
        if path.suffix.lower() == ".deb":
            review = self._review_deb(deb.inspect(path))
        else:
            review = self._review_appimage(appimage.inspect(path, self.destination()))
        for app, state in self.inventory():
            if state == "Available" and app["name"].casefold() == review.name.casefold():
                review.checks.insert(0, Check(
                    WARNING, f"{app['name']} is already installed",
                    f"AppDrop manages a {app['format']} with the same name. Installing keeps both copies.",
                ))
                break
        return review

    def _review_appimage(self, package):
        metadata = appimage.read_metadata(package)
        package = replace(package, metadata=metadata)
        file_name, file_version = appimage.names_from_filename(package.path)
        name = metadata.name or file_name
        checks = []
        machine = platform.machine()
        if package.architecture == machine:
            checks.append(Check(OK, "Compatible with this computer", f"Built for {package.architecture}."))
        else:
            checks.append(Check(ERROR, "Built for a different processor",
                                f"This AppImage targets {package.architecture}; this computer is {machine}."))
        target = package.destination / package.path.name
        parent = package.destination
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        if os.path.lexists(target):
            checks.append(Check(ERROR, "A file with this name is already in the install folder",
                                f"Remove or rename {target} first, or choose a different install location."))
        elif not os.access(parent, os.W_OK | os.X_OK):
            checks.append(Check(ERROR, "The install folder is not writable",
                                f"AppDrop cannot write to {parent}. Choose another folder in Settings."))
        else:
            checks.append(Check(OK, "Install folder is ready", str(package.destination)))
        if package.free < package.size:
            checks.append(Check(ERROR, "Not enough free space",
                                f"Needs {format_size(package.size)}; {format_size(package.free)} is free."))
        else:
            checks.append(Check(OK, "Enough free space",
                                f"Needs {format_size(package.size)} of {format_size(package.free)} available."))
        if metadata.legacy_fuse and not appimage.fuse2_installed():
            checks.append(Check(WARNING, "Needs FUSE 2 to start",
                                "This AppImage uses an older runtime. Install it with: "
                                "sudo apt install libfuse2t64"))
        checks.append(Check(INFO, "No administrator password needed",
                            "Installs for your account only. The original download stays where it is."))
        checks.append(Check(WARNING, "Publisher not verified",
                            "AppImages are not signed in a way AppDrop can check. "
                            "Install only apps from sources you trust."))
        return Review(package, name, metadata.version or file_version, "AppImage", checks,
                      metadata.comment, metadata.icon, metadata.icon_type)

    def _review_deb(self, package):
        temp = shutil.disk_usage(tempfile.gettempdir())
        checks = [Check(OK, "Compatible with this computer", f"Package architecture: {package.architecture}.")]
        if temp.free < package.size:
            checks.append(Check(ERROR, "Not enough temporary space",
                                f"Needs {format_size(package.size)} on the temporary filesystem."))
        dependencies = [change for change in map(deb.parse_change, package.changes)
                        if change and change[0].split(":")[0] != package.name]
        if dependencies:
            checks.append(Check(OK, f"APT will also install {len(dependencies)} "
                                    f"{'dependency' if len(dependencies) == 1 else 'dependencies'}",
                                ", ".join(name for name, _ in dependencies[:12])
                                + ("…" if len(dependencies) > 12 else "")))
        else:
            checks.append(Check(OK, "All dependencies are already installed",
                                "APT simulated the installation without changing other packages."))
        if package.installed_size is not None:
            checks.append(Check(OK, "Enough free space",
                                f"Needs about {format_size(package.installed_size)} on the system volume, "
                                "plus any dependencies."))
        checks.append(Check(INFO, "Administrator permission required",
                            "You will be asked for your password to install system-wide."))
        checks.append(Check(WARNING, "Publisher not verified",
                            "Local DEB packages can run setup scripts with administrator rights. "
                            "Install only from sources you trust."))
        return Review(package, package.name, package.version, "DEB", checks, package.summary)

    def deb_identity(self, review):
        """Slow, optional lookup of a DEB's desktop name and icon."""
        return deb.read_identity(review.package.path, review.package.name)

    def transaction(self, operation, name, work, notify):
        transaction = self.registry.begin(operation, name)
        logs = deque(maxlen=120)

        def emit(message):
            logs.append(message[-4000:])
            notify(message[-400:])

        try:
            result = work(emit)
        except Exception as error:
            logs.append(str(error))
            self.registry.finish(transaction, "Failed", "\n".join(logs))
            raise
        self.registry.finish(transaction, "Verified", "\n".join(logs))
        return result

    def install(self, review, notify):
        if not isinstance(review, Review):
            review = Review(review, display_name(review), getattr(review, "version", None),
                            "DEB" if isinstance(review, deb.Preview) else "AppImage")
        package, name = review.package, review.name

        def work(emit):
            if isinstance(package, deb.Preview):
                emit("Waiting for authorization…")
                deb.install(package, emit)
                self.registry.save({
                    "id": package.package, "format": "DEB", "name": name, "version": package.version,
                    "source": str(package.path), "size": package.installed_size,
                })
                emit(f"Verified {package.package} {package.version} with dpkg")
                return {"message": f"Installed {name} {package.version}", "name": name, "id": package.package}

            app_id = f"appdrop-{uuid.uuid4().hex}"
            last_update = -1

            def copy_progress(copied, total):
                nonlocal last_update
                progress = copied * 100 // total
                if progress == 100 or progress - last_update >= 2:
                    last_update = progress
                    emit(f"Copying AppImage · {progress}%")

            emit("Checking the package again…")
            path = appimage.install(package, copy_progress)
            info = path.lstat()
            launcher = icon = None
            try:
                emit("Adding to the applications menu…")
                icon = desktop.save_icon(app_id, review.icon, review.icon_type)
                launcher, launch_info = desktop.register(app_id, name, path, icon, review.comment)
                desktop.owned_file(launcher, launch_info.st_dev, launch_info.st_ino)
                self.registry.save({
                    "id": app_id, "format": "AppImage", "name": name, "version": review.version or "",
                    "source": str(package.path), "size": info.st_size, "path": str(path),
                    "device": info.st_dev, "inode": info.st_ino, "launcher": str(launcher),
                    "launcher_device": launch_info.st_dev, "launcher_inode": launch_info.st_ino,
                    "icon": str(icon) if icon else None,
                })
            except Exception:
                if launcher is not None:
                    launcher.unlink(missing_ok=True)
                desktop.remove_icon(app_id)
                desktop.owned_file(path, info.st_dev, info.st_ino)
                path.unlink()
                raise
            emit(f"Registered desktop launcher {launcher.name}")
            return {"message": f"Installed {name}", "name": name, "id": app_id, "path": str(path)}

        return self.transaction("Install", name, work, notify)

    def inventory(self, desktop_apps=()):
        managed = self.registry.list_apps()
        owned_launchers = {row["launcher"] for row in managed}
        managed_debs = {row["id"]: row["version"] for row in managed if row["format"] == "DEB"}
        managed_desktop = {}
        if desktop_apps:
            owners = deb.desktop_owners()
            for path, name in desktop_apps:
                if path in owned_launchers:
                    continue
                owner = owners.get(path)
                if owner:
                    package, version, size, removable = owner
                    for key in (package, package.split(":")[0]):
                        if managed_debs.get(key) == version:
                            managed_desktop.setdefault(key, path)
                            break
                    else:
                        yield {
                            "id": package, "format": "DEB", "name": name, "version": version,
                            "size": size, "source": "System package", "desktop": path,
                            "removable": removable and deb.available(),
                        }, "Available"
                else:
                    yield {
                        "id": path, "format": "Desktop", "name": name, "version": "",
                        "size": None, "source": "Desktop launcher", "desktop": path, "removable": False,
                    }, "Available"
        for app in managed:
            app = dict(app, managed=True)
            if app["format"] == "DEB" and app["id"] in managed_desktop:
                app["icon_desktop"] = managed_desktop[app["id"]]
            try:
                if app["format"] == "AppImage":
                    desktop.owned_file(app["path"], app["device"], app["inode"])
                    self.check_launcher(app)
                    state = "Available"
                elif not deb.available():
                    state = "DEB backend unavailable"
                else:
                    state = "Available" if deb.installed_version(app["id"]) == app["version"] else "Changed or removed externally"
            except (OSError, ValueError):
                state = "Changed or removed externally"
            yield app, state

    def removal_review(self, app):
        if not dict(app).get("removable", True):
            raise ValueError("This app was not installed by a package AppDrop can verify. "
                             "Remove it with the tool you used to install it.")
        if app["format"] == "DEB":
            if dict(app).get("desktop"):
                deb.verify_desktop_owner(app["desktop"], app["id"], app["version"])
            deb.plan_remove(app["id"], app["version"])
        else:
            desktop.owned_file(app["path"], app["device"], app["inode"])
            self.check_launcher(app)
        return RemovalPlan(app["name"], app["format"], app["size"], app["format"] == "DEB")

    def check_launcher(self, app):
        if app["launcher"] and os.path.lexists(app["launcher"]):
            desktop.owned_file(app["launcher"], app["launcher_device"], app["launcher_inode"])

    def remove(self, app, notify):
        def work(emit):
            self.removal_review(app)
            if app["format"] == "DEB":
                volume = Path("/usr")
                before = shutil.disk_usage(volume).free
                emit("Waiting for authorization…")
                deb.remove(app["id"], app["version"], emit)
            else:
                path = Path(app["path"])
                volume = path.parent
                before = shutil.disk_usage(volume).free
                if app["launcher"]:
                    Path(app["launcher"]).unlink(missing_ok=True)
                path.unlink()
                if os.path.lexists(path):
                    raise ValueError("The installed AppImage still exists.")
                desktop.remove_icon(app["id"])
            if not dict(app).get("desktop"):
                self.registry.forget(app["id"])
            after = shutil.disk_usage(volume).free
            emit(f"Free space on {volume}: {format_size(before)} before, {format_size(after)} after. "
                 "Other activity can affect these readings.")
            freed = after - before
            detail = f" and freed {format_size(freed)}" if freed > 0 else ""
            return {"message": f"Removed {app['name']}{detail}", "name": app["name"]}

        return self.transaction("Remove", app["name"], work, notify)

    def launch_target(self, app):
        if dict(app).get("desktop"):
            return Path(app["desktop"])
        if app["format"] == "AppImage":
            desktop.owned_file(app["path"], app["device"], app["inode"])
            return Path(app["path"])
        if dict(app).get("icon_desktop"):
            return Path(app["icon_desktop"])
        if deb.installed_version(app["id"]) != app["version"]:
            raise ValueError("The DEB is no longer installed at the recorded version.")
        files = deb.command("/usr/bin/dpkg-query", "-L", "--", app["id"]).splitlines()
        entries = [Path(path) for path in files if path.startswith("/usr/share/applications/")
                   and path.endswith(".desktop") and Path(path).is_file()]
        if len(entries) != 1:
            raise ValueError("This package does not have a single desktop launcher. Open it from the system application menu.")
        return entries[0]

    @staticmethod
    def start_appimage(path, wait=1.5):
        """Start an AppImage and report an early crash, such as a missing FUSE library."""
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(
                [str(path)], cwd=Path.home(), start_new_session=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
            )
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline and process.poll() is None:
                time.sleep(0.05)
            code = process.poll()
            if code is None or code == 0:
                return
            errors.seek(0)
            text = errors.read(16384).decode("utf-8", "replace")
        if "fuse" in text.casefold():
            raise ValueError("The app needs FUSE 2 to start. Install it with: sudo apt install libfuse2t64")
        last = [line for line in text.strip().splitlines() if line.strip()][-1:] or [f"exit status {code}"]
        raise ValueError(f"The app closed right after starting ({last[0][:300]}).")


def display_name(package):
    if isinstance(package, Review):
        return package.name
    if isinstance(package, deb.Preview):
        return package.name
    metadata = getattr(package, "metadata", None)
    return (metadata and metadata.name) or appimage.names_from_filename(package.path)[0]
