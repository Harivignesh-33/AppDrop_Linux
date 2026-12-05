"""Local Debian packages using APT, dpkg, and sudo desktop authorization."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from appdrop.backends.appimage import _icon_kind, _identity, parse_desktop_entry


_NAME = re.compile(r"[a-z0-9][a-z0-9+.-]+")
_ARCH = re.compile(r"[a-z0-9][a-z0-9-]*")
_VERSION = re.compile(r"[0-9][a-zA-Z0-9.+:~\-]*")
_SUDO = "/usr/bin/sudo"
_DPKG_STATUS = "/var/lib/dpkg/status"
_owners_cache = {"key": None, "value": {}}
_owners_lock = threading.Lock()
_ASKPASS = "/usr/lib/openssh/gnome-ssh-askpass"
_APT = (
    "/usr/bin/apt-get", "--no-remove", "--no-install-recommends",
    "-o", "APT::Get::AllowUnauthenticated=false",
    "-o", "APT::Get::AllowDowngrades=false",
)


@dataclass(frozen=True)
class Preview:
    path: Path
    name: str
    version: str
    architecture: str
    size: int
    installed_size: int | None
    source_identity: tuple
    changes: tuple[str, ...]
    capacity: int
    free: int
    summary: str | None = None
    maintainer: str | None = None
    homepage: str | None = None
    section: str | None = None

    @property
    def package(self):
        return f"{self.name}:{self.architecture}" if self.architecture != "all" else self.name


@dataclass(frozen=True)
class Identity:
    """Desktop-facing name and icon read from the package payload."""

    name: str | None = None
    comment: str | None = None
    icon: bytes | None = None
    icon_type: str | None = None


_CHANGE = re.compile(r"^Inst (?P<package>\S+)(?: \[(?P<current>[^\]]+)\])? \((?P<version>\S+)")
_LOCK = ("could not get lock", "unable to acquire the dpkg frontend lock", "is another process using it")
_AUTH = ("a password is required", "incorrect password", "no askpass program", "authentication failure",
         "a terminal is required", "is not in the sudoers file", "not allowed to execute")


def parse_change(line):
    """Turn an APT simulation line into (package, version), or None."""
    match = _CHANGE.match(line)
    return (match["package"], match["version"]) if match else None


def explain_failure(code, output):
    """Translate common sudo and APT failures into a next step people can act on."""
    text = "\n".join(output).casefold()
    if any(marker in text for marker in _LOCK):
        return ("Another package manager is running, such as Software Updater or an apt command. "
                "Wait for it to finish, then try again.")
    if any(marker in text for marker in _AUTH) or (code == 1 and not output):
        return ("Authorization was cancelled or failed. Your account needs sudo permission. "
                "Try again and enter your password when asked.")
    if "unmet dependencies" in text or "depends:" in text:
        return "Some dependencies are not available from your configured software sources."
    if "dependency problems" in text:
        return "Other installed packages depend on this one, so dpkg kept it installed."
    return (f"The package manager stopped with exit status {code}. "
            "Open History to see the complete package manager output.")


def command(*args):
    result = subprocess.run(
        args, capture_output=True, text=True, errors="replace", timeout=45,
        env={**os.environ, "LC_ALL": "C"}, stdin=subprocess.DEVNULL,
    )
    if result.returncode:
        raise ValueError((result.stderr or result.stdout or "Package command failed.").strip()[-6000:])
    return result.stdout.rstrip("\n")


def available():
    return all(os.access(path, os.X_OK) for path in (
        "/usr/bin/apt-get", "/usr/bin/dpkg", "/usr/bin/dpkg-deb",
        "/usr/bin/dpkg-query", _SUDO, _ASKPASS,
    ))


def installed_version(package):
    result = subprocess.run(
        ("/usr/bin/dpkg-query", "-W", "-f=${db:Status-Status}\t${Version}", "--", package),
        capture_output=True, text=True, timeout=15,
    )
    status, _, version = result.stdout.partition("\t")
    return version if result.returncode == 0 and status == "installed" else None


def inspect(path):
    if not available():
        raise ValueError("DEB support requires APT, dpkg, sudo, and ssh-askpass-gnome.")
    if path.suffix.lower() != ".deb" or not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("Choose a regular local .deb file.")
    before = _identity(path.stat())
    fields = {}
    for line in command("/usr/bin/dpkg-deb", "--field", "--", str(path)).splitlines():
        key, _, value = line.partition(":")
        if key in {"Package", "Version", "Architecture", "Installed-Size", "Description",
                   "Maintainer", "Homepage", "Section"} and key not in fields:
            fields[key] = value.strip()
    name, version, arch = (fields.get(key, "") for key in ("Package", "Version", "Architecture"))
    if not (_NAME.fullmatch(name) and _VERSION.fullmatch(version) and _ARCH.fullmatch(arch)):
        raise ValueError("The DEB has invalid package metadata.")
    native = command("/usr/bin/dpkg", "--print-architecture")
    foreign = command("/usr/bin/dpkg", "--print-foreign-architectures").splitlines()
    if arch not in [native, "all", *foreign]:
        raise ValueError(f"This DEB targets {arch}. The native architecture is {native}.")
    package = name if arch == "all" else f"{name}:{arch}"
    if installed_version(package):
        raise ValueError(f"{package} is already installed. Replacement is unavailable.")
    output = command(*_APT, "--simulate", "install", str(path))
    changes = tuple(line for line in output.splitlines() if line.startswith("Inst "))
    if not any(line.split()[1].split(":")[0] == name for line in changes):
        raise ValueError("APT did not plan to install the selected package.")
    if any(" [" in line.split(" (", 1)[0] for line in changes):
        raise ValueError("This DEB requires changing an existing package. Review it in your system package manager.")
    if _identity(path.stat()) != before:
        raise ValueError("The DEB changed during inspection.")
    raw_size = fields.get("Installed-Size", "")
    installed_size = int(raw_size) * 1024 if raw_size.isascii() and raw_size.isdigit() and len(raw_size) < 16 else None
    usage = shutil.disk_usage("/usr")
    if installed_size is not None and installed_size > usage.free:
        raise ValueError("There is insufficient space on the /usr filesystem.")
    return Preview(
        path, name, version, arch, before[2], installed_size, before, changes, usage.total, usage.free,
        _text(fields.get("Description")), _text(fields.get("Maintainer")),
        _text(fields.get("Homepage")) if fields.get("Homepage", "").startswith(("https://", "http://")) else None,
        _text(fields.get("Section")),
    )


def _text(value, limit=200):
    if not value:
        return None
    value = "".join(character for character in value if character.isprintable()).strip()
    return value[:limit] or None


def _icon_rank(name):
    """Prefer scalable icons, then the largest bitmap no bigger than 512 px."""
    parts = PurePosixPath(name).parts
    if name.endswith(".svg"):
        return 10_000
    for part in parts:
        size = part.split("x")[0]
        if size.isdigit() and int(size) <= 512:
            return int(size)
    return 1


def read_identity(path, package=None, timeout=12.0):
    """Stream the package file list to find its desktop entry and icon without unpacking to disk."""
    import tarfile  # Only needed when a DEB is opened.

    deadline = time.monotonic() + timeout
    desktops, icons = {}, {}
    try:
        process = subprocess.Popen(
            ("/usr/bin/dpkg-deb", "--fsys-tarfile", "--", str(path)),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        )
    except OSError:
        return Identity()
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|*") as archive:
            for member in archive:
                if time.monotonic() > deadline:
                    break
                name = member.name.removeprefix("./")
                if not member.isfile():
                    continue
                if (name.startswith("usr/share/applications/") and name.endswith(".desktop")
                        and member.size <= 64 * 1024 and len(desktops) < 16):
                    desktops[name] = archive.extractfile(member).read().decode("utf-8", "replace")
                elif (name.endswith((".png", ".svg")) and member.size <= 2 * 1024 * 1024
                        and (name.startswith("usr/share/icons/hicolor/") and "/apps/" in name
                             or name.startswith("usr/share/pixmaps/"))):
                    stem = PurePosixPath(name).stem
                    rank = _icon_rank(name)
                    if rank > icons.get(stem, ("", -1, b""))[1]:
                        icons[stem] = (name, rank, archive.extractfile(member).read())
    except (tarfile.TarError, OSError, EOFError):
        pass
    finally:
        process.kill()
        process.wait()
    ordered = sorted(desktops.items(), key=lambda item: (
        not (package and PurePosixPath(item[0]).stem.casefold().startswith(package.casefold())), item[0]))
    entries = [parse_desktop_entry(text) for _, text in ordered]
    entries = [entry for entry in entries if entry.get("NoDisplay", "").lower() != "true"] or entries
    entry = entries[0] if entries else {}
    icon_name = PurePosixPath(entry.get("Icon", "")).stem
    found = icons.get(icon_name)
    data = found[2] if found else None
    kind = _icon_kind(data) if data else None
    return Identity(_text(entry.get("Name"), 120), _text(entry.get("Comment"), 240),
                    data if kind else None, kind)


def authorized(args, emit):
    recent = []
    with subprocess.Popen(
        (_SUDO, "--askpass", "--", *args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={**os.environ, "SUDO_ASKPASS": _ASKPASS},
        stdin=subprocess.DEVNULL, text=True, errors="replace",
    ) as process:
        for line in iter(lambda: process.stdout.readline(4096), ""):
            line = line.strip()
            if line:
                recent = (recent + [line])[-40:]
                emit(line)
        code = process.wait()
    if code:
        raise ValueError(explain_failure(code, recent))


def install(preview, emit):
    # Stage a stable local file before executing the native transaction.
    with TemporaryDirectory(prefix="appdrop-deb-") as folder:
        staged = Path(folder) / "package.deb"
        fd = os.open(preview.path, os.O_RDONLY | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source, staged.open("xb") as target:
            if _identity(os.fstat(fd)) != preview.source_identity:
                raise ValueError("The source changed. Open it again before installing.")
            if shutil.disk_usage(folder).free < preview.size:
                raise ValueError("There is insufficient space on the temporary filesystem.")
            remaining = preview.size
            while remaining:
                block = source.read(min(remaining, 1024 * 1024))
                if not block:
                    raise ValueError("The source changed during staging.")
                target.write(block)
                remaining -= len(block)
            if _identity(os.fstat(fd)) != preview.source_identity:
                raise ValueError("The source changed during staging.")
        checked = inspect(staged)
        planned = [line.replace(str(preview.path), "<local package>") for line in preview.changes]
        staged_plan = [line.replace(str(staged), "<local package>") for line in checked.changes]
        if (checked.name, checked.version, checked.architecture) != (
            preview.name, preview.version, preview.architecture
        ) or planned != staged_plan:
            raise ValueError("The transaction plan changed. Open the package again.")
        # APT's native locks cover execution. Its flags forbid removals and downgrades.
        authorized((*_APT, "--assume-yes", "-o", "Dpkg::Use-Pty=0",
                    "-o", "Dpkg::Options::=--force-confold", "install", str(staged)), emit)
    if installed_version(preview.package) != preview.version:
        raise ValueError("dpkg did not report the selected version as installed.")


def plan_remove(package, version):
    if not available():
        raise ValueError("System removal requires APT, dpkg, sudo, and ssh-askpass-gnome.")
    if package.split(":")[0] == "appdrop":
        raise ValueError("Remove AppDrop from your system package manager.")
    if installed_version(package) != version:
        raise ValueError("The installed package changed. Refresh Installed Apps.")
    output = command("/usr/bin/apt-get", "--simulate", "remove", "--", package)
    removals = [line.split()[1] for line in output.splitlines() if line.startswith("Remv ")]
    if len(removals) != 1 or removals[0].split(":")[0] != package.split(":")[0]:
        raise ValueError("Removing this package affects other packages. Review removal in your system package manager.")


def remove(package, version, emit):
    plan_remove(package, version)
    # dpkg refuses removal if installed reverse dependencies require the package.
    authorized(("/usr/bin/dpkg", "--remove", "--", package), emit)
    if installed_version(package) is not None:
        raise ValueError("dpkg still reports this package as installed.")


def _status_key():
    try:
        info = os.stat(_DPKG_STATUS)
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size, info.st_ino


def desktop_owners():
    """Map system desktop files to a unique installed, removable package.

    dpkg rewrites its status file on every install and removal, so the parsed result is
    reused until that file changes. This avoids re-reading thousands of package records
    on each refresh of Installed Apps.
    """
    key = _status_key()
    with _owners_lock:
        if key is not None and _owners_cache["key"] == key:
            return dict(_owners_cache["value"])
    value = _read_desktop_owners()
    with _owners_lock:
        if key is not None and key == _status_key():
            _owners_cache.update(key=key, value=value)
    return dict(value)


def _read_desktop_owners():
    if not os.access("/usr/bin/dpkg-query", os.X_OK):
        return {}
    rows = command(
        "/usr/bin/dpkg-query", "-W",
        "-f=${binary:Package}\t${db:Status-Status}\t${Version}\t${Installed-Size}\t${Essential}\t${Protected}\n",
    )
    installed = {}
    for row in rows.splitlines():
        package, status, version, size, essential, protected = row.split("\t")
        if status == "installed":
            removable = essential != "yes" and protected != "yes" and package.split(":")[0] != "appdrop"
            installed[package] = (package, version, int(size) * 1024 if size.isdecimal() else None, removable)
    try:
        ownership = command("/usr/bin/dpkg-query", "-S", "/usr/share/applications/*.desktop")
    except ValueError as error:
        if "no path found matching pattern" not in str(error):
            raise
        return {}
    return {
        path: installed[package]
        for line in ownership.splitlines()
        for package, _, path in [line.partition(": ")]
        if package in installed and path.startswith("/usr/share/applications/") and path.endswith(".desktop")
    }


def verify_desktop_owner(path, package, version):
    if desktop_owners().get(path, ())[:2] != (package, version):
        raise ValueError("The launcher or owning package changed. Refresh Installed Apps.")
