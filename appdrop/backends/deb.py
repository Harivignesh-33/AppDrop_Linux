"""Local Debian packages using APT, dpkg, and desktop Polkit authorization."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from appdrop.backends.appimage import _identity


_NAME = re.compile(r"[a-z0-9][a-z0-9+.-]+")
_ARCH = re.compile(r"[a-z0-9][a-z0-9-]*")
_VERSION = re.compile(r"[0-9][a-zA-Z0-9.+:~\-]*")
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

    @property
    def package(self):
        return f"{self.name}:{self.architecture}" if self.architecture != "all" else self.name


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
        "/usr/bin/dpkg-query", "/usr/bin/pkexec",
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
        raise ValueError("DEB support requires APT, dpkg, and pkexec.")
    if path.suffix.lower() != ".deb" or not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("Choose a regular local .deb file.")
    before = _identity(path.stat())
    fields = {}
    for line in command("/usr/bin/dpkg-deb", "--field", "--", str(path)).splitlines():
        key, _, value = line.partition(":")
        if key in {"Package", "Version", "Architecture", "Installed-Size"}:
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
    return Preview(path, name, version, arch, before[2], installed_size, before, changes, usage.total, usage.free)


def authorized(args, emit):
    with subprocess.Popen(
        ("/usr/bin/pkexec", "--disable-internal-agent", *args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL, text=True, errors="replace",
    ) as process:
        for line in iter(lambda: process.stdout.readline(4096), ""):
            emit(line.strip())
        code = process.wait()
    if code == 126:
        raise ValueError("System authorization was dismissed.")
    if code == 127:
        raise ValueError("System authorization failed. Open AppDrop from your desktop session and check that a Polkit authentication agent is running. See History for details.")
    if code:
        raise ValueError(f"The package transaction failed with exit status {code}. Review the transaction log.")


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
        raise ValueError("System removal requires APT, dpkg, and pkexec.")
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


def desktop_owners():
    """Map system desktop files to a unique installed, removable package."""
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
