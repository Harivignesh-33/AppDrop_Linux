"""Coordinate package review, inventory, verification, and transaction history."""

import os
import platform
import shutil
import tempfile
import uuid
from collections import deque
from pathlib import Path

from appdrop.backends import appimage, deb
from appdrop.services import desktop
from appdrop.services.registry import Registry


class Manager:
    def __init__(self):
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
        self.registry = Registry(state / "appdrop")

    def destination(self):
        return Path(self.registry.get("destination", str(Path.home() / "Applications" / "AppDrop")))

    def inspect(self, path):
        package = deb.inspect(path) if path.suffix.lower() == ".deb" else appimage.inspect(path, self.destination())
        name = display_name(package)
        warnings = []
        for app, state in self.inventory():
            if state != "Available":
                continue
            if app["name"].casefold() == name.casefold():
                warnings.append(f"A managed {app['format']} has the same name. Review both before proceeding.")
                break
        if isinstance(package, appimage.Preview):
            if package.architecture != platform.machine():
                raise ValueError(f"This AppImage targets {package.architecture}; this computer reports {platform.machine()}.")
            if package.free < package.size:
                raise ValueError("There is insufficient space for the managed copy.")
            if os.path.lexists(package.destination / path.name):
                raise ValueError("A file with this name already exists in the install directory.")
            parent = package.destination
            while not parent.exists():
                parent = parent.parent
            if not os.access(parent, os.W_OK | os.X_OK):
                raise ValueError(f"AppDrop cannot write to {parent}.")
        else:
            temp = shutil.disk_usage(tempfile.gettempdir())
            if temp.free < package.size:
                raise ValueError("There is insufficient space on the temporary filesystem.")
        return package, warnings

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

    def install(self, package, notify):
        name = display_name(package)

        def work(emit):
            if isinstance(package, deb.Preview):
                emit("Waiting for system authorization and APT…")
                deb.install(package, emit)
                record = (package.package, "DEB", name, package.version, str(package.path),
                          package.installed_size, None, None, None, None, None, None)
                self.registry.save(record)
                return f"Installed {name} {package.version}"

            app_id = f"appdrop-{uuid.uuid4().hex}"
            last_update = -1

            def copy_progress(copied, total):
                nonlocal last_update
                progress = copied * 100 // total
                if progress == 100 or progress - last_update >= 5:
                    last_update = progress
                    emit(f"Copying AppImage · {progress}%")

            path = appimage.install(package, copy_progress)
            info = path.lstat()
            launcher = None
            try:
                launcher, launch_info = desktop.register(app_id, name, path)
                desktop.owned_file(launcher, launch_info.st_dev, launch_info.st_ino)
                self.registry.save((
                    app_id, "AppImage", name, "", str(package.path), info.st_size, str(path),
                    info.st_dev, info.st_ino, str(launcher), launch_info.st_dev, launch_info.st_ino,
                ))
            except Exception:
                if launcher is not None:
                    launcher.unlink(missing_ok=True)
                desktop.owned_file(path, info.st_dev, info.st_ino)
                path.unlink()
                raise
            emit(f"Registered desktop launcher {launcher.name}")
            return f"Installed {name} to {path}"

        return self.transaction("Install", name, work, notify)

    def inventory(self, desktop_apps=()):
        managed = self.registry.list_apps()
        owned_launchers = {row["launcher"] for row in managed}
        managed_debs = {row["id"]: row["version"] for row in managed if row["format"] == "DEB"}
        if desktop_apps:
            owners = deb.desktop_owners()
            for path, name in desktop_apps:
                if path in owned_launchers:
                    continue
                owner = owners.get(path)
                if owner:
                    package, version, size, removable = owner
                    if managed_debs.get(package) == version or managed_debs.get(package.split(":")[0]) == version:
                        continue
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
            raise ValueError("Remove this application using its original package manager.")
        if app["format"] == "DEB":
            if dict(app).get("desktop"):
                deb.verify_desktop_owner(app["desktop"], app["id"], app["version"])
            deb.plan_remove(app["id"], app["version"])
        else:
            desktop.owned_file(app["path"], app["device"], app["inode"])
            self.check_launcher(app)
        amount = f"Estimated reclaimable: {app['size']:,} bytes." if app["size"] is not None else "Reclaimable space is unknown."
        return f"Remove {app['name']} ({app['format']})? {amount}\nUser data and unused dependencies are kept."

    def check_launcher(self, app):
        if app["launcher"] and os.path.lexists(app["launcher"]):
            desktop.owned_file(app["launcher"], app["launcher_device"], app["launcher_inode"])

    def remove(self, app, notify):
        def work(emit):
            self.removal_review(app)
            if app["format"] == "DEB":
                volume = Path("/usr")
                before = shutil.disk_usage(volume).free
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
            if not dict(app).get("desktop"):
                self.registry.forget(app["id"])
            after = shutil.disk_usage(volume).free
            emit(f"Free space on {volume}: {before:,} bytes before, {after:,} bytes after. Other activity can affect these readings.")
            return f"Removed {app['name']}. Free space on {volume}: {after:,} bytes."

        return self.transaction("Remove", app["name"], work, notify)

    def launch_target(self, app):
        if dict(app).get("desktop"):
            return Path(app["desktop"])
        if app["format"] == "AppImage":
            desktop.owned_file(app["path"], app["device"], app["inode"])
            return Path(app["path"])
        if deb.installed_version(app["id"]) != app["version"]:
            raise ValueError("The DEB is no longer installed at the recorded version.")
        files = deb.command("/usr/bin/dpkg-query", "-L", "--", app["id"]).splitlines()
        entries = [Path(path) for path in files if path.startswith("/usr/share/applications/")
                   and path.endswith(".desktop") and Path(path).is_file()]
        if len(entries) != 1:
            raise ValueError("This package does not have a single desktop launcher. Open it from the system application menu.")
        return entries[0]


def display_name(package):
    return package.name if isinstance(package, deb.Preview) else package.path.stem
