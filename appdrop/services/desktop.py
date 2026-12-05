"""Desktop integration for AppDrop-owned AppImages."""

import os
import re
import stat
from pathlib import Path


def data_home():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def icon_directory():
    return data_home() / "appdrop" / "icons"


def _string(value):
    """Escape a value for a Desktop Entry string key."""
    value = "".join(" " if character in "\n\r\t" else character for character in value)
    return value.replace("\\", "\\\\")


def register(app_id, label, executable, icon=None, comment=None):
    # Desktop Entry Exec applies desktop-string escaping before argument parsing.
    path = str(executable)
    if not path.startswith("/") or any(ord(character) < 32 for character in path):
        raise ValueError("Choose a source and installation directory without control characters.")
    exec_argument = re.sub(r'([\\"$`])', r'\\\1', path).replace("%", "%%")
    exec_argument = exec_argument.replace("\\", "\\\\")
    icon_value = _string(str(icon)) if icon else "application-x-executable"
    launchers = data_home() / "applications"
    launchers.mkdir(parents=True, exist_ok=True)
    entry = launchers / f"{app_id}.desktop"
    lines = [
        "[Desktop Entry]", "Type=Application", f"Name={_string(label)}",
        f'Exec="{exec_argument}"', f"Icon={icon_value}", "Terminal=false", "Categories=Utility;",
        f"X-AppDrop-Id={app_id}",
    ]
    if comment:
        lines.insert(3, f"Comment={_string(comment)}")
    with entry.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
        identity = os.fstat(stream.fileno())
    return entry, identity


def save_icon(app_id, data, kind):
    """Store an icon read from the package so the launcher does not depend on the AppImage."""
    if kind not in ("png", "svg") or not data:
        return None
    folder = icon_directory()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{app_id}.{kind}"
    with path.open("xb") as stream:
        stream.write(data)
    return path


def remove_icon(app_id):
    for kind in ("png", "svg"):
        path = icon_directory() / f"{app_id}.{kind}"
        if path.is_file() and not path.is_symlink():
            path.unlink()


def owned_file(path, device, inode):
    info = Path(path).lstat()
    if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != (device, inode):
        raise ValueError(f"AppDrop could not verify ownership of {path}.")
    return info
